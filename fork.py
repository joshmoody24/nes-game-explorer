"""
A run's facts copied into a new file as a long fork of it: the same history under a new name, going on with other
options (a run's own are fixed: go_explore.Policy). Its next chunk runs by the new policy like any run's (run.py, tools/supervise).
The source is only read. settings["forked from"] holds the source's name, policy, settings and last chunk.

Usage: python fork.py <source facts file> <run id> <new facts file> <new name> "<why, one sentence>" [go_explore flags...]
"""
import json
import sys
from contextlib import closing
from pathlib import Path

import facts
import go_explore
from suite_fork import placed_as

REPLAYED = {name: getattr(go_explore.Settings, name) for name in go_explore.PLACED_BY} | {"keep_saves": None}  # what a replay of the old chunks reads of the policy, and what a policy without it means


def fork(source, run, target, name, why, flags):
    """Makes the fork at target (a path); what it changed of the policy, as {option: (before, after)}."""
    if Path(target).exists():
        raise SystemExit(f"{target} exists: fork into a new file")
    row, old = facts.run_row(source, run), facts.policy(source, run)
    new = go_explore.as_noted(go_explore.policy_of(go_explore.parse_arguments([name, *placed_as(old), *flags])[0]))
    if row.get("compacted"):
        raise SystemExit(f"run {run}'s facts were compacted (replay.compact): fork the full ones")
    facts.refuse_older(source, run)
    go_explore.refuse_deleted(run, old, [option for option, value in old.items() if value and option not in go_explore.BUILT_IN])
    if fixed := {option: (old.get(option, unnamed), new[option]) for option, unnamed in REPLAYED.items() if old.get(option, unnamed) != new[option]}:
        raise SystemExit(f"a fork can't change how the saves so far were placed or pruned: {fixed}")
    chunks = facts.chunks_written(source, run)
    was = {"name": row["name"], "through chunk": chunks - 1, "through frame": facts.frames_so_far(source, run), "policy": old,
           "settings": json.loads(row["settings"] or "{}"), "purpose": row["purpose"]}
    with closing(facts.connect(target)) as copy:
        source.backup(copy)
    with closing(facts.connect(target)) as copy, facts.writing(copy):  # connected again: today's columns
        copy.execute("UPDATE runs SET name = ?, purpose = ?, policy = ?, settings = ?, ended_at = NULL, outcome = NULL WHERE id = ?",
                     (name, f"{why} (a fork of {row['name']} after its chunk {chunks - 1})", json.dumps(new, sort_keys=True),
                      json.dumps({"flags": flags, "forked from": was} | {name: was["settings"][name] for name in go_explore.PLAYER_NOTES if name in was["settings"]}), run))
    return {option: (old.get(option), new.get(option)) for option in sorted(old.keys() | new.keys()) if old.get(option) != new.get(option)}


if __name__ == "__main__":
    if len(sys.argv) < 6:
        raise SystemExit(__doc__)
    source_file, run_id, target_file, fork_name, reason, *fork_flags = sys.argv[1:]
    changed = fork(facts.reader(source_file), int(run_id), target_file, fork_name, reason, fork_flags)
    print(f"{fork_name} forks run {run_id} of {source_file} into {target_file}; changed: {changed}")
