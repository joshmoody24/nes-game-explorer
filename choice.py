"""
Choice: which save a worker tries next, drawn from the archive's live saves by their weights().
Choice reads the archive; the archive doesn't know about it.
"""
import itertools

import numpy as np
import scipy.special

import game
from column import Column
from keep import Watcher
import hoard
from places import is_record, room_of
from supplies import scale

GAME = game.current()
# Choices between recomputing the weights: at least this many, or 0.1% of the archive, so the weights stay about
# as fresh at any size while their cost per choice stays flat (a quarter of a 1M-save run's time).
WEIGHTS_REUSE = 200
OPTIMISM = 0.9  # the share of the chance's spread below the weight: hopeful, not the middle


class Choice:
    def __init__(self, archive, value=None, ucb=False, debt_share=0.0, pair_fresh=False, pair_power=None, screen_share=False, block_tries=False, best_per_place=False):
        """value: a learned value.Value that scales each save's weight, or None. ucb (temporary, UCB bench): the try count
        and the value's scale give way to optimistic_chance.
        debt_share (--debt-share, 0: off): the share of picks kept for saves in debt (in_debt).
        pair_fresh (--pair-fresh): a save's weight also falls, like with its own tries (tries_penalty), with the tries
        started from the least tried (item entry, room) pair it is of (Crowds.least_pair_tries): Go-Explore's cell that
        includes what you hold, so the few holders of a new item get the tries wherever they carry it, with no share
        set by hand. pair_power (--pair-power): that fall's power, the per-save tries' own when None.
        screen_share (--screen-share): each screen x item set gets an equal share of picks (screen_shares).
        block_tries (--block-tries): tries counted per coarse block, not per save (block_weights).
        best_per_place (--best-per-place): a place's share goes to the save there carrying the most supplies (best_shares)."""
        self.archive, self.value, self.ucb = archive, value, ucb
        self.debt_share, self.pair_fresh, self.pair_power = debt_share, pair_fresh, pair_power
        self.screen_share, self.block_tries = screen_share, block_tries
        self.block_of_row, self.block_numbers = [], {}  # see block_weights
        self.best_per_place = best_per_place
        self.cached = None  # (archive size, live rows, their cumulative weights, uses)
        self.chosen_context = None  # the last pick's context just before it was chosen: what a value reading context learns from

    def pick(self, rng):
        """The save to try next. The weights take time proportional to the archive, so they are reused for
        WEIGHTS_REUSE choices while it grows under 1%."""
        size, rows, cumulative, uses = self.cached or (0, None, None, WEIGHTS_REUSE)
        if uses >= max(WEIGHTS_REUSE, size // 1000) or len(self.archive.places) > size * 1.01:
            live = np.flatnonzero(self.archive.active.view())
            weights = self.weights(live)
            rows, cumulative = live[weights > 0], cumulative_of(weights[weights > 0])
            size, uses = len(self.archive.places), 0
        position = int(cumulative.searchsorted(rng.random(), side="right"))
        index = int(rows[position])
        if not self.archive.states.live(index):  # retired since the weights were computed: recompute
            self.cached = None
            return self.pick(rng)
        self.cached = (size, rows, cumulative, uses + 1)
        self.chosen_context = context(self.archive, [index])[0]
        self.archive.chosen(index)
        if self.value is not None:
            # The context is the group's: one pick changes it for every save in the group (code review Dec 16). Its
            # live saves: no value is ever asked of a retired one again.
            crowds = self.archive.crowds
            self.value.stale(self.archive.rows.view()[crowds.live_at[crowds.group_of[index]]])
        return index

    def weights(self, rows):
        """The worth of the live saves rows: rarely tried, one of few saves at its place, showing a rare look, its measure
        moving, valued. Only live rows: rows are never removed, so weighing every row ever kept grew with the run's whole
        history."""
        archive = self.archive
        times_chosen = archive.attention.times_chosen.view()[rows]
        # Saves at the same place share its weight: the value scores a try from a save, so without this a crowded place
        # takes nearly every try (m10race arm O).
        place_share = self.best_shares(rows) if self.best_per_place else self.place_shares(rows)
        weights = (self.optimistic_chance(rows) if self.ucb else self.block_weights(rows) if self.block_tries else tries_penalty(times_chosen) * place_share)
        if self.ucb:
            weights = weights * place_share
        # A measure that keeps setting records (a boss's health going down) is worth pushing; one that set a record or two
        # and stopped is likely noise.
        weights = weights * counts_at(archive.records.records_per_measure, archive.records.measure_of.view()[rows]) ** GAME.measure_momentum
        weights = weights * counts_at(archive.looks.counts, archive.looks.look_of.view()[rows]) ** -GAME.novelty
        if self.value is not None and not self.ucb:
            weights = weights * self.value.scale(archive.rows.view()[rows], context(archive, rows))
        if self.pair_fresh:
            weights = weights * tries_penalty(archive.crowds.least_pair_tries(rows), self.pair_power)
        if self.screen_share:
            weights = weights * self.screen_shares(rows)
        return self.in_debt(rows, weights) if self.debt_share else weights

    def in_debt(self, rows, weights):
        """weights with debt_share of the total kept for the saves in debt (Crowds.debt), when there are any and any others:
        split evenly over the (item entry, room) pairs in debt, each pair's part divided by 1 + its dry streak
        (Crowds.pair_dry) / GAME.debt_give_up so a pair at a wall is softly given up (the share then falls short), and
        shared among the pair's saves by the weights they had. Bomb holders got 46% of Q4's tries and 0.9% of those next
        to a room no bomb holder had stood in; none reached Norfair, where a bomb floor blocks everything (Dec 17)."""
        crowds = self.archive.crowds
        groups = crowds.room_group_of.view()[rows]
        of_group = np.bincount(groups, weights, minlength=len(crowds.room_of_group))
        pairs = {pair: members for pair, members in crowds.pairs_owed(rows).items() if of_group[members].sum() > 0}
        indebted = np.zeros(len(of_group), bool)
        indebted[[group for members in pairs.values() for group in members]] = True
        rest = of_group[~indebted].sum()
        if not pairs or not rest > 0:
            return weights
        each = self.debt_share / (1 - self.debt_share) * rest / len(pairs)
        scale = np.zeros(len(of_group))
        for (entry, room), members in pairs.items():
            scale[members] += each / (1 + crowds.pair_dry[crowds.stood[entry][room]] / GAME.debt_give_up) / of_group[members].sum()
        return np.where(indebted[groups], scale[groups] * weights, weights)

    def optimistic_chance(self, rows):
        """A hopeful guess of the chance a try from each save finds something (found_something): the value's
        guess from its memory, at the archive's rate, counted as prior_tries (measured from how much saves really differ), plus the save's own tries; the OPTIMISM point of what that
        leaves possible. Only tries that found nothing pull a save down, and a save little tried stays hopeful. Before
        the value has a model, or for a save it doesn't remember, the guess is the archive's rate so far."""
        archive, attention = self.archive, self.archive.attention
        tried, found = attention.times_chosen.view()[rows], attention.found.view()[rows]
        live = archive.active.view()  # a beaten save's tries live on in the save that took them over
        rate = (attention.found.view()[live].sum() + 1) / (attention.times_chosen.view()[live].sum() + 2)
        guess = np.full(len(rows), np.nan) if self.value is None else self.value.predicted(archive.rows.view()[rows], context(archive, rows))
        # The value is a chance over a save's whole future (value.target), the tries per try: the value ranks saves, the
        # archive's rate sets the level (code review, Dec 15: unscaled, a little-tried save stayed ~3x too hopeful).
        known = ~np.isnan(guess)
        per_try = guess * rate / guess[known].mean() if known.any() else guess
        guess = np.clip(np.where(known, per_try, rate), 1e-6, 1 - 1e-6)
        strength = prior_tries(attention.times_chosen.view()[live], attention.found.view()[live])
        return scipy.special.betaincinv(strength * guess + found, strength * (1 - guess) + tried - found, OPTIMISM)

    def block_weights(self, rows):
        """Each live save's weight from its block, the block's tries penalty shared by the block's live saves. A block is
        4 x 4 places of one screen, or one measure's records in one room (record_block), with one item set. Tries
        counted per save leave ~1 try on each of a big archive's saves, so a new save at the front is barely preferred;
        counted per block, a new block is preferred as much as a bare explorer prefers a new place (Dec 18: from PF1's
        stalled archive, a bare explorer picking ~5,000 coarse places by 1/sqrt(1 + picks) crossed into Norfair 8 of 8;
        the full explorer 0 of 16)."""
        archive = self.archive
        while len(self.block_of_row) < len(archive.places):  # saves are only added, so each row's block is found once
            self.block_of_row.append(self.block_numbers.setdefault(block_of(archive.places[len(self.block_of_row)]), len(self.block_numbers)))
        keys = np.column_stack([np.asarray(self.block_of_row, np.int64)[rows], archive.crowds.kit_of.view()[rows]])
        _, block, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
        block = block.ravel()
        tries = np.bincount(block, archive.attention.times_chosen.view()[rows].astype(float))
        return tries_penalty(tries)[block] / counts[block]

    def screen_shares(self, rows):
        """Each live save's share of its screen x item set: 1 / the live saves there, so every screen a kit has stood on
        draws picks alike, however many places or saves it holds. A save not at a scroll place is a screen of its own.
        (Dec 18: a bare explorer picking evenly over ~5,000 coarse map blocks crossed the corridor into Norfair from
        PF1's stalled archive 8 of 8; the full explorer, picking per save, 0 of 14. Rooms are too coarse: one
        corridor is one room.)"""
        crowds = self.archive.crowds
        screens = place_numbers(self.archive, rows)[:, :2]
        unknown = np.isnan(screens).any(axis=1)
        keys = np.column_stack([np.where(unknown, -1, screens[:, 0]), np.where(unknown, rows, screens[:, 1]), crowds.kit_of.view()[rows]])
        _, block, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
        return 1 / counts[block.ravel()]

    def best_shares(self, rows):
        """Each live save's share of its place: all of it to the save(s) there ranked best (lasting_worth), none to the
        rest, as a player keeps the one best save of a spot rather than every save no other beats on every byte. The
        keep rule still keeps them (Dec 18: pf1stall held 48% of its saves at places holding 5+, the best and worst a
        median 50 energy apart, and 72% of tries from such places started from a weaker one)."""
        archive = self.archive
        # The groups place_shares shares by (a room's records are one), each item set apart: what an item is worth
        # before it has opened anything is still open (Dec 18: by the tally alone ~80 pickup-history bits look like
        # upgrades), so a new item is never ranked against an old one; only supplies are.
        _, places = np.unique(np.column_stack([archive.crowds.group_of.view()[rows], archive.crowds.kit_of.view()[rows]]), axis=0, return_inverse=True)
        places = places.ravel()
        _, rank = np.unique(lasting_worth(archive, rows)[1:].T, axis=0, return_inverse=True)
        rank = rank.ravel()
        best_of_place = np.full(places.max() + 1 if len(places) else 0, -1)
        np.maximum.at(best_of_place, places, rank)
        top = rank == best_of_place[places]
        return top / np.bincount(places, top)[places]

    def place_shares(self, rows):
        """Each live save's share of its place: equal."""
        crowds = self.archive.crowds
        return 1 / np.maximum(crowds.saves_at.view()[crowds.group_of.view()[rows]], 1)


def counts_at(counts, numbers):
    """What counts (a Column) holds at each of numbers, as floats: 1 where the number is -1 (not a record; no look)."""
    known = numbers >= 0
    found = np.ones(len(numbers))
    found[known] = counts.view()[numbers[known]]
    return found


def tries_penalty(tries, power=None):
    """What tries already made multiply a weight by: 1 at none."""
    return 1 / (1 + tries) ** (GAME.choice_power if power is None else power)


class Attention(Watcher):
    """The tries each save has had and what they found. A save that beats another holding the same takes over its tries,
    so the place's attention carries on as before; a save at a new place starts afresh."""

    def __init__(self):
        self.times_chosen, self.children = Column(), Column()  # children: saves its tries created
        self.found = Column()  # tries that found something (found_something)
        self.took_over = {}  # save -> the save that beat it and took over its tries (see heir)

    def kept(self, save):
        takes_over = save.inherits
        for counts in (self.times_chosen, self.found, self.children):
            counts.append(counts[save.replaces] if takes_over else 0)
        if takes_over:
            self.took_over[save.replaces] = save.index
        if save.parent >= 0:
            self.children[save.parent] += 1

    def chosen(self, i, times=1):
        self.times_chosen[i] += times

    def heir(self, i):
        """The save that now holds save i's tries: i, or the save that beat it and took them over (again and again).
        A try's find is credited there: a save beaten while a try from it ran had passed its tries on already."""
        while i in self.took_over:
            i = self.took_over[i]
        return i


def found_something(archive, finds, kept):
    """Whether a try found something (Josh, Dec 14: only tries that didn't should count against a save): finds, or
    one of the saves it kept (indices) holds more than the save it beat. A shorter path to the same holdings isn't."""
    return finds > 0 or any(archive.holds_more(i) for i in kept)


def supplies_carried(archive, new_places, kept):
    """How much more of the run's supplies a try brought to a known place (none of new_places, which count as finds
    already) than the save it beat there held, in full loads: for a save it kept (indices) against the save that one
    replaced before the try, each supply's rise over its scale (supplies.scale), at most 1 (a freak reading, a new
    most), summed over supplies. The largest over the places it raised: a try carries one body of supplies, and
    walking it through nine known places is not nine times the carrying.
    Supplies are the spendable entries the run has judged supplies so far (supplies.Verdicts): before any verdict
    nothing is carried, and item entries and bytes not judged supplies never are."""
    judged = archive.supply_verdicts.supplies
    supplies = [(k, entry) for k, entry in hoard.spendable_entries(archive.hoard_list) if hoard.byte(entry) in judged]
    mine, found = set(kept), set(new_places)

    def before_the_try(i):
        while archive.replaces[i] in mine:
            i = archive.replaces[i]
        return archive.replaces[i]
    return max((sum(min((new[k] - old[k]) / scale(archive.held[entry]), 1) for k, entry in supplies if new[k] > old[k])
                for i in kept if supplies and archive.places[i] not in found
                for before in [before_the_try(i)] if before >= 0
                for new, old in [(archive.holdings[i], archive.holdings[before])]), default=0)


def acquiring(archive, kept):
    """Those of the saves a try kept (indices) that were the run's first to hold what they do of an item entry of the
    hoard list in force: an item, or more of a counter (tanks, capacity)."""
    return [i for i in kept if archive.acquires[i]]


def new_rooms(archive, new_places, kept):
    """How many of the saves kept (indices) at new_places were the first to reach their room holding their item set."""
    fresh = set(new_places)
    first = archive.history.room_first
    # Distinct rooms: two saves kept at one new place (neither beating the other) are one new room (code review Dec 16).
    return len({key for i in kept if archive.places[i] in fresh and not is_record(archive.places[i])
                for key in [(room_of(archive.places[i]), hoard.items_held(archive.holdings[i], archive.hoard_list))]
                if first.get(key) == archive.places[i]})


def context(archive, rows):
    """What the archive knows of saves rows that their memory can't say (what the learned value reads besides memory): their choice group's
    tries, tries that found something, and live saves (Crowds); where they are (place_numbers); and their place's age,
    saves made since it was first found (in S2 the youngest tenth of places paid 10-100x the oldest in map finds); then under --debt-context their debt (Crowds.debt). Not a save's own tries: choice already weighs those, and
    as the value's top input they only rebuilt a worse try penalty (K1 dissection, Dec 15)."""
    crowds = archive.crowds
    rows = np.asarray(rows, np.int64)
    groups = crowds.group_of.view()[rows]
    age = len(archive.places) - crowds.first_at.view()[rows]
    debt = [crowds.debt(rows)] if archive.debt_context else []
    return np.column_stack([crowds.tried_at.view()[groups], crowds.found_at.view()[groups], crowds.saves_at.view()[groups],
                            place_numbers(archive, rows), age, *debt]).astype(np.float32)


def lasting_worth(archive, rows):
    """Two sort keys per save, compared in order: (1) how much it holds of the hoarded bytes that never fell in the
    run's tally of kept saves' changes (items, tanks, capacity: a player's lasting upgrades), (2) how much of the rest,
    each weighed by how long a gain of it lasts, (changes + 1) / (falls + 1) (a beam that swaps now and then outweighs
    energy spent all the time). An item bit counts 1 when held; a counter or supply its amount over its scale
    (supplies.scale), at most 1. (Josh, Dec 18: items first, then supplies; the longer an upgrade lasts, the more it is
    worth.) Before a tally every save ties."""
    tally = archive.tally
    entries = hoard.entries(archive.hoard_list)
    if tally is None or not entries:
        return np.zeros((2, len(rows)))
    falls = np.array([tally["down"][hoard.byte(e)] for e in entries], float)
    changes = np.array([tally["up"][hoard.byte(e)] + tally["down"][hoard.byte(e)] for e in entries], float)
    amounts = np.asarray([archive.holdings[i] for i in rows], float).reshape(len(rows), len(entries))
    bits = np.array(["&" in e and hoard.mask(e) != hoard.COUNTER for e in entries])
    # Supplies' scales come from what saves have held (archive.held, kept for spendables only); a counter's is the most
    # any of these saves holds.
    scales = np.array([1.0 if b else scale(archive.held[e]) if e in archive.held else max(amounts[:, k].max(initial=0), 1)
                       for k, (b, e) in enumerate(zip(bits, entries))])
    held = np.where(bits, amounts > 0, np.minimum(amounts / scales, 1.0))
    lasting = falls == 0
    judged = archive.supply_verdicts.supplies  # only the run's judged supplies count past the lasting tier
    held[:, [not lasting[k] and hoard.byte(e) not in judged for k, e in enumerate(entries)]] = 0
    return np.array([held[:, lasting].sum(axis=1), held[:, ~lasting] @ ((changes[~lasting] + 1) / (falls[~lasting] + 1))])


def block_of(place):
    """The block a place is in (Choice.block_weights): a scroll place's screen and 4 x 4 spot; a record place's room and
    measure; any other place alone."""
    if place[0] == "scroll":
        return ("scroll", place[1], place[2], place[3] // 4, place[4] // 4)
    if place[0] == "record":
        return ("record", place[1], place[2])
    return place


def place_numbers(archive, rows):
    """Each save's screen and spot in it (spot): its choice group's, as Crowds keeps it."""
    crowds = archive.crowds
    return crowds.spot_at.view().reshape(-1, 4)[crowds.group_of.view()[rows]]


def spot(place):
    """A place's screen and spot in it: a scroll place's four numbers; unknown (nan) for other places."""
    screen_x, screen_y, x, y = place[1:5] if place[0] == "scroll" else (np.nan,) * 4
    return screen_x, screen_y, x, y


# A save's tries before its own find rate says something about it, beyond luck.
WELL_TRIED = 20
PRIOR_LIMITS = (1.0, 1000.0)


def prior_tries(tried, found):
    """How many tries a prior guess of a save's chance is worth (Josh, Dec 15: measured, not a fixed 10): from saves tried
    WELL_TRIED times or more, how much their find rates differ beyond what luck alone spreads them by. Saves that
    really differ little make the prior strong (their own few tries say little); saves that differ a lot make it weak.
    The concentration of a beta distribution with that mean and spread (method of moments), within PRIOR_LIMITS."""
    tried, found = np.asarray(tried, float), np.asarray(found, float)
    well = tried >= WELL_TRIED
    if well.sum() < 2:
        return PRIOR_LIMITS[1] ** 0.5
    rates = found[well] / tried[well]
    mean = rates.mean()
    luck = np.mean(mean * (1 - mean) / tried[well])
    real = rates.var() - luck
    if real <= 0 or not 0 < mean < 1:
        return PRIOR_LIMITS[1]
    return float(np.clip(mean * (1 - mean) / real - 1, *PRIOR_LIMITS))


class FindRates:
    """How often tries have found each kind of thing (new spots, new rooms, moving records, under --stronger-finds
    more supplies carried to known places, and under --acquisition-finds acquisitions) in this run so far, and so
    what each is worth (--find-weights): its surprise, the log of tries per find of its kind. A kind that turns up
    everywhere (late in R4, records: ~1% of tries, mostly clocks) weighs little; a new room weighs most; and the weights
    follow the run as map novelty dries up (Josh, Dec 15: measured, not fixed ratios). A live statistic: a resume starts
    it afresh."""

    def __init__(self):
        self.tries = 0
        self.found = {"spot": 0, "room": 0, "record": 0, "stronger": 0, "acquisition": 0}

    def weighed(self, counts, steep=False):
        """counts ({kind: how many this try found}) weighed by surprise, then added to the rates. A count may be a
        fraction (supplies_carried): the rates count the tries that found any of a kind, so its surprise is that of
        finding any, times how much.
        steep (--steep-finds): a spot keeps its surprise, and every other kind is worth as many spots as spots are found
        per find of it: tries per find without the log, so an acquisition is worth thousands of spots, not 3 or 4."""
        per_find = {kind: (self.tries + 2) / (self.found[kind] + 1) for kind in counts}
        spot = (self.tries + 2) / (self.found["spot"] + 1)
        worth = sum(n * (np.log(spot) * per_find[kind] / spot if steep else np.log(per_find[kind])) for kind, n in counts.items())
        self.tries += 1
        for kind, n in counts.items():
            self.found[kind] += bool(n)
        return worth


# What an acquisition counts for without --find-weights, in new map spots: about its surprise beside a spot's at the
# rates of the Dec 17 runs (an acquisition per ~600K tries, a spot per 20-100).
ACQUISITION_FINDS = 4


def credited(archive, start, new_places, kept, *, weighted, record_budget=False, rarity=False, stronger=False, acquisitions=False, steep=False):
    """A try from save start ended, keeping saves kept (indices), new_places among their places: (the finds the learned
    value counts, whether it found something). Found something is credited to the save holding start's tries.
    weighted (--find-weights): finds are weighed by their kind's surprise (FindRates; steep: --steep-finds). Records with a worth of their own
    (rarity: --rarity-scorecard, else --record-budget) add it instead of counting as a kind.
    stronger (--stronger-finds): supplies_carried counts, a full load of one supply like a new map spot, or weighted,
    as a kind of its own: nothing else paid the value for carrying health forward (saves reached Kraid holding 27
    energy of ~300, Dec 17), and a flat 1 per place left holding more of anything swamped the scorecard (Dec 18).
    acquisitions (--acquisition-finds): each of the saves acquiring counts ACQUISITION_FINDS, or weighted, as a kind of
    its own, and its place as nothing else: an item only paid by making the map new again, so runs ground a boss with
    most items unexplored (Dec 17)."""
    first_holders = acquiring(archive, kept) if acquisitions else []
    acquired_at = {archive.places[i] for i in first_holders}
    elsewhere = [place for place in new_places if place not in acquired_at]
    everywhere = archive.records.counted(new_places)
    found = found_something(archive, sum(everywhere), kept)
    spots, records = archive.records.counted(elsewhere) if acquired_at else everywhere
    own_worth = archive.records.rarity(elsewhere) if rarity else archive.records.budget(elsewhere) if record_budget else None
    counted_records = records if own_worth is None else 0
    raised = {"stronger": supplies_carried(archive, new_places, kept)} if stronger else {}
    finds = (archive.find_rates.weighed({"spot": spots, "room": new_rooms(archive, elsewhere, kept), "record": counted_records}
                                        | raised | ({"acquisition": len(first_holders)} if acquisitions else {}), steep)
             if weighted else spots + counted_records + sum(raised.values()) + ACQUISITION_FINDS * len(first_holders)) + (own_worth or 0)
    credit(archive, start, found)
    return finds, found


def credit(archive, start, found):
    """A try from save start found something (or not): credited to the save holding start's tries. Live, after
    credited decides; in a replay, as the facts say it was decided."""
    heir = archive.attention.heir(start)
    archive.attention.found[heir] += found
    archive.crowds.found_at[archive.crowds.group_of[heir]] += found


def choice_group(place):
    """What choice splits weight over: a room's record places count as one place, so progress inside a fight is
    explored without crowding out the map."""
    return place[:2] if is_record(place) else place


NO_ITEM = None  # stands for an item entry in the pairs of saves holding none


class Crowds(Watcher):
    """Each choice group's live saves (they share its weight), and the tries started there and how many found something,
    counted once per try (context reads them). And each room group's dry streak: a room group is the saves in one room
    holding one item set, so a save that brings a new item set into a room starts a new group, not yet dry; only a try
    from the group finding a place new under every item set ends its streak; and its live saves. And each kit's live
    saves: a kit is an item set (hoard.items_held). Item sets are under the hoard list in force (holds).
    And kit debt: for each item entry, the rooms where a save holding it has been kept (stood), and which rooms are next
    to which (crossed), so a save can be told that its room is next to one no holder of something it holds has stood in
    (owed_in). The rooms known to the run are room_numbers. A save holding no item entry is of one pair too, its room's
    with NO_ITEM, so its room has tries to count (least_pair_tries); it holds no entry, so it is never in debt."""

    def __init__(self):
        self.group_numbers = {}  # place -> a small number
        self.group_of = Column()  # each save's group number
        self.first_of_place = {}  # place -> the first save there
        self.first_at = Column()  # each save's place's first save (context's place age)
        self.saves_at = Column()  # group number -> how many live saves it has
        self.live_at = {}  # group number -> its live saves (pick: scanning every save ever made for them took 4 ms a pick at 4M)
        self.tried_at = Column()  # group number -> tries started from its saves, ever
        self.found_at = Column()  # group number -> those that found something
        # group number -> its place's screen and spot, 4 numbers each (place_numbers; nan: not a scroll place). Kept: read
        # out of 250K live saves' places, they took 0.75 s of every recomputing of the weights.
        self.spot_at = Column(np.float32)
        self.room_group_numbers = {}  # (room, item set) -> a small number
        self.room_group_of = Column()  # each save's room group number
        self.room_numbers = {}  # room -> a small number
        self.room_of_group = Column()  # room group number -> its room's number
        self.kit_numbers = {}  # item set -> a small number
        self.kit_of = Column()  # each save's kit number
        self.kit_saves = Column()  # kit number -> its live saves
        self.held_by_group = []  # room group number -> the item entries its saves hold, sorted
        self.stood = {}  # item entry -> {number of a room where a save holding it has been kept: the pair's number}
        self.pair_tries = Column()  # pair number -> tries started from the pair's saves, ever
        self.pair_dry = Column()  # pair number -> tries started from the pair's saves since a holder last entered a new room from it, or its room got a new neighbour
        self.pairs_of = {}  # room group number -> the numbers of the pairs its saves are of, for groups that stood since the item entries last changed
        self.crossed = {}  # room number -> the rooms next to it: a try started in one has kept a save in the other

    def kept(self, save):
        number = self.group_numbers.setdefault(choice_group(save.place), len(self.group_numbers))
        self.group_of.append(number)
        self.first_at.append(self.first_of_place.setdefault(save.place, save.index))
        if number == len(self.saves_at):
            for counts in (self.saves_at, self.tried_at, self.found_at):
                counts.append(0)
            for coordinate in spot(save.place):
                self.spot_at.append(coordinate)
        self.saves_at[number] += 1
        self.live_at.setdefault(number, []).append(save.index)
        self.room_group_of.append(self.room_group(save.place, save.items))
        self.stands(self.room_group_of[save.index], save.parent)
        self.kit_of.append(self.kit(save.items))
        self.kit_saves[self.kit_of[save.index]] += 1

    def retired(self, i):
        self.saves_at[self.group_of[i]] -= 1
        self.live_at[self.group_of[i]].remove(i)
        if not self.live_at[self.group_of[i]]:
            del self.live_at[self.group_of[i]]
        self.kit_saves[self.kit_of[i]] -= 1

    def room_group(self, place, items):
        """The number of the room group of a save at place holding items."""
        room = self.room_numbers.setdefault(room_of(place), len(self.room_numbers))
        number = self.room_group_numbers.setdefault((room_of(place), items), len(self.room_group_numbers))
        if number == len(self.room_of_group):
            self.room_of_group.append(room)
            self.held_by_group.append(tuple(sorted(entry for entry, _ in items)))
        return number

    def stands(self, group, parent=-1):
        """A save of room group `group` stands in its room, kept by a try from save parent (-1: none, or a save relisted):
        holders of each item entry it holds have now stood there. A room new to holders of one ends the streak of that
        entry's pair at the room the try started in; a first crossing between two rooms makes them neighbours and ends
        every pair's streak at both, where there is somewhere new to go."""
        room = self.room_of_group[group]
        first = [entry for entry in self.pair_entries(group) if room not in self.stood.setdefault(entry, {})]
        for entry in first:
            self.stood[entry][room] = len(self.pair_dry)
            for counts in (self.pair_dry, self.pair_tries):
                counts.append(0)
        if group not in self.pairs_of:
            self.pairs_of[group] = tuple(self.stood[entry][room] for entry in self.pair_entries(group))
        if parent < 0:
            return
        start = self.room_of_group[self.room_group_of[parent]]
        news = [(entry, start) for entry in first]
        if start != room and room not in self.crossed.setdefault(start, set()):
            self.crossed[start].add(room)
            self.crossed.setdefault(room, set()).add(start)
            news = [(entry, end) for entry in self.stood for end in (start, room)]
        for entry, at in news:
            if at in self.stood[entry]:
                self.pair_dry[self.stood[entry][at]] = 0

    def tried(self, i, times):
        """times tries started from save i: every (item entry, room) pair it is of is that much more tried, and drier."""
        group = self.room_group_of[i]
        for entry in self.pair_entries(group):
            pair = self.stood.get(entry, {}).get(self.room_of_group[group])
            if pair is not None:
                for counts in (self.pair_dry, self.pair_tries):
                    counts[pair] += times

    def pair_entries(self, group):
        """The entries of the pairs room group `group`'s saves are of: the item entries they hold, or NO_ITEM."""
        return self.held_by_group[group] or (NO_ITEM,)

    def least_pair_tries(self, rows):
        """For each of live saves rows, the tries of the least tried (item entry, room) pair it is of. Per room group:
        a group's saves are of the same pairs (pairs_of), whose tries are read in one pass (group by group in Python
        it was most of each recomputing of the weights)."""
        of_rows = self.room_group_of.view()[np.asarray(rows, np.int64)]
        if not len(of_rows):
            return np.zeros(0, np.int64)
        present = np.zeros(len(self.room_of_group), bool)
        present[of_rows] = True
        groups = np.flatnonzero(present)
        pairs = [self.pairs_of[group] for group in groups.tolist()]
        first_of_group = np.cumsum([0] + [len(of_group) for of_group in pairs[:-1]])
        tries = self.pair_tries.view()[np.fromiter(itertools.chain.from_iterable(pairs), np.int64)]
        least = np.zeros(len(self.room_of_group), np.int64)
        least[groups] = np.minimum.reduceat(tries, first_of_group)
        return least[of_rows]

    def owed_in(self, room):
        """The item entries whose holders have stood in room (a number) and never in some room next to it."""
        near = self.crossed.get(room, frozenset())
        return {entry for entry, rooms in self.stood.items() if room in rooms and not near <= rooms.keys()}

    def owed(self, rows):
        """{room group: the item entries its saves hold that are owed a room (owed_in)}, for the room groups of saves rows
        that hold any. Per room first: few rooms owe anything, and a late archive has 10,000s of room groups."""
        present = np.zeros(len(self.room_of_group), bool)
        present[self.room_group_of.view()[np.asarray(rows, np.int64)]] = True
        groups = np.flatnonzero(present)
        rooms = self.room_of_group.view()[groups].tolist()
        owed_in = {room: self.owed_in(room) for room in set(rooms)}
        return {group: held for group, room in zip(groups.tolist(), rooms) if owed_in[room]
                for held in [[entry for entry in self.held_by_group[group] if entry in owed_in[room]]] if held}

    def pairs_owed(self, rows):
        """{(item entry, room number) in debt: the room groups of saves rows that are of it}."""
        pairs = {}
        for group, entries in self.owed(rows).items():
            for entry in entries:
                pairs.setdefault((entry, self.room_of_group[group]), []).append(group)
        return pairs

    def debt(self, rows):
        """Each of saves rows' debt: how many item entries it holds that are owed a room (owed)."""
        of_group = np.zeros(len(self.room_of_group), np.int64)
        for group, entries in self.owed(rows).items():
            of_group[group] = len(entries)
        return of_group[self.room_group_of.view()[np.asarray(rows, np.int64)]]

    def relisted(self, entries):
        """The hoard list's item entries changed to entries: only what live saves hold under them counts from here
        (holds), but where holders of an entry still listed have stood stays known."""
        self.stood = {entry: rooms for entry, rooms in self.stood.items() if entry in entries or entry is NO_ITEM}
        self.pairs_of = {}

    def kit(self, items):
        """The number of the kit items."""
        number = self.kit_numbers.setdefault(items, len(self.kit_numbers))
        if number == len(self.kit_saves):
            self.kit_saves.append(0)
        return number

    def holds(self, i, place, items):
        """Live save i, at place, holds items under a relearned hoard list: its kit and room group are those."""
        self.kit_saves[self.kit_of[i]] -= 1
        self.kit_of[i] = self.kit(items)
        self.kit_saves[self.kit_of[i]] += 1
        self.room_group_of[i] = self.room_group(place, items)
        self.stands(self.room_group_of[i])


class Looks(Watcher):
    """How many live saves show each look (nes.sprite_look): a rare look is worth trying (novelty)."""

    def __init__(self):
        self.look_of = Column()  # each save's look number; -1: none, or retired (a count can reach 0, and 0 ** -novelty is infinite)
        self.ids = {}  # look -> its number
        self.looks = []  # ids' keys by number: copying the dict per new look cost ~7 ms at 1M looks (code review, Dec 4 evening)
        self.counts = Column()  # look number -> live saves showing it

    def kept(self, save):
        if save.look is None:
            self.look_of.append(-1)
            return
        number = self.ids.setdefault(save.look, len(self.ids))
        if number == len(self.looks):
            self.looks.append(save.look)
            self.counts.append(0)
        self.counts[number] += 1
        self.look_of.append(number)

    def retired(self, i):
        if self.look_of[i] >= 0:
            self.counts[self.look_of[i]] -= 1
        self.look_of[i] = -1

    def of(self, i):
        """The look save i shows (None: none, or retired)."""
        return None if self.look_of[i] < 0 else self.looks[self.look_of[i]]


def cumulative_of(weights):
    """What rng.choice(len(weights), p=weights) draws from, kept: rebuilt for every draw it took ~5 ms at 1M saves, most of
    the main process's time while workers waited. searchsorted(rng.random(), side="right") on it gives the same draws."""
    cumulative = np.cumsum(weights / weights.sum())
    return cumulative / cumulative[-1]
