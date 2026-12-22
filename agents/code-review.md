# Code review

Review github main (`git fetch github`, then a worktree of `github/main` or `git show`; the checkout in
`~/code/metroid-explorer` is old) for bugs and quality, focusing on files changed since the last review
(`git log --since=... --stat`). Read-only analysis plus tiny CPU-light checks (`tools/dev python -c ...`,
`nix run nixpkgs#ruff -- check`, single small test files); no explorations, no edits, no commits, no other machines.
The owner's style rules are in `~/.claude/CLAUDE.md` (simplicity, few comments, immutability, no duplication, deep
modules, no hidden coupling).

Where things go: everything in `~/explorer` (see the README's "Working on it"), nothing loose in the home folder, `~/code` or
`/tmp`. Once a result is in FINDINGS its data goes, without asking.
A worktree to look at: `tools/worktree review`.

Look for, most important first:
1. Bugs: wrong results, hidden coupling (e.g. place tuple layouts parsed in several files), resume/checkpoint
   mismatches, determinism breaks (unstable sorts, set/dict order, machine-dependent floats), frame/step accounting,
   main/worker races, options silently ignored, caches that grow without bound.
2. Duplicated decisions count as BUGS, not quality: the same rule (what counts as new, what a holder is, how a
   route is walked, how a bench is copied) written in two or more places, so one copy can drift. Search for it
   actively in every changed file (grep the rule's key comparison across the repo and branches). For each, name every
   copy, say how they already differ, and propose the one shared function. Don't wait for a drift to show; a second
   copy is enough.
3. Quality: other duplication, dead code, misleading names/comments, Metroid knowledge outside `metroid/` and hand
   places, unexplained magic numbers.

Report a ranked list: file:line, what's wrong, a concrete failure scenario, confidence (confirmed / likely /
possible), a one-or-two-sentence fix. Separate bugs from quality. Before ending, re-check: did any finding from the previous review go unfixed? List it again at the top.
