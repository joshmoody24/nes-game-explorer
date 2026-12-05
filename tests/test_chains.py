from chains import Chains

A, B = ("scroll", 0, 0, 1, 1), ("scroll", 0, 0, 1, 0)
RECORD = ("record", ("room", 0, 0), 300, 7)


def test_a_chain_lasts_exactly_its_patience_in_misses():
    chains = Chains(1, patience=1000)
    chains.result(0, from_chain=False, ground=[A])
    tries = 0
    while chains.of[0] is not None:
        chains.result(0, from_chain=True, ground=[])
        tries += 1
    assert tries == 1000 and chains.ended == [1000]


def test_records_neither_start_nor_refill_a_chain():
    chains = Chains(1, patience=2)
    chains.result(0, from_chain=False, ground=[RECORD])
    assert chains.of[0] is None
    chains.result(0, from_chain=False, ground=[A])
    chains.result(0, from_chain=True, ground=[RECORD])
    assert chains.of[0].misses_left == 1


def test_archive_tries_dont_take_a_chain_over():
    chains = Chains(1, patience=5)
    chains.result(0, from_chain=False, ground=[A])
    chains.result(0, from_chain=False, ground=[B])
    chains.result(0, from_chain=False, ground=[])
    assert chains.of[0].places == [A] and chains.of[0].misses_left == 5


def test_the_head_is_the_place_whose_tries_ended_in_the_most_different_places():
    chains = Chains(1, patience=50)
    chains.result(0, from_chain=False, ground=[A])
    chains.result(0, from_chain=True, ground=[B], start=A, end=B)
    rows = {A: [3], B: [7]}
    assert chains.head(0, lambda p: rows[p]) == 7  # B untried: variety 1; A: 2 ends / 2 = 1, tie to the newest
    for _ in range(4):
        chains.result(0, from_chain=True, ground=[], start=B, end=("scroll", 0, 0, 9, 9))  # a funnel: always one end
    assert chains.head(0, lambda p: rows[p]) == 3
    assert chains.head(0, lambda p: []) is None and chains.of[0] is None  # nothing live: the chain ends


def test_a_chain_keeps_only_its_newest_finds():
    from chains import FRONT
    chains = Chains(1, patience=5)
    chains.result(0, from_chain=False, ground=[("scroll", 0, 0, 0, 0)])
    for k in range(1, 20):
        chains.result(0, from_chain=True, ground=[("scroll", 0, 0, k, 0)])
    assert chains.of[0].places == [("scroll", 0, 0, k, 0) for k in range(20 - FRONT, 20)]
