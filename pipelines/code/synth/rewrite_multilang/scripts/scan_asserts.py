import json, re, sys, glob, collections
PHP_ASSERT = re.compile(r"(?<![\w$>:])assert\s*\(")
PHP_OTHER = re.compile(r"throw\s+new|exit\s*\(\s*[1-9]|\bdie\s*\(|!==|===.*\?|echo\s+['\"](?:FAIL|fail)")
CS_DBG = re.compile(r"\b(?:Debug|Trace)\.Assert\s*\(")
CS_OTHER = re.compile(r"throw\s+new|Environment\.Exit\s*\(\s*[1-9]|Assert\.(?:AreEqual|IsTrue|Equal)|\bCheck\w*\s*\(|\bAssert\w*\s*\(")
def scan(paths, label):
    c = collections.Counter()
    for p in paths:
        for line in open(p):
            r = json.loads(line)
            lang = r.get("lang"); t = r.get("tests") or ""
            if lang == "php":
                c["php"] += 1
                if PHP_ASSERT.search(t):
                    c["php_assert"] += 1
                    if not PHP_OTHER.search(t): c["php_assert_only"] += 1
            elif lang == "csharp":
                c["cs"] += 1
                if CS_DBG.search(t):
                    c["cs_dbgassert"] += 1
                    t2 = CS_DBG.sub("", t)
                    if not CS_OTHER.search(t2): c["cs_dbgassert_only"] += 1
    print(label, dict(c))
scan(sys.argv[2:], sys.argv[1])
