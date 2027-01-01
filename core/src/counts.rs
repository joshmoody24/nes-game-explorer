//! What saves hold: which bytes of memory are items and which supplies, learned from every try. From the kept saves alone it couldn't be: only who holds more of what is known already is kept.
#![forbid(unsafe_code)]
use std::collections::BTreeSet;

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::dreams::{is_luck, Pushed, Win, COIN};
use crate::packed::in_order;
use crate::place::Point;

// General shapes with rough cutoffs, the same for every game.
const RARE: f64 = 0.01; // an item changes on at most this share of the tries
const ONE_WAY: f64 = 0.9; // ... with at least this share of its changes the same way
const SPENT: u32 = 2; // a supply falls at least this many times as often as it rises
const SMALL: u8 = 16; // a change of at most this is a small step
const SMALL_SHARE: f64 = 0.99; // a supply's changes are nearly all small
const ROOMS: usize = 2; // rooms where tries end with the byte away from where it began: one room's object isn't a supply

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub enum Kind {
    /// Rose for good: picked up, a door opened, a monster killed, or junk
    Item,
    /// Spent and refilled, by ones, and trying it proved it a supply (supplies.rs)
    Proven,
    /// Worth moving on up or down in some room (dreams.rs): goals ask how far she is with it, and no save is kept for a
    /// number. What goes down is read from its other end, so that more is always further
    Up,
    Down,
    /// What this leaves, though it may go again
    Won,
}

/// What surely counts
pub const SURE: &[Kind] = &[Kind::Item, Kind::Proven, Kind::Won];

/// Bits of a byte of memory. An item byte is one whole number if it counts, else one entry a bit.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub struct Entry {
    pub byte: usize,
    pub mask: u8,
    pub kind: Kind,
}

impl Entry {
    pub fn read(&self, memory: &[u8]) -> u8 {
        let value = memory[self.byte];
        (if self.kind == Kind::Down { !value } else { value }) & self.mask
    }

    /// Whether it is worth moving on.
    pub fn is_number(&self) -> bool {
        matches!(self.kind, Kind::Up | Kind::Down) && self.mask == 255
    }

    /// Whether it is so much of a proven supply.
    pub fn is_amount(&self) -> bool {
        self.kind == Kind::Proven
    }

    /// Whether it holds a whole-byte numeric count: a proven supply or a counted item.
    pub fn is_counted(&self) -> bool {
        self.is_amount() || (self.kind == Kind::Item && self.mask == 255)
    }
}

/// What a save holds of each entry of the hoard.
pub type Held = Vec<u8>;

/// What is worth holding.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Hoard(pub Vec<Entry>);

/// An amount by doublings: 0, 1, 2-3, 4-7, on to 128-255, are 0 to 8.
pub fn level(amount: u8) -> u8 {
    (u8::BITS - amount.leading_zeros()) as u8
}

/// The least of that level
pub fn least(level: u8) -> u8 {
    level.checked_sub(1).map_or(0, |doublings| 1 << doublings)
}

/// The most of that level
pub fn most_of(level: u8) -> u8 {
    u8::MAX.checked_shr(u8::BITS - u32::from(level)).unwrap_or(0)
}

/// Of some supplies together: the sum of the parts that she holds of the most anybody does, each given as (hers, the most).
pub fn fullness(supplies: impl Iterator<Item = (u8, u8)>) -> u64 {
    supplies.map(|(hers, most)| (u64::from(hers) << 32) / u64::from(most.max(1))).sum()
}

/// How far hers falls short of wanted in powers of two: 0 if >= 7/8, 1 if >= 3/4, 2 if >= 1/2, else 2 + halvings below half.
/// Separates near-full loadouts (e.g. 600 vs 400 energy, 160 vs 128 missiles) without exploding into dozens of tiers.
pub fn shortfall(hers: u64, wanted: u64) -> u8 {
    if wanted == 0 || hers >= wanted {
        return 0;
    }
    let (missing, target) = (u128::from(wanted - hers), u128::from(wanted));
    if missing * 8 <= target {
        0
    } else if missing * 4 <= target {
        1
    } else if missing * 2 <= target {
        2
    } else {
        let gap = wanted.ilog2().saturating_sub(hers.max(1).ilog2()) as u8;
        2 + if hers == 0 { gap + 1 } else { gap.max(1) }
    }
}

impl Hoard {
    pub fn held(&self, memory: &[u8]) -> Held {
        self.0.iter().map(|entry| entry.read(memory)).collect()
    }

    /// The positions of a kind's entries.
    pub fn of(&self, kind: Kind) -> impl Iterator<Item = usize> + '_ {
        self.0.iter().enumerate().filter(move |(_, entry)| entry.kind == kind).map(|(k, _)| k)
    }

    /// Of the entry that is the same, whatever its place in the list: that changes with each list.
    pub fn much(&self, held: &[u8], entry: &Entry) -> u8 {
        self.0.iter().position(|its| its == entry).map_or(0, |k| held[k])
    }

    /// Of a byte, as far as its entries tell: those that read it from its other end tell only how far on a number is.
    pub fn of_byte(&self, held: &[u8], byte: usize) -> u8 {
        self.0.iter().zip(held).filter(|(entry, _)| entry.byte == byte && entry.kind != Kind::Down).fold(0, |value, (_, held)| value | held)
    }

    pub fn items(&self) -> impl Iterator<Item = Entry> + '_ {
        self.of(Kind::Item).map(|k| self.0[k])
    }

    /// Their bytes
    pub fn supplies(&self) -> impl Iterator<Item = usize> + '_ {
        self.of(Kind::Proven).map(|k| self.0[k].byte)
    }

    /// At least as much of all that is of these kinds.
    pub fn covers(&self, mine: &[u8], its: &[u8], kinds: &[Kind]) -> bool {
        self.0.iter().zip(mine.iter().zip(its)).all(|(entry, (mine, its))| mine >= its || !kinds.contains(&entry.kind))
    }

    /// The bits that went as something else came that is to stay: what only went is lost.
    pub fn given(&self, was: &[u8], is: &[u8]) -> BTreeSet<Win> {
        let items = || self.0.iter().zip(was.iter().zip(is)).filter(|(entry, _)| matches!(entry.kind, Kind::Item | Kind::Won));
        let gone = items().filter(|(entry, (was, is))| entry.mask != 255 && was > is).map(|(entry, _)| (entry.byte, entry.mask));
        if items().any(|(_, (was, is))| is > was) { gone.collect() } else { BTreeSet::new() }
    }

    /// The entry that tells how much every save holds of another list's entry, though its kind may have changed. A number has a line of its own beside a supply's.
    pub fn told_by(&self, entry: &Entry) -> Option<usize> {
        let first = |is_it: fn(Kind, Kind) -> bool| self.0.iter().position(|own| (own.byte, own.mask) == (entry.byte, entry.mask) && is_it(own.kind, entry.kind));
        first(|own, its| own == its).or_else(|| first(|own, its| !matches!(its, Kind::Proven | Kind::Down) && own != Kind::Down))
    }
}

/// Of a try, whether or not a save of it is kept: who won something nobody knows to count yet may have spent what counts.
#[derive(Clone, Debug, Default)]
pub struct Memories {
    pub before: Vec<u8>,
    pub after: Vec<u8>,
    /// Where it ended; None: nobody can say
    pub room: Option<Point>,
    /// How many screens on its picture went, rounded, across and down; none if nobody can say
    pub screens: Point,
}

/// How often each byte changed from the start of a try to its end, and how.
#[derive(Clone, Copy, Debug, Default, PartialEq, Serialize, Deserialize)]
struct Changes {
    up: u32,
    down: u32,
    small: u32,
    /// Rose a little while losing a bit: it counts, it is no set of bits. A flag that gives way to a higher one (Kraid's kill, 1, to his raised statue, 130) leaps
    cleared: u32,
    /// Of up and of down: won bits and lost others by a leap, as who takes the wave beam, 64, gives the ice beam, 128, for it
    exchanged_up: u32,
    exchanged_down: u32,
    /// Lost some bits, kept others and won none, and isn't as when the game began: Kraid's raised statue, 130, can become 128
    gave_way: u32,
    /// By as many as the picture came screens on, across and down
    #[serde(default)]
    went_along: [u32; 2],
    /// Not at all when the picture came on, or the other way
    #[serde(default)]
    stayed_behind: [u32; 2],
}

impl Changes {
    fn all(&self) -> f64 {
        f64::from(self.up + self.down)
    }

    /// It went from one number to the next, not from flag to flag.
    fn counts(&self) -> bool {
        self.cleared > 0
    }

    fn rises_and_falls(&self) -> (u32, u32) {
        (self.up, self.down)
    }

    /// In a set of bits an exchange is neither.
    fn gains_and_losses(&self) -> (u32, u32) {
        if self.counts() { self.rises_and_falls() } else { (self.up - self.exchanged_up, self.down - self.exchanged_down) }
    }

    fn mostly_small(&self) -> bool {
        f64::from(self.small) >= SMALL_SHARE * self.all().max(1.0)
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Tally {
    origin: Vec<u8>,
    /// Bytes that change while nobody plays
    clocks: BTreeSet<usize>,
    changes: Vec<Changes>,
    steps: u32,
    /// Bits that some save the run kept had otherwise than the origin: one byte can hold several wins, and must go on counting after the first
    differed: Vec<u8>,
    /// For each room, the bytes that some try ended there with away from the origin's value
    #[serde(serialize_with = "in_order")]
    away: FxHashMap<Point, Vec<bool>>,
}

impl Tally {
    pub fn new(origin: Vec<u8>, clocks: &[usize]) -> Self {
        Tally { clocks: clocks.iter().copied().collect(), changes: vec![Changes::default(); origin.len()], differed: vec![0; origin.len()], origin, steps: 0, away: FxHashMap::default() }
    }

    pub fn count(&mut self, before: &[u8], now: &[u8], room: Option<Point>) {
        self.steps += 1;
        for (byte, (changes, (&was, &is))) in self.changes.iter_mut().zip(before.iter().zip(now)).enumerate().filter(|(_, (_, (was, is)))| was != is) {
            let (is_small, swaps_bits) = (is.abs_diff(was) <= SMALL, is & !was != 0 && was & !is != 0);
            changes.up += u32::from(is > was);
            changes.down += u32::from(is < was);
            changes.small += u32::from(is_small);
            changes.gave_way += u32::from(is < was && is & !was == 0 && is != 0 && is != self.origin[byte]);
            changes.cleared += u32::from(swaps_bits && is_small && is > was);
            changes.exchanged_up += u32::from(swaps_bits && !is_small && is > was);
            changes.exchanged_down += u32::from(swaps_bits && !is_small && is < was);
        }
        let Some(room) = room else { return };
        let away = self.away.entry(room).or_insert_with(|| vec![false; now.len()]);
        away.iter_mut().zip(now.iter().zip(&self.origin)).for_each(|(away, (now, origin))| *away |= now != origin);
    }

    /// A try whose picture went so many screens on, across and down.
    pub fn came_on(&mut self, before: &[u8], now: &[u8], screens: Point) {
        for (changes, (&was, &is)) in self.changes.iter_mut().zip(before.iter().zip(now)) {
            let went = i64::from(is.wrapping_sub(was) as i8);
            for k in (0..2).filter(|&k| screens[k] != 0) {
                changes.went_along[k] += u32::from(went == screens[k]);
                changes.stayed_behind[k] += u32::from(went * screens[k] <= 0);
            }
        }
    }

    /// Whether it tells the row or the column of the picture, as a map does: when that came so many screens on, it came as many on oftener than it stayed behind.
    pub fn goes_with_picture(&self, byte: usize) -> bool {
        let Changes { went_along, stayed_behind, .. } = self.changes[byte];
        (0..2).any(|k| !is_luck(went_along[k], stayed_behind[k], COIN))
    }

    /// The memory of a save that is kept
    pub fn see(&mut self, memory: &[u8]) {
        self.differed.iter_mut().zip(self.origin.iter().zip(memory)).for_each(|(differed, (origin, now))| *differed |= origin ^ now);
    }

    /// Its bits
    pub fn never_changed(&self) -> Vec<u8> {
        self.differed.iter().map(|differed| !differed).collect()
    }

    /// Whether some save that the run kept had any of it, or she began with it
    pub fn was_held(&self, (byte, bits): Win) -> bool {
        (self.origin[byte] | self.differed[byte]) & bits != 0
    }

    fn is_in(&self, rooms: usize, byte: usize) -> bool {
        self.away.values().filter(|away| away[byte]).take(rooms).count() == rooms
    }

    /// Goes up rarely and stays.
    fn gained(&self, byte: usize) -> bool {
        self.stays(byte, self.changes[byte].rises_and_falls())
    }

    /// Whether one of its two readings will do: a number that climbs by leaps looks like a set of bits.
    fn reads(&self, byte: usize, will_do: impl Fn((u32, u32)) -> bool) -> bool {
        let changes = self.changes[byte];
        [changes.rises_and_falls(), changes.gains_and_losses()].into_iter().any(will_do)
    }

    fn stays(&self, byte: usize, (gained, lost): (u32, u32)) -> bool {
        gained > lost
            && self.changes[byte].all() <= RARE * f64::from(self.steps)
            && f64::from(gained) >= ONE_WAY * f64::from(gained + lost)
            && self.is_in(ROOMS, byte)
    }

    /// Such a mark isn't lost where it only gives way to another.
    fn is_left_for_good(&self, byte: usize) -> bool {
        self.reads(byte, |(gained, lost)| self.stays(byte, (gained, lost - self.changes[byte].gave_way)))
    }

    fn spent(&self, byte: usize) -> bool {
        let changes = self.changes[byte];
        self.falls_oftener(byte) && changes.mostly_small()
    }

    fn falls_oftener(&self, byte: usize) -> bool {
        let changes = self.changes[byte];
        changes.up >= 1 && changes.down >= SPENT * changes.up && self.is_in(ROOMS, byte)
    }

    pub fn counts(&self, byte: usize) -> bool {
        self.changes[byte].counts()
    }

    pub fn is_clock(&self, byte: usize) -> bool {
        self.clocks.contains(&byte)
    }

    /// Seen rising, never falling, and only while somebody plays.
    pub fn lasting(&self) -> Vec<usize> {
        let lasts = |byte: usize| self.changes[byte].all() <= RARE * f64::from(self.steps) && self.reads(byte, |(gained, lost)| gained > 0 && lost == 0);
        (0..self.changes.len()).filter(|&byte| lasts(byte) && !self.is_clock(byte)).collect()
    }

    /// Who holds much may lose much in one try: a proven supply's falls needn't be small.
    fn still_spent(&self, proven: &BTreeSet<usize>) -> BTreeSet<usize> {
        proven.iter().copied().filter(|&byte| self.falls_oftener(byte)).collect()
    }

    /// The bytes that are gained or spent, one for all that moved as one: which of them stands for the rest is as good as the next.
    fn movers(&self) -> BTreeSet<usize> {
        let mut together: FxHashMap<(u32, u32, Vec<bool>), Vec<usize>> = FxHashMap::default();
        for byte in (0..self.changes.len()).filter(|&byte| self.gained(byte) || self.spent(byte)) {
            let rooms = self.away.values().map(|away| away[byte]).collect();
            together.entry((self.changes[byte].up, self.changes[byte].down, rooms)).or_default().push(byte);
        }
        together.values().map(|bytes| bytes[0]).collect()
    }
}

/// The bytes that are items: that rose for good, or are left when a number is moved on to its end.
fn items(tally: &Tally, pushed: &[Pushed], proven: &BTreeSet<usize>) -> BTreeSet<usize> {
    let left_by_pushes = pushed.iter().flat_map(|one| &one.leaves).filter(|(.., now)| *now != 0).map(|&(byte, ..)| byte);
    let by_pushes = left_by_pushes.filter(|&byte| tally.is_left_for_good(byte) && !tally.is_clock(byte) && !proven.contains(&byte));
    tally.lasting().into_iter().chain(by_pushes).collect()
}

/// The bytes that may be supplies: what the judge (supplies.rs) is asked about.
pub fn candidates(tally: &Tally, pushed: &[Pushed], proven: &BTreeSet<usize>) -> BTreeSet<usize> {
    &(&tally.movers() | &tally.still_spent(proven)) - &items(tally, pushed, proven)
}

pub fn learned(tally: &Tally, pushed: &[Pushed], proven: &BTreeSet<usize>) -> Hoard {
    let items = items(tally, pushed, proven);
    let supplies = &candidates(tally, pushed, proven) & proven;
    let masks = |byte: usize| if tally.counts(byte) { vec![255] } else { (0..8).map(|bit| 1 << bit).collect() };
    let item = |&byte: &usize| masks(byte).into_iter().map(move |mask| Entry { byte, mask, kind: Kind::Item });
    let supply = |&byte: &usize| Entry { byte, mask: 255, kind: Kind::Proven };
    let mut entries: Vec<Entry> = items.iter().flat_map(item).chain(supplies.iter().map(supply)).collect();
    entries.sort_by_key(|entry| (entry.byte, entry.mask));
    Hoard(entries)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::dreams::Mark;

    #[test]
    fn a_file_has_the_rooms_in_order_whichever_came_first() {
        let written = |rooms: &mut dyn Iterator<Item = i64>| {
            let mut tally = Tally::new(vec![0], &[]);
            rooms.for_each(|room| tally.count(&[0], &[1], Some([room, 0])));
            rmp_serde::to_vec_named(&tally).unwrap()
        };
        assert_eq!(written(&mut (0..99)), written(&mut (0..99).rev()));
    }

    #[test]
    fn a_number_and_a_supply_of_the_same_byte_are_each_told_by_their_own_line() {
        let entry = |kind| Entry { byte: 7, mask: 255, kind };
        let told = |old: &[Kind], new| Hoard(old.iter().map(|&kind| entry(kind)).collect()).told_by(&entry(new));
        for number in [Kind::Up, Kind::Down] {
            assert_eq!([Kind::Proven, number].map(|kind| told(&[Kind::Proven, number], kind)), [Some(0), Some(1)]);
        }
        assert_eq!(told(&[Kind::Proven], Kind::Up), Some(0), "both read the byte as it is");
        assert_eq!([(&[Kind::Proven], Kind::Down), (&[Kind::Down], Kind::Proven), (&[Kind::Up], Kind::Proven)].map(|(old, new)| told(old, new)), [None; 3]);
    }

    #[test]
    fn a_flag_that_gives_way_to_a_higher_one_makes_no_counter() {
        let cleared = |was, is| { let mut tally = Tally::new(vec![0], &[]); tally.count(&[was], &[is], Some([0, 0])); tally.changes[0].cleared > 0 };
        assert!(cleared(1, 2) && cleared(5, 10) && !cleared(1, 130) && !cleared(1, 3));
    }

    fn tally_of(changes: &[(u32, u8, u8)]) -> Tally {
        let mut tally = Tally::new(vec![0], &[]);
        tally.steps = 1_000_000;
        changes.iter().for_each(|&(times, was, is)| (0..times).for_each(|step| tally.count(&[was], &[is], Some([i64::from(step % 2), 0]))));
        tally
    }

    fn lasts(changes: &[(u32, u8, u8)]) -> bool {
        tally_of(changes).lasting() == [0]
    }

    #[test]
    fn an_exchange_of_bits_is_neither_a_gain_nor_a_loss_unless_the_byte_counts() {
        let (taken, ice_for_wave, wave_for_ice) = ((90, 19, 147), (300, 147, 83), (300, 83, 147));
        assert!(lasts(&[taken]) && lasts(&[taken, ice_for_wave]) && lasts(&[taken, ice_for_wave, wave_for_ice]));
        assert!(!lasts(&[(50, 147, 83), wave_for_ice]), "nobody gained anything");
        assert!(!lasts(&[taken, (1, 147, 19)]) && !lasts(&[taken, ice_for_wave, wave_for_ice, (1, 147, 19)]), "exchanges don't make up for losses");
        assert!(!lasts(&[taken, (1, 4, 3)]), "a small step down is a loss, whatever its bits");
        assert!(!lasts(&[taken, ice_for_wave, (1, 3, 4)]), "it counts: a leap down is a loss");
        assert!(lasts(&[(9_000, 0, 1)]) && !lasts(&[(9_000, 0, 1), (2_000, 64, 128)]), "what changes at every turn doesn't last, and an exchange is a change");
    }

    #[test]
    fn what_climbs_by_leaps_and_never_falls_lasts() {
        let climbs = [(50, 0, 30), (50, 30, 60), (50, 60, 90)];
        assert!(lasts(&climbs) && !tally_of(&climbs).counts(0));
        assert!(lasts(&climbs[1..]), "each of these wins some bits and loses others");
        assert!(!lasts(&[climbs[1], climbs[2], (1, 90, 60)]));
    }

    #[test]
    fn what_nobody_took_out_of_its_room_yet_lasts() {
        let mut tally = Tally::new(vec![0], &[]);
        (0..10_000).for_each(|_| tally.count(&[0], &[0], Some([0, 0])));
        tally.count(&[0], &[1], Some([0, 0]));
        assert_eq!(tally.lasting(), [0], "else its holders have nothing over the others there, and none gets out");
    }

    #[test]
    fn what_rises_and_falls_by_exchanges_is_no_supply() {
        let mut tally = tally_of(&[(180, 0, 1), (100, 1, 64), (170, 64, 1)]);
        let candidates = |tally: &Tally| candidates(tally, &[], &BTreeSet::new());
        assert!(candidates(&tally).is_empty(), "only an item's exchanges are left out");
        tally.changes[0] = Changes { up: 280, down: 20, ..Changes::default() };
        assert_eq!(candidates(&tally), BTreeSet::from([0]));
    }

    fn kinds(tally: &Tally, leaves: Vec<Mark>, proven: &[usize]) -> BTreeSet<Kind> {
        let hoard = learned(tally, &[Pushed { room: [0, 0], number: crate::dreams::Move::down(9), leaves, signs: Vec::new(), at: None, from: None }], &proven.iter().copied().collect());
        hoard.0.iter().map(|entry| entry.kind).collect()
    }

    const BY_KRAID: Mark = (0, 1, 1);

    #[test]
    fn a_byte_of_flags_is_an_item_a_bit() {
        let tally = tally_of(&[(90, 0, 1), (90, 1, 131)]);
        let hoard = learned(&tally, &[], &BTreeSet::new());
        assert_eq!(hoard.items().map(|entry| entry.mask).collect::<Vec<_>>(), (0..8).map(|bit| 1 << bit).collect::<Vec<u8>>());
    }

    #[test]
    fn what_a_push_leaves_stays_an_item_though_it_becomes_another_mark() {
        let mut tally = Tally::new(vec![0], &[]);
        let mut count = |times: u32, was, is| { (0..times).for_each(|step| tally.count(&[was], &[is], Some([i64::from(step % 2), 0]))); tally.clone() };
        count(100_000, 0, 0);
        let killed = count(100, 0, 1);
        assert_eq!((kinds(&killed, vec![BY_KRAID], &[]), kinds(&killed, Vec::new(), &[])), (BTreeSet::from([Kind::Item]), BTreeSet::from([Kind::Item])));
        count(130, 1, 130);
        let fell = count(300, 130, 128);
        assert_eq!((kinds(&fell, vec![BY_KRAID], &[]), kinds(&fell, Vec::new(), &[])), (BTreeSet::from([Kind::Item]), BTreeSet::new()));
        assert!(kinds(&fell, vec![(0, 1, 0)], &[]).is_empty(), "one that clears a bit leaves nothing to hold");
        assert!(kinds(&count(100, 1, 0), vec![BY_KRAID], &[]).is_empty(), "what goes back to how the game began isn't kept");
    }

    #[test]
    fn what_rises_though_nobody_plays_tells_of_nothing_that_happened() {
        let lasting = |clocks: &[usize]| {
            let mut tally = Tally::new(vec![0, 0], clocks);
            (0..100_000).for_each(|_| tally.count(&[0, 0], &[0, 0], Some([0, 0])));
            (0..100).for_each(|step| tally.count(&[0, 0], &[1, 1], Some([step % 2, 0])));
            tally.lasting()
        };
        assert_eq!((lasting(&[]), lasting(&[0])), (vec![0, 1], vec![1]));
    }

    #[test]
    fn a_proven_supply_stays_though_it_comes_and_goes_in_heaps() {
        let mut tally = Tally::new(vec![0], &[]);
        (0..300).for_each(|step| tally.count(&[75 - (step % 75) as u8], &[74 - (step % 75) as u8], Some([step % 2, 0])));
        (0..30).for_each(|step| tally.count(&[0], &[75], Some([step % 2, 0])));
        assert!(kinds(&tally, Vec::new(), &[]).is_empty(), "one that nobody proved isn't worth holding");
        assert_eq!(kinds(&tally, Vec::new(), &[0]), BTreeSet::from([Kind::Proven]));
        (0..60).for_each(|step| tally.count(&[75], &[0], Some([step % 2, 0])));
        assert_eq!(kinds(&tally, Vec::new(), &[0]), BTreeSet::from([Kind::Proven]), "who holds much may lose much in one try");
        assert_eq!(candidates(&tally, &[], &BTreeSet::from([0])), BTreeSet::from([0]), "it goes on being asked, and may lose its place by the answers");
        (0..200).for_each(|step| tally.count(&[0], &[1], Some([step % 2, 0])));
        assert!(kinds(&tally, Vec::new(), &[0]).is_empty(), "what doesn't fall oftener than it rises isn't spent");
    }

    #[test]
    fn a_supply_falls_oftener_than_it_rises_and_not_in_one_room_alone() {
        let asked = |rises: i64, falls: i64, rooms: i64| {
            let mut tally = Tally::new(vec![0], &[]);
            [(rises, 11), (falls, 9)].iter().for_each(|&(times, now)| (0..times).for_each(|step| tally.count(&[10], &[now], Some([step % rooms, 0]))));
            !candidates(&tally, &[], &BTreeSet::new()).is_empty()
        };
        assert!(asked(100, 300, 2));
        assert!(!asked(100, 300, 1), "one room's object");
        assert!(!asked(200, 300, 2), "it rises nearly as often");
        assert!(!asked(0, 300, 2), "nobody was ever given any");
    }

    #[test]
    fn a_supply_is_worth_holding_only_once_it_is_proven_though_dreams_moved_it_on() {
        let mut tally = Tally::new(vec![0], &[]);
        [(100, 11), (300, 9)].iter().for_each(|&(times, now)| (0..times).for_each(|step| tally.count(&[10], &[now], Some([step % 2, 0]))));
        let moved_on = |byte| [Pushed { room: [0, 0], number: crate::dreams::Move { byte, rises: true }, leaves: Vec::new(), signs: Vec::new(), at: Some(8), from: None }];
        let told = |byte, proven: &[usize]| learned(&tally, &moved_on(byte), &proven.iter().copied().collect()).0.iter().map(|entry| entry.kind).collect::<Vec<_>>();
        assert_eq!([told(1, &[]), told(0, &[]), told(0, &[0])], [vec![], vec![], vec![Kind::Proven]]);
        [&[][..], &[0]].iter().for_each(|proven| assert_eq!(candidates(&tally, &moved_on(0), &proven.iter().copied().collect()), BTreeSet::from([0]), "it goes on being asked"));
    }

    #[test]
    fn what_a_push_leaves_stands_for_all_that_moves_with_it() {
        let told = |large: u8, leaves: Vec<Mark>| {
            let mut tally = Tally::new(vec![0; 2], &[]);
            (0..100_000).for_each(|_| tally.count(&[0; 2], &[0; 2], None));
            [(100, 0, large), (5, large, 0)].iter().for_each(|&(times, was, is)| (0..times).for_each(|step| tally.count(&[was; 2], &[is; 2], Some([step % 2, 0]))));
            let pushed = [Pushed { room: [0, 0], number: crate::dreams::Move::down(9), leaves, signs: Vec::new(), at: None, from: None }];
            let held: BTreeSet<_> = learned(&tally, &pushed, &BTreeSet::new()).0.iter().map(|entry| (entry.byte, entry.kind)).collect();
            (held, candidates(&tally, &pushed, &BTreeSet::new()))
        };
        assert_eq!(told(100, Vec::new()), (BTreeSet::new(), BTreeSet::from([0])), "the first is asked, if no push left either");
        assert_eq!(told(1, vec![(1, 1, 1)]).0, BTreeSet::from([(1, Kind::Item)]));
    }

    #[test]
    fn a_push_makes_no_item_of_what_is_spent() {
        let mut tally = Tally::new(vec![0], &[]);
        let mut count = |was, is| (0..300).for_each(|step| tally.count(&[was], &[is], Some([step % 2, 0])));
        (0..300).for_each(|_| count(0, 0));
        count(25, 30);
        (26..=30).for_each(|left| count(left, left - 1));
        assert!(!kinds(&tally, vec![(0, 1, 1)], &[]).contains(&Kind::Item));
    }

    #[test]
    fn a_push_makes_no_item_of_a_proven_supply() {
        let mut tally = Tally::new(vec![0], &[]);
        (0..100_000u32).for_each(|step| tally.count(&[9], &[match step % 2000 { 0 => 8, k if k % 200 == 1 => 12, _ => 9 }], Some([i64::from(step % 2), 0])));
        assert_eq!(kinds(&tally, vec![(0, 128, 128)], &[]), BTreeSet::from([Kind::Item]));
        assert_eq!(kinds(&tally, vec![(0, 128, 128)], &[0]), BTreeSet::from([Kind::Proven]));
    }

    #[test]
    fn what_she_began_with_was_held_as_what_a_save_had() {
        let mut tally = Tally::new(vec![1, 0, 1], &[]);
        tally.see(&[0, 4, 1]);
        assert_eq!([(0, 1), (0, 2), (1, 4), (1, 1), (2, 1)].map(|win| tally.was_held(win)), [true, false, true, false, true]);
    }

    #[test]
    fn a_bit_that_differed_once_never_counts_again() {
        let mut tally = Tally::new(vec![5, 1], &[]);
        [[5, 1], [5, 2], [5, 1]].iter().for_each(|memory| tally.see(memory));
        assert_eq!(tally.never_changed(), [255, !3]);
    }

    #[test]
    fn shortfall_is_monotonic_and_separates_near_full_supplies() {
        for wanted in [1u64, 5, 6, 10, 165, 255] {
            let tiers: Vec<u8> = (0..=wanted).map(|hers| shortfall(hers, wanted)).collect();
            assert!(tiers.windows(2).all(|pair| pair[0] >= pair[1]), "wanted={wanted}: {tiers:?}");
            assert_eq!(shortfall(wanted, wanted), 0);
        }
        assert!(shortfall(6, 6) < shortfall(5, 6) && shortfall(5, 6) < shortfall(4, 6));
        assert!(shortfall(165, 165) < shortfall(128, 165) && shortfall(128, 165) < shortfall(85, 165));
    }
}
