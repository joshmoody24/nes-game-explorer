"""fork.py makes a long fork of a run from its facts, whatever options its code had then. (How a fork under another keep
rule replays: test_replayed_equals_live.py.)"""
import json

import pytest

import facts
import fork
import go_explore
import keep

FLAGS = ["--keep-saves", "10000000", "--item-age", "--proven-stays"]
# P4's policy (Dec 23), with the options deleted since.
P4 = {"borrow_habits": False, "even_draw": False, "freeze_items": True, "gear_items": False, "item_age": True, "judge_moments": True,
      "keep_by": "productive", "keep_rule": keep.NESTED_ITEMS, "keep_saves": 10_000_000, "pair_fresh": False, "pair_power": None,
      "place_grain": 1.0, "place_tries": False, "plain_tries": False, "prefer_young": True, "proven_stays": True, "refill_prior": False,
      "thin_interior": False, "value_off": True}


@pytest.fixture
def source(tmp_path):
    connection = facts.connect(tmp_path / "source.sqlite")
    run = facts.new_run(connection, "how far it gets", name="P4", policy=P4, settings={"seed": 83}, ended_at="then", outcome={"rooms": 373, "held": {"since": 5}})
    with connection:
        facts.append(connection, "saves", {"run": [run], "row": [0], "chunk": [1], "place": ["('scroll', 0, 0, 0, 0)"], "inherits": [0]})
        connection.execute("INSERT INTO chunk_codes (run, chunk, code) VALUES (1, 0, 'f885387'), (1, 1, 'f885387'), (1, 2, 'f885387')")  # chunk 2 was stopped midway
    return connection


def test_a_run_of_older_code_forks_onto_todays_rule(source, tmp_path):
    changed = fork.fork(source, 1, tmp_path / "fork.sqlite", "P5", "keeps its boss kills", FLAGS)
    assert changed["keep_rule"] == (keep.NESTED_ITEMS, keep.RULE)
    forked = facts.connect(tmp_path / "fork.sqlite")
    go_explore.check_policy(forked, 1, go_explore.policy_of(go_explore.parse_arguments(["P5", *FLAGS])[0]))
    assert facts.keep_rules(forked, 1) == {0: keep.NESTED_ITEMS, 1: keep.NESTED_ITEMS}
    row = facts.run_row(forked, 1)
    was = json.loads(row["settings"])["forked from"]
    assert (row["name"], row["ended_at"], json.loads(row["outcome"])) == ("P5", None, {"held": {"since": 5}})  # what the run once held
    assert (was["name"], was["through chunk"], was["policy"], was["settings"]) == ("P4", 1, P4, {"seed": 83})
    assert facts.run_row(source, 1)["name"] == "P4" and facts.policy(source, 1) == P4


@pytest.mark.parametrize("flags", [["--keep-saves", "5000", "--item-age"], [*FLAGS, "--place-grain", "0.5"]])
def test_a_fork_cant_change_what_its_old_chunks_replay_by(source, tmp_path, flags):
    with pytest.raises(SystemExit, match="can't change"):
        fork.fork(source, 1, tmp_path / "fork.sqlite", "P5", "why", flags)
    assert not (tmp_path / "fork.sqlite").exists()


def test_a_run_with_a_deleted_option_on_isnt_forked(source, tmp_path):
    facts.update_run(source, 1, policy=json.dumps(P4 | {"pair_fresh": True}))
    with pytest.raises(SystemExit, match="ran with --pair-fresh on, which this code no longer has"):
        fork.fork(source, 1, tmp_path / "fork.sqlite", "P5", "why", FLAGS)
    assert not (tmp_path / "fork.sqlite").exists()


def test_a_fork_never_writes_over_a_file(source, tmp_path):
    with pytest.raises(SystemExit, match="exists"):
        fork.fork(source, 1, tmp_path / "source.sqlite", "P5", "why", FLAGS)
