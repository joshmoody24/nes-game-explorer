# Code review

Review code in `~/code/metroid-explorer` for bugs and quality, focusing on files changed since the last review
(`git log --since=... --stat`). Read-only analysis plus tiny CPU-light checks (`nix develop -c python -c ...`,
`nix run nixpkgs#ruff -- check`, single small test files); no explorations, no edits, no commits, no other machines.
The owner's style rules are in `~/.claude/CLAUDE.md` (simplicity, few comments, immutability, no duplication, deep
modules, no hidden coupling).

Look for, most important first:
1. Bugs: wrong results, hidden coupling (e.g. place tuple layouts parsed in several files), resume/checkpoint
   mismatches, determinism breaks (unstable sorts, set/dict order, machine-dependent floats), frame/step accounting,
   main/worker races, options silently ignored, caches that grow without bound.
2. Quality: duplication, dead code, misleading names/comments, Metroid knowledge outside `metroid.py` and hand
   places, unexplained magic numbers.

Report a ranked list: file:line, what's wrong, a concrete failure scenario, confidence (confirmed / likely /
possible), a one-or-two-sentence fix. Separate bugs from quality.
