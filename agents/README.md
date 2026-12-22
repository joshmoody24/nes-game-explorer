# Standing briefs for background agents

Read-only, CPU-light helpers that run on a schedule (Claude Code cron jobs in the working session) so they can't be
forgotten. Each brief is given to a fresh general-purpose subagent together with what changed since its last run
(`git log --since`). They report back; the main session decides and runs anything heavy.

- `auditor.md`: every ~6 h. Experiments and workflow: method problems, faster tests, better hypotheses, rework.
- `code-review.md`: every ~12 h. Bugs and quality in code changed since the last review.
- `research.md`: on demand, when a question comes up that the literature may answer.
