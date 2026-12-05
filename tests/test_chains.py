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


def test_the_head_is_the_least_tried_live_save_of_the_chain():
    chains = Chains(1, patience=5)
    chains.result(0, from_chain=False, ground=[A])
    chains.result(0, from_chain=True, ground=[B])
    rows = {A: [3], B: [7]}
    assert chains.head(0, lambda p: rows[p], {3: 10, 7: 2}) == 7
    assert chains.head(0, lambda p: [], {}) is None and chains.of[0] is None  # nothing live: the chain ends


def test_a_chain_keeps_only_its_newest_finds():
    from chains import FRONT
    chains = Chains(1, patience=5)
    chains.result(0, from_chain=False, ground=[("scroll", 0, 0, 0, 0)])
    for k in range(1, 20):
        chains.result(0, from_chain=True, ground=[("scroll", 0, 0, k, 0)])
    assert chains.of[0].places == [("scroll", 0, 0, k, 0) for k in range(20 - FRONT, 20)]


def test_a_place_that_keeps_killing_leaves_the_front():
    from chains import DEATH_TRAP
    chains = Chains(1, patience=100)
    chains.result(0, from_chain=False, ground=[A])
    chains.result(0, from_chain=True, ground=[B], start=A)
    for _ in range(DEATH_TRAP):
        chains.result(0, from_chain=True, ground=[], start=B, died=True)
    assert chains.of[0].places == [A]
    for _ in range(DEATH_TRAP):
        chains.result(0, from_chain=True, ground=[], start=A, died=True)
    assert chains.of[0] is None  # every place a death trap: the chain ends


C = ("scroll", 0, 0, 2, 0)


def test_a_chain_started_on_a_haul_keeps_the_haul():
    chains = Chains(1, patience=3, frugal=True)
    chains.spendables = {"m": 0.01}
    chains.know({"m": 0})
    chains.result(0, from_chain=False, ground=[A], finds=[(A, {"m": 5})], start_held={"m": 0})  # picked up the run's best
    assert chains.of[0].haul == {"m": 5}
    # a known place reached still holding the haul is ground the first time; spending it isn't
    chains.result(0, from_chain=True, ground=[], finds=[(B, {"m": 5})])
    assert B in chains.of[0].places and chains.of[0].misses_left == 3
    chains.result(0, from_chain=True, ground=[C], finds=[(C, {"m": 0})])
    assert C not in chains.of[0].places and chains.of[0].misses_left == 2
    chains.result(0, from_chain=True, ground=[], finds=[(B, {"m": 5})])
    assert chains.of[0].misses_left == 1
    held = {1: {"m": 0}, 2: {"m": 5}}
    assert chains.head(0, lambda place: [1, 2], [0, 9, 9], held.get) == 2


def test_without_frugal_chains_finds_change_nothing():
    chains = Chains(1, patience=3)
    chains.result(0, from_chain=False, ground=[A], finds=[(A, {"m": 5})], start_held={"m": 0})
    assert chains.of[0].haul is None


def test_a_chain_from_a_save_holding_the_best_keeps_it():
    chains = Chains(1, patience=3, frugal=True)
    chains.spendables = {"m": 0.01}
    chains.know({"m": 5})
    chains.result(0, from_chain=False, ground=[A], finds=[(A, {"m": 5})], start_held={"m": 5})
    assert chains.of[0].haul == {"m": 5}  # a lineage holding the haul keeps it
    chains.of[0] = None
    chains.result(0, from_chain=False, ground=[A], finds=[(A, {"m": 4})], start_held={"m": 5})
    assert chains.of[0] is None  # the try that would start it spent it


def test_a_rarer_spendable_takes_over_and_other_bytes_never_start_one():
    chains = Chains(1, patience=3, frugal=True)
    chains.spendables = {"energy": 0.2, "m": 0.01}
    chains.know({"energy": 10, "m": 5, "timer": 0})
    chains.result(0, from_chain=False, ground=[A], finds=[(A, {"energy": 10, "m": 4, "timer": 9})], start_held={"energy": 9, "m": 4, "timer": 0})
    assert chains.of[0].haul == {"energy": 10}
    chains.result(0, from_chain=True, ground=[B], finds=[(B, {"energy": 9, "m": 5, "timer": 12})], start_held={"energy": 10, "m": 4, "timer": 9})
    assert chains.of[0].haul == {"m": 5}  # the rarer spendable takes over
