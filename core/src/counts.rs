//! What saves hold: which bytes of memory are items and which supplies, learned from every try. From the kept saves alone it couldn't be: only who holds more of what is known already is kept.
#![forbid(unsafe_code)]
use std::collections::BTreeSet;

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::dreams::Pushed;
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
    /// Spent and refilled
    Supply,
    /// A supply that trying it proved to be one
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

    /// Whether it is spent and refilled, by ones.
    pub fn is_amount(&self) -> bool {
        matches!(self.kind, Kind::Supply | Kind::Proven)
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

    pub fn items(&self) -> impl Iterator<Item = Entry> + '_ {
        self.of(Kind::Item).map(|k| self.0[k])
    }

    /// At least as much of all that is of these kinds.
    pub fn covers(&self, mine: &[u8], its: &[u8], kinds: &[Kind]) -> bool {
        self.0.iter().zip(mine.iter().zip(its)).all(|(entry, (mine, its))| mine >= its || !kinds.contains(&entry.kind))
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
    #[serde(with = "pairs")]
    away: FxHashMap<Point, Vec<bool>>,
}

/// A map as a list of its pairs: JSON takes only text for keys.
mod pairs {
    use super::{FxHashMap, Point};
    use serde::{Deserialize, Deserializer, Serializer};

    pub fn serialize<S: Serializer>(map: &FxHashMap<Point, Vec<bool>>, to: S) -> Result<S::Ok, S::Error> {
        to.collect_seq(map)
    }

    pub fn deserialize<'de, D: Deserializer<'de>>(from: D) -> Result<FxHashMap<Point, Vec<bool>>, D::Error> {
        Ok(Vec::deserialize(from)?.into_iter().collect())
    }
}

impl Tally {
    /// Whether it is of a memory of so many bytes.
    pub fn is_of(&self, bytes: usize) -> bool {
        self.origin.len() == bytes && self.changes.len() == bytes && self.differed.len() == bytes && self.away.values().all(|away| away.len() == bytes)
    }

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

    /// The memory of a save that is kept
    pub fn see(&mut self, memory: &[u8]) {
        self.differed.iter_mut().zip(self.origin.iter().zip(memory)).for_each(|(differed, (origin, now))| *differed |= origin ^ now);
    }

    /// Its bits
    pub fn never_changed(&self) -> Vec<u8> {
        self.differed.iter().map(|differed| !differed).collect()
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

    /// The bytes that are gained or spent, one for all that moved as one: which of them stands for the rest is as good as the next, but a preferred one goes first.
    fn movers(&self, preferred: &BTreeSet<usize>, junk: &BTreeSet<usize>) -> BTreeSet<usize> {
        let mut together: FxHashMap<(u32, u32, Vec<bool>), Vec<usize>> = FxHashMap::default();
        for byte in (0..self.changes.len()).filter(|&byte| self.gained(byte) || self.spent(byte)) {
            let rooms = self.away.values().map(|away| away[byte]).collect();
            together.entry((self.changes[byte].up, self.changes[byte].down, rooms)).or_default().push(byte);
        }
        together.values().filter(|bytes| !bytes.iter().any(|byte| junk.contains(byte)))
            .map(|bytes| *bytes.iter().find(|byte| preferred.contains(byte)).unwrap_or(&bytes[0])).collect()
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
    let none = BTreeSet::new();
    &(&tally.movers(&none, &none) | &tally.still_spent(proven)) - &items(tally, pushed, proven)
}

pub fn learned(tally: &Tally, pushed: &[Pushed], proven: &BTreeSet<usize>, junk: &BTreeSet<usize>) -> Hoard {
    let items = items(tally, pushed, proven);
    // As the hits on a barrier that heals: they rise and fall like one.
    let moved_on: BTreeSet<usize> = pushed.iter().map(|one| one.number.byte).collect();
    let supplies = &(&(&(&tally.movers(&items, junk) - &moved_on) | &tally.still_spent(proven)) - junk) - &items;
    let masks = |byte: usize| if tally.counts(byte) { vec![255] } else { (0..8).map(|bit| 1 << bit).collect() };
    let item = |&byte: &usize| masks(byte).into_iter().map(move |mask| Entry { byte, mask, kind: Kind::Item });
    let supply = |&byte: &usize| Entry { byte, mask: 255, kind: if proven.contains(&byte) { Kind::Proven } else { Kind::Supply } };
    let mut entries: Vec<Entry> = items.iter().flat_map(item).chain(supplies.iter().map(supply)).collect();
    entries.sort_by_key(|entry| (entry.byte, entry.mask));
    Hoard(entries)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::dreams::Mark;

    #[test]
    fn a_number_and_a_supply_of_the_same_byte_are_each_told_by_their_own_line() {
        let entry = |kind| Entry { byte: 7, mask: 255, kind };
        let told = |old: &[Kind], new| Hoard(old.iter().map(|&kind| entry(kind)).collect()).told_by(&entry(new));
        for number in [Kind::Up, Kind::Down] {
            assert_eq!([Kind::Proven, number].map(|kind| told(&[Kind::Proven, number], kind)), [Some(0), Some(1)]);
        }
        assert_eq!([told(&[Kind::Supply], Kind::Up), told(&[Kind::Up], Kind::Supply)], [Some(0); 2], "both read the byte as it is");
        assert_eq!([told(&[Kind::Supply], Kind::Down), told(&[Kind::Down], Kind::Supply), told(&[Kind::Supply], Kind::Proven)], [None; 3]);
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
        let hoard = learned(tally, &[Pushed { room: [0, 0], number: crate::dreams::Move::down(9), leaves, signs: Vec::new(), at: None }], &proven.iter().copied().collect(), &BTreeSet::new());
        hoard.0.iter().map(|entry| entry.kind).collect()
    }

    const BY_KRAID: Mark = (0, 1, 1);

    #[test]
    fn a_byte_of_flags_is_an_item_a_bit() {
        let tally = tally_of(&[(90, 0, 1), (90, 1, 131)]);
        let hoard = learned(&tally, &[], &BTreeSet::new(), &BTreeSet::new());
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
        assert!(!kinds(&tally, Vec::new(), &[]).contains(&Kind::Supply), "one that nobody proved goes");
        assert_eq!(kinds(&tally, Vec::new(), &[0]), BTreeSet::from([Kind::Proven]));
        (0..60).for_each(|step| tally.count(&[75], &[0], Some([step % 2, 0])));
        assert_eq!(kinds(&tally, Vec::new(), &[0]), BTreeSet::from([Kind::Proven]), "who holds much may lose much in one try");
        assert_eq!(candidates(&tally, &[], &BTreeSet::from([0])), BTreeSet::from([0]), "it goes on being asked, and may lose its place by the answers");
        (0..200).for_each(|step| tally.count(&[0], &[1], Some([step % 2, 0])));
        assert!(kinds(&tally, Vec::new(), &[0]).is_empty(), "what doesn't fall oftener than it rises isn't spent");
    }

    #[test]
    fn a_supply_falls_oftener_than_it_rises_and_not_in_one_room_alone() {
        let judged = |rises: i64, falls: i64, rooms: i64, proven: &[usize]| {
            let mut tally = Tally::new(vec![0], &[]);
            [(rises, 11), (falls, 9)].iter().for_each(|&(times, now)| (0..times).for_each(|step| tally.count(&[10], &[now], Some([step % rooms, 0]))));
            kinds(&tally, Vec::new(), proven)
        };
        let changed = |rises, falls, rooms| judged(rises, falls, rooms, &[]);
        assert_eq!((changed(100, 300, 2), judged(100, 300, 2, &[0])), (BTreeSet::from([Kind::Supply]), BTreeSet::from([Kind::Proven])));
        assert!(changed(100, 300, 1).is_empty(), "one room's object");
        assert!(changed(200, 300, 2).is_empty(), "it rises nearly as often");
        assert!(changed(0, 300, 2).is_empty(), "nobody was ever given any");
    }

    #[test]
    fn a_number_that_dreams_moved_on_is_a_supply_only_once_that_is_proven() {
        let mut tally = Tally::new(vec![0], &[]);
        [(100, 11), (300, 9)].iter().for_each(|&(times, now)| (0..times).for_each(|step| tally.count(&[10], &[now], Some([step % 2, 0]))));
        let moved_on = |byte| [Pushed { room: [0, 0], number: crate::dreams::Move { byte, rises: true }, leaves: Vec::new(), signs: Vec::new(), at: Some(8) }];
        let told = |byte, proven: &[usize]| learned(&tally, &moved_on(byte), &proven.iter().copied().collect(), &BTreeSet::new()).0.iter().map(|entry| entry.kind).collect::<Vec<_>>();
        assert_eq!([told(1, &[]), told(0, &[]), told(0, &[0])], [vec![Kind::Supply], vec![], vec![Kind::Proven]]);
        [&[][..], &[0]].iter().for_each(|proven| assert_eq!(candidates(&tally, &moved_on(0), &proven.iter().copied().collect()), BTreeSet::from([0]), "it goes on being asked"));
    }

    #[test]
    fn what_a_push_leaves_stands_for_all_that_moves_with_it() {
        let told = |large: u8, leaves: Vec<Mark>| {
            let mut tally = Tally::new(vec![0; 2], &[]);
            (0..100_000).for_each(|_| tally.count(&[0; 2], &[0; 2], None));
            [(100, 0, large), (5, large, 0)].iter().for_each(|&(times, was, is)| (0..times).for_each(|step| tally.count(&[was; 2], &[is; 2], Some([step % 2, 0]))));
            let hoard = learned(&tally, &[Pushed { room: [0, 0], number: crate::dreams::Move::down(9), leaves, signs: Vec::new(), at: None }], &BTreeSet::new(), &BTreeSet::new());
            hoard.0.iter().map(|entry| (entry.byte, entry.kind)).collect::<BTreeSet<_>>()
        };
        assert_eq!(told(100, Vec::new()), BTreeSet::from([(0, Kind::Supply)]), "the first, if no push left either");
        assert_eq!(told(1, vec![(1, 1, 1)]), BTreeSet::from([(1, Kind::Item)]));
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
    fn a_tally_is_of_as_many_bytes_as_all_its_parts() {
        let mut whole = Tally::new(vec![0; 3], &[]);
        whole.count(&[0; 3], &[1; 3], Some([0, 0]));
        let broken = |change: fn(&mut Tally)| { let mut tally = whole.clone(); change(&mut tally); tally.is_of(3) };
        assert!(whole.is_of(3) && !whole.is_of(4));
        assert!(!broken(|tally| tally.origin.truncate(2)));
        assert!(!broken(|tally| tally.changes.truncate(2)));
        assert!(!broken(|tally| tally.differed.truncate(2)));
        assert!(!broken(|tally| { tally.away.insert([1, 0], vec![true]); }));
    }

    #[test]
    fn a_bit_that_differed_once_never_counts_again() {
        let mut tally = Tally::new(vec![5, 1], &[]);
        [[5, 1], [5, 2], [5, 1]].iter().for_each(|memory| tally.see(memory));
        assert_eq!(tally.never_changed(), [255, !3]);
    }

    #[test]
    fn levels_double() {
        assert_eq!([0, 1, 2, 3, 4, 127, 128, 255].map(level), [0, 1, 2, 2, 3, 7, 8, 8]);
    }
}
