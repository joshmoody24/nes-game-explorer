# Standing briefs for background agents

Read-only, CPU-light helpers that run on a schedule (Claude Code cron jobs in the working session) so they can't be
forgotten. Each brief is given to a fresh general-purpose subagent together with what changed since its last run
(`git log --since`). They report back; the main session decides and runs anything heavy.

Every brief for an agent that runs anything says these two things:

- Where things go: everything in `~/explorer` (see the README's "Working on it"), nothing loose in the home folder, `~/code` or
  `/tmp`. Once a result is in FINDINGS its data goes, without asking.
- Never wait with `pgrep -f` on a pattern that is in your own command line: it finds itself and waits for ever (13 such waiters had
  to be stopped on Dec 22). Wait on a PID (`tools/waitpid`) or a file.

The briefs:

- `auditor.md`: every ~6 h. Experiments and workflow: method problems, faster tests, better hypotheses, rework.
- `code-review.md`: every ~12 h. Bugs and quality in code changed since the last review.
- `research.md`: on demand, when a question comes up that the literature may answer.
