"""Distinct assertion-site witnesses for original, unmodified candidate solutions.

Witnessed execution is evidence about these tests, not general correctness.
"""
import ast
import hashlib
import math
import re
import uuid


class UnqualifiedTest(ValueError):
    pass


CPP_RAW = re.compile(r'(?:u8|u|U|L)?R"([^()\\\s]{0,16})\(')


def cpp_tokens(text):
    """Tokens with byte-string offsets; skip comments, preserve whole literals."""
    tokens = []; i = 0
    while i < len(text):
        if text[i].isspace(): i += 1; continue
        if text.startswith('//', i):
            end = text.find('\n', i + 2); i = len(text) if end < 0 else end; continue
        if text.startswith('/*', i):
            end = text.find('*/', i + 2)
            if end < 0: raise UnqualifiedTest('unterminated_cpp_comment')
            i = end + 2; continue
        start = i
        raw = CPP_RAW.match(text, i)
        if raw:
            end = text.find(')' + raw[1] + '"', raw.end())
            if end < 0: raise UnqualifiedTest('unterminated_cpp_raw_literal')
            i = end + len(raw[1]) + 2
        elif text[i] in '\"\'':
            quote = text[i]; i += 1
            while i < len(text) and text[i] != quote:
                i += 2 if text[i] == '\\' else 1
            if i >= len(text): raise UnqualifiedTest('unterminated_cpp_literal')
            i += 1
        elif text[i].isalpha() or text[i] in '_$':
            i += 1
            while i < len(text) and (text[i].isalnum() or text[i] in '_$'): i += 1
        elif text[i].isdigit():
            i += 1
            while i < len(text) and (text[i].isalnum() or text[i] in "_.'"): i += 1
        else:
            i += 1
        tokens.append((text[start:i], start, i))
    return tokens


def matching(tokens, start, opening='(', closing=')'):
    depth = 0
    for j in range(start, len(tokens)):
        if tokens[j][0] == opening: depth += 1
        elif tokens[j][0] == closing:
            depth -= 1
            if depth == 0: return j
    raise UnqualifiedTest('unbalanced_cpp_delimiters')


def definitions(tokens):
    result = []
    for i in range(len(tokens) - 1):
        name = tokens[i][0]
        if not name.isidentifier() or name in {'if','for','while','switch','catch','sizeof','alignof','decltype','noexcept'} or tokens[i+1][0] != '(':
            continue
        end = matching(tokens, i+1); j = end + 1
        if j >= len(tokens) or tokens[j][0] not in {'{','const','volatile','noexcept','override','final','&','[','-',':','requires','try','throw','__attribute__'}:
            continue
        while j < len(tokens) and tokens[j][0] not in {'{', ';', '=', '}'}:
            j += 1
        if j < len(tokens) and tokens[j][0] == '{':
            result.append((name, i, j, matching(tokens, j, '{', '}')))
    return result


CPP_LITERAL_WORDS = {'true','false','nullptr','sizeof','alignof','int','char','bool','long','short','unsigned','signed','float','double','wchar_t','char16_t','char32_t','u8','u','U','L'}


def instrument_cpp(solution, test, nonce):
    tokens = cpp_tokens(test)
    if re.search(r'^\s*#\s*(?:define|undef)\s+assert\b', test, re.M):
        raise UnqualifiedTest('test_redefines_assert_macro')
    source_tokens = cpp_tokens(solution)
    entries = {name for name, *_ in definitions(source_tokens) if name != 'main'}
    entries.update(source_tokens[i+1][0] for i,t in enumerate(source_tokens[:-1])
                   if t[0] in {'class','struct'} and source_tokens[i+1][0].isidentifier())
    if 'assert' in entries: raise UnqualifiedTest('candidate_defines_assert')
    if any(name in entries for name,*_ in definitions(tokens)):
        raise UnqualifiedTest('cpp_test_defines_candidate_entry_needs_review')
    calls = sum(t[0] in entries and tokens[i+1][0] == '(' for i,t in enumerate(tokens[:-1]))
    if not calls: raise UnqualifiedTest('candidate_entry_call_not_identified')
    mains = [definition for definition in definitions(tokens) if definition[0] == 'main']
    if len(mains) != 1: raise UnqualifiedTest('one_test_main_required')
    _, main_name, main_open, _ = mains[0]
    if any(t[0] == 'try' for t in tokens[main_name:main_open]):
        raise UnqualifiedTest('main_function_try_block_needs_review')
    assertions = []; qualified = 0
    for i, token in enumerate(tokens[:-1]):
        if token[0] != 'assert' or tokens[i+1][0] != '(': continue
        end = matching(tokens, i+1)
        nonliteral = any(t[0].isidentifier() and t[0] not in CPP_LITERAL_WORDS for t in tokens[i+2:end])
        number = qualified if nonliteral else None
        qualified += int(nonliteral)
        assertions.append((i, end, number))
    if qualified < 2: raise UnqualifiedTest('fewer_than_two_nonliteral_assert_sites')
    namespace = '_slf_' + nonce
    edits = [(tokens[main_open][2], tokens[main_open][2], '\n::' + namespace + '::Guard _slf_end_guard;\n')]
    for start, end, number in assertions:
        edits.append((tokens[start][1], tokens[start+1][2], '::' + namespace + '::mark(static_cast<bool>(('))
        edits.append((tokens[end][1], tokens[end][2], ')), ' + str(qualified if number is None else number) + ')'))
    instrumented = test
    for start, end, replacement in sorted(edits, reverse=True):
        instrumented = instrumented[:start] + replacement + instrumented[end:]
    prefix = 'SLF_REACHED_' + nonce
    helper = ('\n#include <cstdio>\n#include <cstdlib>\nnamespace ' + namespace + ' {\n'
        'static unsigned char seen[' + str(qualified) + '] = {};\n'
        'static void mark(bool ok, unsigned long n) { if (!ok) ::abort(); if (n < ' + str(qualified) + ') seen[n] = 1; }\n'
        'struct Guard { ~Guard() { unsigned long n=0; for(unsigned long i=0;i<' + str(qualified) + ';++i) n+=seen[i]!=0; '
        '::fprintf(stderr,"\\n' + prefix + ':%lu\\n",n); } };\n}\n')
    return helper + instrumented, dict(prefix=prefix, static_assert_sites=len(assertions),
        qualified_assert_sites=qualified, required_distinct_sites=max(2, math.ceil(qualified/2)),
        candidate_entry_call_sites=calls, witness='cpp_main_scope_guard_and_distinct_predicate_sites_v1')


def instrument_python(solution, test, nonce):
    source, tree = ast.parse(solution), ast.parse(test)
    global_entries = {node.name for node in source.body if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef))}
    methods = {child.name for node in source.body if isinstance(node,ast.ClassDef)
               for child in node.body if isinstance(child,(ast.FunctionDef,ast.AsyncFunctionDef))}
    entries = global_entries | methods
    if any(isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)) and node.name in global_entries for node in ast.walk(tree)):
        raise UnqualifiedTest('test_redefines_candidate_entry')
    for node in ast.walk(tree):
        targets = node.targets if isinstance(node,ast.Assign) else ([node.target] if isinstance(node,(ast.AnnAssign,ast.AugAssign,ast.NamedExpr)) else [])
        if any(isinstance(part,ast.Name) and part.id in global_entries for target in targets for part in ast.walk(target)):
            raise UnqualifiedTest('test_replaces_candidate_entry')
        if isinstance(node,ast.Global) and global_entries.intersection(node.names):
            raise UnqualifiedTest('test_rebinds_candidate_global')
    if not any(isinstance(node,ast.Call) and (getattr(node.func,'id',None) in entries or getattr(node.func,'attr',None) in entries) for node in ast.walk(tree)):
        raise UnqualifiedTest('candidate_entry_call_not_identified')
    prefix = 'SLF_REACHED_' + nonce; name = '_slf_' + nonce
    class Mark(ast.NodeTransformer):
        total = 0
        qualified = 0
        def visit_Assert(self, node):
            self.total += 1
            nonliteral = any(isinstance(part,(ast.Name,ast.Call,ast.Attribute,ast.Subscript)) for part in ast.walk(node.test))
            if not nonliteral: return node
            number = self.qualified; self.qualified += 1
            return [node, ast.Expr(ast.Call(func=ast.Name(name+'_mark',ast.Load()),args=[ast.Constant(number)],keywords=[]))]
    transformer = Mark(); tree = ast.fix_missing_locations(transformer.visit(tree))
    if transformer.qualified < 2: raise UnqualifiedTest('fewer_than_two_nonliteral_assert_sites')
    pre = 'import builtins as ' + name + '_b\n' + name + '_seen = ' + name + '_b.set()\ndef ' + name + '_mark(n):\n    ' + name + '_seen.add(n)\n'
    post = '\n__import__("sys").stderr.write("\\n' + prefix + ':" + ' + name + '_b.str(' + name + '_b.len(' + name + '_seen)) + "\\n")\n'
    return pre + ast.unparse(tree) + post, dict(prefix=prefix, static_assert_sites=transformer.total,
        qualified_assert_sites=transformer.qualified, required_distinct_sites=max(2,math.ceil(transformer.qualified/2)),
        witness='python_test_tail_and_distinct_assert_sites_v1')


def prepare(solution, test, lang, nonce=None):
    nonce = nonce or uuid.uuid4().hex
    if not re.fullmatch('[0-9a-f]{32}', nonce): raise ValueError('Witness nonce must be32hex')
    if lang == 'cpp': derived, evidence = instrument_cpp(solution, test, nonce)
    elif lang == 'py': derived, evidence = instrument_python(solution, test, nonce)
    else: raise UnqualifiedTest('unsupported_language')
    evidence.update(nonce=nonce, original_test_sha256=hashlib.sha256(test.encode()).hexdigest(),
        solution_sha256=hashlib.sha256(solution.encode()).hexdigest(),
        derived_test_sha256=hashlib.sha256(derived.encode()).hexdigest(),
        candidate_solution_modified=False, general_correctness_proven=False)
    return derived, evidence


def confirmed(execution, evidence):
    found = re.findall(r'^'+re.escape(evidence['prefix'])+r':([0-9]+)\s*$', execution.get('err',''), re.M)
    count = int(found[-1]) if found else None
    return dict(passed=execution.get('rc') == 0 and execution.get('timed_out') is False
        and execution.get('status') in {'pass','no_assert_pass'} and count is not None
        and evidence['required_distinct_sites'] <= count <= evidence['qualified_assert_sites'],
        distinct_sites_reached=count)
