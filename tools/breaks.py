#!/usr/bin/env python3
"""Which small breaks of the changed lines do the tests miss?

    tools/breaks.py github/main -- tools/dev python -m pytest -q -x tests/test_held.py

Each break is made in a throwaway worktree of HEAD, one at a time. Exit 1 if any goes unnoticed. It sees changed .py files only.
"""
import argparse
import ast
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

OPPOSITE = {ast.Lt: "<=", ast.LtE: "<", ast.Gt: ">=", ast.GtE: ">", ast.Eq: "!=", ast.NotEq: "==",
            ast.Is: "is not", ast.IsNot: "is", ast.In: "not in", ast.NotIn: "in"}


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def changed_lines(base):
    """{file: changed line numbers}, tests left out."""
    changed, file = {}, None
    for line in git("diff", "-U0", "--no-ext-diff", f"{base}...HEAD", "--", "*.py").splitlines():
        if line.startswith("+++ "):
            file = line[6:] if line.startswith("+++ b/") else None
        elif file and not file.startswith("tests/") and (hunk := re.match(r"@@ \S+ \+(\d+)(?:,(\d+))? @@", line)):
            start, count = int(hunk[1]), int(hunk[2] or 1)
            changed.setdefault(file, set()).update(range(start, start + count))
    return changed


def replacements(source, node):
    """(node to replace, its new text) for each way to break this node."""
    text = lambda part: ast.get_source_segment(source, part)
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        yield node, f"({text(node.left)} {OPPOSITE[type(node.ops[0])]} {text(node.comparators[0])})"
    if isinstance(node, ast.BoolOp):
        joiner = " or " if isinstance(node.op, ast.And) else " and "
        yield node, "(" + joiner.join(f"({text(value)})" for value in node.values) + ")"
    if isinstance(node, (ast.If, ast.IfExp)):
        yield node.test, "True"
        yield node.test, "False"
    if isinstance(node, ast.comprehension):
        yield from ((test, "True") for test in node.ifs)
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Slice):
        yield node, text(node.value)
    if isinstance(node, ast.Return) and node.value is not None:
        yield node.value, "None"


def broken_versions(source, lines):
    """(line, old text, new text, whole broken source) for every break on these lines."""
    rows = source.encode().splitlines(keepends=True)
    offset = lambda line, column: sum(map(len, rows[:line - 1])) + column
    for node in ast.walk(ast.parse(source)):
        for part, new in replacements(source, node):
            if part.lineno in lines and "__name__" not in ast.get_source_segment(source, part):  # no test runs a file as the program
                start, end = offset(part.lineno, part.col_offset), offset(part.end_lineno, part.end_col_offset)
                whole = source.encode()
                yield part.lineno, whole[start:end].decode(), new, (whole[:start] + new.encode() + whole[end:]).decode()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base")
    parser.add_argument("--most", type=int, default=40, help="breaks to try, spread evenly over the change")
    split = sys.argv.index("--") if "--" in sys.argv else len(sys.argv)
    options, test = parser.parse_args(sys.argv[1:split]), sys.argv[split + 1:]
    if not test:
        parser.error("no test command given after --")

    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="breaks-") as copy:
        repo = Path(git("rev-parse", "--show-toplevel").strip())
        git("worktree", "add", "--quiet", "--detach", copy, "HEAD")  # not a plain copy: tests ask git too
        for name in ("roms", "cache"):
            if (repo / name).exists() and not (Path(copy) / name).exists():
                (Path(copy) / name).symlink_to((repo / name).resolve())
        # Python takes two files of one size and one second for the same, so a break could run as the code before it.
        environment = os.environ | {"PYTHONDONTWRITEBYTECODE": "1"}

        def failure(limit=None):
            """What the tests say when they fail, None when they pass."""
            try:
                ran = subprocess.run(test, cwd=copy, env=environment, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=limit)
                return ran.stdout or "no words" if ran.returncode else None
            except subprocess.TimeoutExpired:
                return "too slow"

        began = time.monotonic()
        if why := failure():
            sys.exit(f"the tests fail before anything is broken:\n{why[-1500:]}")
        limit = 3 * (time.monotonic() - began) + 10

        breaks = [(file, *broken) for file, lines in changed_lines(options.base).items()
                  for broken in broken_versions((Path(copy) / file).read_text(), lines)]
        if not breaks:
            sys.exit("nothing to break on the changed lines: this says nothing about the tests")
        tried = breaks[::-(-len(breaks) // options.most)]
        missed = []
        for file, line, old, new, broken in tried:
            path = Path(copy) / file
            whole = path.read_text()
            path.write_text(broken)
            if failure(limit) is None:
                missed.append((file, line, old, new))
            path.write_text(whole)

    git("worktree", "prune")
    for file, line, old, new in missed:
        print(f"MISSED {file}:{line}: {' '.join(old.split())}  ->  {' '.join(new.split())}")
    print(f"{len(tried) - len(missed)} of {len(tried)} breaks noticed ({len(breaks)} possible)")
    sys.exit(bool(missed))


if __name__ == "__main__":
    main()
