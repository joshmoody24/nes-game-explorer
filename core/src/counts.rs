//! What saves hold: which bytes of memory are items and which supplies, learned from how kept saves differ from the saves they came from.
#![forbid(unsafe_code)]
use std::collections::BTreeSet;

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::dreams::Boss;
use crate::place::Point;

// General shapes with rough cutoffs, the same for every game.
const RARE: f64 = 0.01; // an item changes on at most this share of the steps from a save to the next
const ONE_WAY: f64 = 0.9; // ... with at least this share of its changes the same way
const SPENT: u32 = 2; // a supply falls at least this many times as often as it rises
const SMALL: u8 = 16; // a change of at most this is a small step
const SMALL_SHARE: f64 = 0.99; // a supply's changes are nearly all small
const ROOMS: usize = 2; // rooms whose saves hold the byte away from where it began: one room's object isn't a supply

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub enum Kind {
    /// Picked up and kept
    Item,
    /// A change that lasts and that no pickup or boss's death vouches for: a door opened, or junk
    Unsure,
    /// Spent and refilled
    Supply,
    /// A supply that trying it proved to be one
    Proven,
}

/// Bits of a byte of memory. An item byte is one whole number if it counts, else one entry a bit.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub struct Entry {
    pub byte: u32,
    pub mask: u8,
    pub kind: Kind,
}

impl Entry {
    pub fn read(&self, memory: &[u8]) -> u8 {
        memory[self.byte as usize] & self.mask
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

impl Hoard {
    pub fn held(&self, memory: &[u8]) -> Held {
        self.0.iter().map(|entry| entry.read(memory)).collect()
    }

    /// The positions of a kind's entries.
    pub fn of(&self, kind: Kind) -> impl Iterator<Item = usize> + '_ {
        self.0.iter().enumerate().filter(move |(_, entry)| entry.kind == kind).map(|(k, _)| k)
    }

    pub fn items(&self) -> impl Iterator<Item = Entry> + '_ {
        self.of(Kind::Item).map(|k| self.0[k])
    }

    pub fn position(&self, byte: u32, mask: u8) -> Option<usize> {
        self.0.iter().position(|entry| (entry.byte, entry.mask) == (byte, mask))
    }

    /// The more the better, the first number first: items, proven supplies, all supplies, and what nothing vouches for.
    pub fn health(&self, held: &[u8]) -> [u32; 4] {
        let told = |kind| self.of(kind).map(|k| u32::from(held[k])).sum::<u32>();
        let proven = told(Kind::Proven);
        [told(Kind::Item), proven, proven + told(Kind::Supply), told(Kind::Unsure)]
    }

    pub fn has_every_item_of(&self, mine: &[u8], its: &[u8]) -> bool {
        self.of(Kind::Item).all(|k| mine[k] >= its[k])
    }

    /// At least as much of all that surely counts.
    pub fn covers(&self, mine: &[u8], its: &[u8]) -> bool {
        self.has_every_item_of(mine, its) && self.of(Kind::Proven).all(|k| mine[k] >= its[k])
    }

    pub fn has_more_unsure(&self, mine: &[u8], its: &[u8]) -> bool {
        self.of(Kind::Unsure).any(|k| mine[k] > its[k])
    }
}

/// How often each byte changed from a save to the save its try found, and how.
#[derive(Clone, Copy, Debug, Default, PartialEq, Serialize, Deserialize)]
struct Changes {
    up: u32,
    down: u32,
    small: u32,
    /// Rose a little while losing a bit: it counts, it is no set of bits. A flag that gives way to a higher one (Kraid's kill, 1, to his raised statue, 130) leaps
    cleared: u32,
    /// Of up and of down: won bits and lost others by a leap, as who takes the wave beam, 64, gives the ice beam, 128, for it
    #[serde(default)] // files from before it was counted
    exchanged_up: u32,
    #[serde(default)]
    exchanged_down: u32,
    /// Lost some bits, kept others and won none, and isn't as when the game began: Kraid's raised statue, 130, can become 128
    #[serde(default)] // starts written before it was counted: each fall is then a loss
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
    changes: Vec<Changes>,
    steps: u32,
    /// For each room, the bytes some save there held away from the origin's value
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
        self.origin.len() == bytes && self.changes.len() == bytes && self.away.values().all(|away| away.len() == bytes)
    }

    pub fn new(origin: Vec<u8>) -> Self {
        Tally { changes: vec![Changes::default(); origin.len()], origin, steps: 0, away: FxHashMap::default() }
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

    fn is_in(&self, rooms: usize, byte: usize) -> bool {
        self.away.values().filter(|away| away[byte]).take(rooms).count() == rooms
    }

    /// Goes up rarely and stays.
    fn gained(&self, byte: usize) -> bool {
        self.stays(byte, ROOMS, self.changes[byte].rises_and_falls())
    }

    /// One room is enough: a pickup vouches for it.
    fn picked_up(&self, byte: usize) -> bool {
        self.is_kept(byte, 1, 0)
    }

    /// A number that climbs by leaps looks like a set of bits, so either reading will do. gave_way: how many of its losses are none.
    fn is_kept(&self, byte: usize, rooms: usize, gave_way: u32) -> bool {
        let changes = self.changes[byte];
        [changes.rises_and_falls(), changes.gains_and_losses()].into_iter().any(|(gained, lost)| self.stays(byte, rooms, (gained, lost - gave_way)))
    }

    fn stays(&self, byte: usize, rooms: usize, (gained, lost): (u32, u32)) -> bool {
        gained > lost
            && self.changes[byte].all() <= RARE * f64::from(self.steps)
            && f64::from(gained) >= ONE_WAY * f64::from(gained + lost)
            && self.is_in(rooms, byte)
    }

    /// Such a mark isn't lost where it only gives way to another.
    fn left_by_a_death(&self, byte: usize) -> bool {
        self.is_kept(byte, ROOMS, self.changes[byte].gave_way)
    }

    fn spent(&self, byte: usize) -> bool {
        let changes = self.changes[byte];
        self.falls_oftener(byte) && changes.mostly_small()
    }

    /// Its falls are small, but what it is given may come in heaps.
    fn spent_and_given(&self, byte: usize) -> bool {
        let changes = self.changes[byte];
        self.falls_oftener(byte) && changes.all() - f64::from(changes.small) <= f64::from(changes.up) + (1.0 - SMALL_SHARE) * changes.all()
    }

    fn falls_oftener(&self, byte: usize) -> bool {
        let changes = self.changes[byte];
        changes.up >= 1 && changes.down >= SPENT * changes.up && self.is_in(ROOMS, byte)
    }

    /// Falls in small steps now and then, as ammunition does and an item doesn't.
    fn drops(&self, byte: usize) -> bool {
        self.changes[byte].down > 0 && self.changes[byte].mostly_small()
    }

    pub fn counts(&self, byte: usize) -> bool {
        self.changes[byte].counts()
    }

    /// Seen rising, never falling.
    fn lasting(&self) -> Vec<usize> {
        (0..self.changes.len()).filter(|&byte| self.changes[byte].down == 0 && self.gained(byte)).collect()
    }

    /// The bytes that are gained or spent, one for all that moved as one: which of them stands for the rest is as good as the next, but a preferred one goes first.
    fn movers(&self, preferred: &BTreeSet<u32>, junk: &BTreeSet<u32>) -> BTreeSet<u32> {
        let mut together: FxHashMap<(u32, u32, Vec<bool>), Vec<u32>> = FxHashMap::default();
        for byte in (0..self.changes.len()).filter(|&byte| self.gained(byte) || self.spent(byte)) {
            let rooms = self.away.values().map(|away| away[byte]).collect();
            together.entry((self.changes[byte].up, self.changes[byte].down, rooms)).or_default().push(byte as u32);
        }
        together.values().filter(|bytes| !bytes.iter().any(|byte| junk.contains(byte)))
            .map(|bytes| *bytes.iter().find(|byte| preferred.contains(byte)).unwrap_or(&bytes[0])).collect()
    }
}

/// What play said of bytes beside their counts.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Pickups {
    /// Bytes that change while nobody plays
    pub clocks: BTreeSet<u32>,
    /// Bytes that rose while the game froze for a pickup, and what was seen of their values: (all bits, the highest)
    froze: FxHashMap<u32, (u8, u8)>,
    /// Bytes seen changing without one since they last did
    in_play: BTreeSet<u32>,
}

impl Pickups {
    pub fn new(clocks: &[u32]) -> Self {
        Pickups { clocks: clocks.iter().copied().collect(), ..Self::default() }
    }

    pub fn see(&mut self, acquired: &[(u32, u8)], in_play: &[u32]) {
        for &(byte, value) in acquired {
            let (bits, highest) = self.froze.get(&byte).copied().unwrap_or_default();
            if value & !bits != 0 || value > highest {
                self.froze.insert(byte, (bits | value, highest.max(value)));
                self.in_play.remove(&byte);
            }
        }
        self.in_play.extend(in_play);
    }

    /// Whether a byte seen in a pickup rose: only a save can make an item of it.
    pub fn rose(&self, before: &[u8], now: &[u8]) -> bool {
        self.froze.keys().any(|&byte| now[byte as usize] > before[byte as usize])
    }

    /// Seen rising, never falling, and only while somebody plays.
    pub fn lasting(&self, tally: &Tally) -> Vec<usize> {
        tally.lasting().into_iter().filter(|&byte| !self.clocks.contains(&(byte as u32))).collect()
    }

    fn vouched(&self, tally: &Tally) -> BTreeSet<u32> {
        self.froze.keys().copied().filter(|&byte| tally.gained(byte as usize)).collect()
    }

    fn items(&self, tally: &Tally) -> BTreeSet<u32> {
        let is_item = |byte: u32| tally.picked_up(byte as usize) && !tally.drops(byte as usize) && !self.in_play.contains(&byte) && !self.clocks.contains(&byte);
        self.froze.keys().copied().filter(|&byte| is_item(byte)).collect()
    }
}

/// The bytes that are items for sure: vouched for by a pickup or a boss's death.
fn sure_items(tally: &Tally, pickups: &Pickups, bosses: &[Boss], proven: &BTreeSet<u32>) -> BTreeSet<u32> {
    let left_by_deaths = bosses.iter().flat_map(|boss| &boss.death).filter(|(.., now)| *now != 0).map(|&(byte, ..)| byte);
    let by_deaths = left_by_deaths.filter(|&byte| tally.left_by_a_death(byte)).map(|byte| byte as u32).filter(|byte| !pickups.clocks.contains(byte) && !proven.contains(byte));
    pickups.items(tally).into_iter().chain(by_deaths).collect()
}

/// Those, and lasting changes nothing vouches for.
fn items(tally: &Tally, pickups: &Pickups, bosses: &[Boss], proven: &BTreeSet<u32>) -> (BTreeSet<u32>, BTreeSet<u32>) {
    let sure = sure_items(tally, pickups, bosses, proven);
    let unsure = pickups.lasting(tally).into_iter().map(|byte| byte as u32).filter(|byte| !sure.contains(byte)).collect();
    (sure, unsure)
}

fn listed(tally: &Tally, bytes: &BTreeSet<u32>, kind: Kind) -> Vec<Entry> {
    let masks = |byte: u32| if tally.counts(byte as usize) { vec![255] } else { (0..8).map(|bit| 1 << bit).collect() };
    bytes.iter().flat_map(|&byte| masks(byte).into_iter().map(move |mask| Entry { byte, mask, kind })).collect()
}

pub fn sure_entries(tally: &Tally, pickups: &Pickups, bosses: &[Boss], proven: &BTreeSet<u32>) -> Vec<Entry> {
    listed(tally, &sure_items(tally, pickups, bosses, proven), Kind::Item)
}

/// The bytes that may be supplies: what the judge (supplies.rs) is asked about.
pub fn candidates(tally: &Tally, pickups: &Pickups, bosses: &[Boss], proven: &BTreeSet<u32>) -> BTreeSet<u32> {
    let (sure, unsure) = items(tally, pickups, bosses, proven);
    let none = BTreeSet::new();
    &(&(&tally.movers(&none, &none) | &pickups.vouched(tally)) - &sure) - &unsure
}

pub fn learned(tally: &Tally, pickups: &Pickups, bosses: &[Boss], proven: &BTreeSet<u32>, junk: &BTreeSet<u32>) -> Hoard {
    let (sure, unsure) = items(tally, pickups, bosses, proven);
    let preferred = &(&sure | &unsure) | &pickups.vouched(tally);
    let proven_still = proven.iter().copied().filter(|&byte| tally.spent_and_given(byte as usize)).collect();
    let supplies = &(&(&(&(&tally.movers(&preferred, junk) | &pickups.vouched(tally)) | &proven_still) - junk) - &sure) - &unsure;
    let supply = |&byte: &u32| Entry { byte, mask: 255, kind: if proven.contains(&byte) { Kind::Proven } else { Kind::Supply } };
    let mut entries = [listed(tally, &sure, Kind::Item), listed(tally, &unsure, Kind::Unsure), supplies.iter().map(supply).collect()].concat();
    entries.sort_by_key(|entry| (entry.byte, entry.mask));
    Hoard(entries)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::dreams::Mark;

    #[test]
    fn a_flag_that_gives_way_to_a_higher_one_makes_no_counter() {
        let cleared = |was, is| { let mut tally = Tally::new(vec![0]); tally.count(&[was], &[is], Some([0, 0])); tally.changes[0].cleared > 0 };
        assert!(cleared(1, 2) && cleared(5, 10) && !cleared(1, 130) && !cleared(1, 3));
    }

    fn tally_of(changes: &[(u32, u8, u8)]) -> Tally {
        let mut tally = Tally::new(vec![0]);
        tally.steps = 1_000_000;
        changes.iter().for_each(|&(times, was, is)| (0..times).for_each(|step| tally.count(&[was], &[is], Some([i64::from(step % 2), 0]))));
        tally
    }

    #[test]
    fn an_exchange_of_bits_is_neither_a_gain_nor_a_loss_unless_the_byte_counts() {
        let judged = |changes: &[(u32, u8, u8)]| tally_of(changes).picked_up(0);
        let (taken, ice_for_wave, wave_for_ice) = ((90, 19, 147), (300, 147, 83), (300, 83, 147));
        assert!(judged(&[taken, ice_for_wave]) && judged(&[taken, ice_for_wave, wave_for_ice]));
        assert!(!judged(&[(50, 147, 83), wave_for_ice]), "nobody gained anything");
        assert!(judged(&[taken, (10, 147, 19)]) && !judged(&[taken, (11, 147, 19)]) && !judged(&[taken, ice_for_wave, wave_for_ice, (11, 147, 19)]), "exchanges don't make up for losses");
        assert!(judged(&[taken, (10, 4, 3)]) && !judged(&[taken, (11, 4, 3)]), "a small step down is a loss, whatever its bits");
        assert!(!judged(&[taken, ice_for_wave, (1, 3, 4)]), "it counts: a leap down is a loss");
        assert!(judged(&[(9_000, 0, 1)]) && !judged(&[(9_000, 0, 1), (2_000, 64, 128)]), "one that changes at every turn is no item, and an exchange is a change");
    }

    #[test]
    fn what_climbs_by_leaps_and_never_falls_stays() {
        let climbs = [(50, 0, 30), (50, 30, 60), (50, 60, 90)];
        assert!(tally_of(&climbs).picked_up(0) && !tally_of(&climbs).counts(0));
        assert!(tally_of(&climbs[1..]).picked_up(0), "each of these wins some bits and loses others");
        assert!(tally_of(&[climbs[1], climbs[2], (10, 90, 60)]).picked_up(0) && !tally_of(&[climbs[1], climbs[2], (12, 90, 60)]).picked_up(0));
    }

    #[test]
    fn what_rises_and_falls_by_exchanges_is_no_supply() {
        let mut tally = tally_of(&[(180, 0, 1), (100, 1, 64), (170, 64, 1)]);
        let mut pickups = Pickups::default();
        pickups.see(&[(0, 1)], &[0]);
        let candidates = |tally: &Tally, pickups: &Pickups| candidates(tally, pickups, &[], &BTreeSet::new());
        assert!(candidates(&tally, &pickups).is_empty(), "only an item's exchanges are left out");
        tally.changes[0] = Changes { up: 280, down: 20, ..Changes::default() };
        assert_eq!(candidates(&tally, &pickups), BTreeSet::from([0]));
    }

    #[test]
    fn a_tally_from_before_exchanges_were_told_apart_has_none() {
        let told: Changes = serde_json::from_str(r#"{"up": 9, "down": 1, "small": 0, "cleared": 0}"#).unwrap();
        assert_eq!(told.gains_and_losses(), (9, 1));
    }

    fn kinds(tally: &Tally, death: Vec<Mark>, proven: &[u32]) -> BTreeSet<Kind> {
        let hoard = learned(tally, &Pickups::default(), &[Boss { room: [0, 0], health: crate::dreams::Move::down(9), death, signs: Vec::new() }], &proven.iter().copied().collect(), &BTreeSet::new());
        hoard.0.iter().map(|entry| entry.kind).collect()
    }

    const BY_KRAID: Mark = (0, 1, 1);

    #[test]
    fn what_a_bosss_death_leaves_stays_an_item_though_it_becomes_another_mark() {
        let mut tally = Tally::new(vec![0]);
        let mut count = |times: u32, was, is| { (0..times).for_each(|step| tally.count(&[was], &[is], Some([i64::from(step % 2), 0]))); tally.clone() };
        count(100_000, 0, 0);
        let killed = count(100, 0, 1);
        assert_eq!((kinds(&killed, vec![BY_KRAID], &[]), kinds(&killed, Vec::new(), &[])), (BTreeSet::from([Kind::Item]), BTreeSet::from([Kind::Unsure])));
        count(130, 1, 130);
        let fell = count(300, 130, 128);
        assert_eq!((kinds(&fell, vec![BY_KRAID], &[]), kinds(&fell, Vec::new(), &[])), (BTreeSet::from([Kind::Item]), BTreeSet::new()));
        assert!(kinds(&fell, vec![(0, 1, 0)], &[]).is_empty(), "a death that clears a bit leaves nothing to hold");
        assert!(kinds(&count(100, 1, 0), vec![BY_KRAID], &[]).is_empty(), "what goes back to how the game began isn't kept");
    }

    #[test]
    fn what_rises_though_nobody_plays_tells_of_nothing_that_happened() {
        let mut tally = Tally::new(vec![0, 0]);
        (0..100_000).for_each(|_| tally.count(&[0, 0], &[0, 0], Some([0, 0])));
        (0..100).for_each(|step| tally.count(&[0, 0], &[1, 1], Some([step % 2, 0])));
        assert_eq!((Pickups::default().lasting(&tally), Pickups::new(&[0]).lasting(&tally)), (vec![0, 1], vec![1]));
    }

    #[test]
    fn a_proven_supply_stays_though_it_is_given_in_heaps() {
        let mut tally = Tally::new(vec![0]);
        (0..300).for_each(|step| tally.count(&[75 - (step % 75) as u8], &[74 - (step % 75) as u8], Some([step % 2, 0])));
        (0..30).for_each(|step| tally.count(&[0], &[75], Some([step % 2, 0])));
        assert!(!kinds(&tally, Vec::new(), &[]).contains(&Kind::Supply), "one that nobody proved goes");
        assert_eq!(kinds(&tally, Vec::new(), &[0]), BTreeSet::from([Kind::Proven]));
        let mut lost_in_heaps = |times| { (0..times).for_each(|step| tally.count(&[75], &[0], Some([step % 2, 0]))); kinds(&tally, Vec::new(), &[0]) };
        assert_eq!(lost_in_heaps(3), BTreeSet::from([Kind::Proven]), "one change in a hundred may be a large fall");
        assert!(lost_in_heaps(60).is_empty(), "what goes in heaps isn't spent");
    }

    #[test]
    fn a_supply_falls_oftener_than_it_rises_and_not_in_one_room_alone() {
        let judged = |rises: i64, falls: i64, rooms: i64, proven: &[u32]| {
            let mut tally = Tally::new(vec![0]);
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
    fn what_a_pickup_or_a_death_vouches_for_stands_for_all_that_moves_with_it() {
        let told = |large: u8, picked_up: &[(u32, u8)], death: Vec<Mark>| {
            let mut tally = Tally::new(vec![0; 2]);
            (0..100_000).for_each(|_| tally.count(&[0; 2], &[0; 2], None));
            [(100, 0, large), (5, large, 0)].iter().for_each(|&(times, was, is)| (0..times).for_each(|step| tally.count(&[was; 2], &[is; 2], Some([step % 2, 0]))));
            let mut pickups = Pickups::default();
            pickups.see(picked_up, &[]);
            let hoard = learned(&tally, &pickups, &[Boss { room: [0, 0], health: crate::dreams::Move::down(9), death, signs: Vec::new() }], &BTreeSet::new(), &BTreeSet::new());
            hoard.0.iter().map(|entry| (entry.byte, entry.kind)).collect::<BTreeSet<_>>()
        };
        assert_eq!(told(100, &[], Vec::new()), BTreeSet::from([(0, Kind::Supply)]), "the first, if nothing vouches for either");
        assert_eq!(told(100, &[(1, 100)], Vec::new()), BTreeSet::from([(1, Kind::Item)]));
        assert_eq!(told(1, &[], vec![(1, 1, 1)]), BTreeSet::from([(1, Kind::Item)]));
        assert_eq!(told(1, &[(1, 1)], Vec::new()), BTreeSet::from([(1, Kind::Supply)]), "it falls in small steps, so it is no item");
    }

    #[test]
    fn a_death_makes_no_item_of_what_is_spent() {
        let mut tally = Tally::new(vec![0]);
        let mut count = |was, is| (0..300).for_each(|step| tally.count(&[was], &[is], Some([step % 2, 0])));
        (0..300).for_each(|_| count(0, 0));
        count(25, 30);
        (26..=30).for_each(|left| count(left, left - 1));
        assert!(!kinds(&tally, vec![(0, 1, 1)], &[]).contains(&Kind::Item));
    }

    #[test]
    fn a_death_makes_no_item_of_a_proven_supply() {
        let mut tally = Tally::new(vec![0]);
        (0..100_000u32).for_each(|step| tally.count(&[9], &[match step % 2000 { 0 => 8, k if k % 200 == 1 => 12, _ => 9 }], Some([i64::from(step % 2), 0])));
        assert_eq!(kinds(&tally, vec![(0, 128, 128)], &[]), BTreeSet::from([Kind::Item]));
        assert_eq!(kinds(&tally, vec![(0, 128, 128)], &[0]), BTreeSet::from([Kind::Proven]));
    }

    #[test]
    fn a_tally_is_of_as_many_bytes_as_all_its_parts() {
        let mut whole = Tally::new(vec![0; 3]);
        whole.count(&[0; 3], &[1; 3], Some([0, 0]));
        let broken = |change: fn(&mut Tally)| { let mut tally = whole.clone(); change(&mut tally); tally.is_of(3) };
        assert!(whole.is_of(3) && !whole.is_of(4));
        assert!(!broken(|tally| tally.origin.truncate(2)));
        assert!(!broken(|tally| tally.changes.truncate(2)));
        assert!(!broken(|tally| { tally.away.insert([1, 0], vec![true]); }));
    }

    #[test]
    fn levels_double() {
        assert_eq!([0, 1, 2, 3, 4, 127, 128, 255].map(level), [0, 1, 2, 2, 3, 7, 8, 8]);
    }
}
