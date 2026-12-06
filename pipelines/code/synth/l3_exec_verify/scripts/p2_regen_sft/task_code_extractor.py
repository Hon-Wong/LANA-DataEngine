"""Content-only offline Python extraction; never executes code or reads source gold.

The caller authenticates raw response bytes, finish/error/model and request bindings.
An extracted program is only a candidate. Preserve the old parser result, raw record
and attempt budget; record this module's SHA/version on any derived candidate.
"""
import ast
import hashlib
from pathlib import Path
import re

VERSION = 'python_unique_implementation_with_auxiliary_examples_v3'
OK = 'EXTRACTED_CODE_CANDIDATE_NOT_CORRECTNESS'
RECOVERED = 'EXTRACTED_UNIQUE_IMPLEMENTATION_WITH_EXAMPLES_CANDIDATE_NOT_CORRECTNESS'
PYTHON_LABELS = {'', 'py', 'python', 'python3'}
TRACE_LABELS = {'', 'text', 'plaintext', 'txt', 'input', 'output', 'console'}
MAX_CONTENT_CHARS = 2 << 20
_MARK = re.compile(r'^\s*(`{3,}|~{3,})([^\r\n]*)[\r\n]*$')
_EXAMPLE = re.compile(r'\b(?:examples?|usage|demo|tests?|assertions?|walkthrough|sanity|input|output|verifications?|verify|checks?|traces?|dry\s+run)\b', re.I)
_ALTERNATIVE = re.compile(r'\b(?:alternativ\w*|another\s+(?:solution|implementation|approach)|(?:second|other)\s+(?:solution|implementation))\b', re.I)
_COMPETING = re.compile(r'^\s*(?:async\s+def\b|def\b|class\b|import\b|from\b|#\s*include\b|using\s+namespace\b|(?:int|void)\s+main\s*\(|return\b)', re.M)
_PROGRAM_CONTROL = re.compile(r'^\s*(?:if\b|elif\b|else\s*:|for\b|while\b|try\s*:|except\b|with\b|function\b)', re.M)


def source_sha():
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _tree(code):
    try:
        return ast.parse(code)
    except (SyntaxError, ValueError, RecursionError):
        return None


def _definitions(tree):
    return bool(tree) and any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) for n in tree.body)


def _any_definition_or_import(tree):
    return bool(tree) and any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom, ast.Lambda)) for n in ast.walk(tree))


def _example_statements(tree, entry_names):
    """Recognize small call/assert/print examples without trusting heading wording.

    This parses syntax only. It never executes the response. Assignments can
    introduce literal fixtures or save a call result, but cannot overwrite the
    selected entry point. Loops, branches, imports, definitions and lambdas stay
    pending rather than being mistaken for harmless examples.
    """
    if tree is None or not tree.body:
        return False
    fixture_names = set()
    referenced_entry = False

    def expression(node):
        nonlocal referenced_entry
        if isinstance(node, ast.Constant):
            return True
        if isinstance(node, ast.Name):
            return node.id in fixture_names
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return all(expression(x) for x in node.elts)
        if isinstance(node, ast.Dict):
            return all(k is not None and expression(k) and expression(v)
                       for k, v in zip(node.keys, node.values))
        if isinstance(node, ast.UnaryOp):
            return expression(node.operand)
        if isinstance(node, ast.BinOp):
            return expression(node.left) and expression(node.right)
        if isinstance(node, ast.Compare):
            return expression(node.left) and all(expression(x) for x in node.comparators)
        if isinstance(node, ast.BoolOp):
            return all(expression(x) for x in node.values)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id not in entry_names | {'print'}:
                return False
            if node.func.id in entry_names:
                referenced_entry = True
            return all(expression(x) for x in node.args) and all(
                x.arg is not None and expression(x.value) for x in node.keywords)
        return False

    for statement in tree.body:
        if isinstance(statement, ast.Assert):
            if not expression(statement.test) or (statement.msg is not None and not expression(statement.msg)):
                return False
        elif isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
            if not expression(statement.value):
                return False
        elif isinstance(statement, ast.Assign):
            if not all(isinstance(x, ast.Name) and x.id not in entry_names for x in statement.targets):
                return False
            if not expression(statement.value):
                return False
            fixture_names.update(x.id for x in statement.targets)
        else:
            return False
    # A collection of constants or print statements alone could be another
    # implementation. Require a call to the uniquely selected implementation.
    return referenced_entry


def _section(text, previous):
    """Only explicit section labels can identify an auxiliary example block."""
    label = previous
    for line in text.splitlines():
        stripped = line.strip()
        if re.match(r'^#{1,6}\s+\S', stripped):
            label = re.sub(r'^#{1,6}\s+', '', stripped)
        elif stripped.startswith(('**', '__')):
            # Covers **Example:** and **Example run** (for a matrix):.
            close = stripped.find(stripped[:2], 2)
            if close >= 2:
                label = stripped[2:close]
        elif re.fullmatch(r'[^\n]{1,100}:', stripped):
            label = stripped[:-1]
    return label


def _fences(content):
    blocks = []
    opening = None
    offset = 0
    previous_end = 0
    section = None
    for line in content.splitlines(keepends=True):
        mark = _MARK.fullmatch(line)
        if mark:
            marker, label = mark.groups()
            if opening is None:
                section = _section(content[previous_end:offset], section)
                opening = (marker, label.strip().lower(), offset, offset + len(line), section)
            elif marker[0] == opening[0][0] and len(marker) >= len(opening[0]) and not label.strip():
                blocks.append({'label': opening[1], 'start': opening[2], 'end': offset + len(line),
                               'code': content[opening[3]:offset].rstrip('\r\n'), 'section': opening[4]})
                previous_end = offset + len(line)
                opening = None
            else:
                return None, 'AMBIGUOUS_OR_UNCLOSED_CODE_FENCES_PENDING'
        offset += len(line)
    if opening is not None:
        return None, 'UNCLOSED_CODE_FENCE_PENDING'
    return blocks, None


def _valid_python_program(code):
    tree = _tree(code)
    if tree is None:
        return None, 'PYTHON_SYNTAX_UNPARSED_PENDING'
    if not tree.body or all(isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant) for n in tree.body):
        return None, 'NO_PYTHON_PROGRAM_PENDING'
    return tree, None


def extract_code(content, lang):
    """Return (verbatim selected code, status), using only the response content.

    C++ remains with the caller's separately versioned legacy extractor. Multiple
    implementation blocks are never ranked by position, length, tests or gold.
    """
    if lang != 'py':
        return '', 'UNSUPPORTED_CPP_OR_LANGUAGE_EXTRACTOR_V2_PENDING'
    if not isinstance(content, str) or not content.strip():
        return '', 'EMPTY_CONTENT_PENDING'
    if len(content) > MAX_CONTENT_CHARS:
        return '', 'CONTENT_BOUND_EXCEEDED_PENDING'
    blocks, error = _fences(content)
    if error:
        return '', error
    if not blocks:
        code = content.strip()
        _, error = _valid_python_program(code)
        return ('', error) if error else (code, OK)
    if len(blocks) == 1:
        block = blocks[0]
        if block['label'] not in PYTHON_LABELS:
            return '', 'LANGUAGE_FENCE_MISMATCH_PENDING'
        if not block['code'].strip():
            return '', 'EMPTY_CODE_PENDING'
        _, error = _valid_python_program(block['code'])
        return ('', error) if error else (block['code'], OK)

    trees = [_tree(block['code']) if block['label'] in PYTHON_LABELS else None for block in blocks]
    implementations = [i for i, tree in enumerate(trees) if _definitions(tree)]
    if len(implementations) != 1:
        return '', 'MULTIPLE_OR_NO_UNIQUE_PYTHON_IMPLEMENTATIONS_PENDING'
    selected = implementations[0]
    entry_names = {node.name for node in trees[selected].body
                   if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    for i, (block, tree) in enumerate(zip(blocks, trees)):
        if i == selected:
            continue
        if block['label'] not in PYTHON_LABELS | TRACE_LABELS:
            return '', 'LANGUAGE_FENCE_MISMATCH_PENDING'
        # A text-labelled fence can still hide executable definitions. Inspect
        # its AST as well; language labels alone are not a safety boundary.
        tree = tree if tree is not None else _tree(block['code'])
        if _any_definition_or_import(tree) or _COMPETING.search(block['code']):
            return '', 'COMPETING_OR_SPLIT_IMPLEMENTATION_PENDING'
        if block['section'] and _ALTERNATIVE.search(block['section']):
            return '', 'COMPETING_OR_SPLIT_IMPLEMENTATION_PENDING'
        if tree is not None:
            if _example_statements(tree, entry_names):
                continue
            if (block['section'] and _EXAMPLE.search(block['section'])
                    and tree.body and all(isinstance(n, ast.Expr)
                                          and isinstance(n.value, ast.Constant) for n in tree.body)):
                continue  # Literal output transcript, e.g. a fence containing 42.
            return '', 'UNCLASSIFIED_AUXILIARY_CODE_BLOCK_PENDING'
        if not block['section'] or not _EXAMPLE.search(block['section']):
            return '', 'UNCLASSIFIED_AUXILIARY_CODE_BLOCK_PENDING'
        if tree is None and block['label'] not in TRACE_LABELS:
            return '', 'UNPARSED_AUXILIARY_PYTHON_BLOCK_PENDING'
        if _PROGRAM_CONTROL.search(block['code']):
            return '', 'COMPETING_OR_SPLIT_IMPLEMENTATION_PENDING'
    return blocks[selected]['code'], RECOVERED
