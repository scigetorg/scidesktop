#!/usr/bin/env python3
"""Every check of a deleted shell suite has a pytest test that names it.

    python3 test/port-check.py [base]        # base: origin/main

A shell suite reports each check with `pass "<message>"`. When a change
deletes a suite from test/, each of its messages, as written in the script
(`${var}` and all), must appear in a `ports` marker on a pytest test:

    @pytest.mark.ports("smoke.sh", "jupyter responds", "desktop route serves")

A marker naming a message its deleted suite does not have also fails, so a
typo cannot hide a lost check.
"""
import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PASS = re.compile(r"""\bpass\s+(?:"((?:[^"\\]|\\.)*)"|'([^']*)')""")


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout


def deleted_suites(base):
    before = set(git("ls-tree", "--name-only", base, "test/").split())
    return sorted(p for p in before if p.endswith(".sh") and not (ROOT / p).exists())


def messages(base, path):
    return {a or b for a, b in PASS.findall(git("show", f"{base}:{path}"))}


def ported():
    """(script, message) pairs from the ports markers of every test file."""
    pairs = {}
    for path in [*ROOT.glob("components/*/tests/**/test_*.py"), *ROOT.glob("test/**/test_*.py")]:
        for node in ast.walk(ast.parse(path.read_text(), str(path))):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "ports"):
                continue
            args = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
            for message in args[1:]:
                pairs.setdefault((args[0], message), f"{path.relative_to(ROOT)}:{node.lineno}")
    return pairs


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else "origin/main"
    marked = ported()
    failed = 0
    known = set()
    for path in deleted_suites(base):
        script = Path(path).name
        for message in sorted(messages(base, path)):
            known.add((script, message))
            if (script, message) not in marked:
                print(f"  FAIL  {script}: no test names the check {message!r}")
                failed += 1
    deleted = {script for script, _ in known}
    for (script, message), where in sorted(marked.items()):
        if script in deleted and (script, message) not in known:
            print(f"  FAIL  {where}: {script} has no deleted check {message!r}")
            failed += 1
    print(f"port check: {len(known)} checks of deleted suites, {failed} failures")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
