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

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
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
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct Entry {
    pub byte: u32,
    pub mask: u8,
    pub kind: Kind,
}

impl Entry {
    pub fn read(&self, memory: &[u8]) -> u8 {
        memory[self.byte as usize] & self.mask
    }
}

/// What a save holds of each entry of the hoard.
pub type Held = Vec<u8>;

/// What is worth holding.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Hoard(pub Vec<Entry>);

/// An amount by doublings: 0, 1, 2 to 3, 4 to 7 and so on.
pub fn level(amount: u8) -> u8 {
    (u8::BITS - amount.leading_zeros()) as u8
}

impl Hoard {
    /// What one holds of each entry otherwise than another, supplies by level.
    pub fn changed(&self, before: &[u8], now: &[u8]) -> Vec<(u32, u8)> {
        let told = |kind, amount| if matches!(kind, Kind::Supply | Kind::Proven) { level(amount) } else { amount };
        let entries = self.0.iter().zip(before.iter().zip(now)).map(|(entry, (&before, &now))| (entry.byte, told(entry.kind, before), told(entry.kind, now)));
        entries.filter(|(_, before, now)| before != now).map(|(byte, _, now)| (byte, now)).collect()
    }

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
}

impl Changes {
    fn all(&self) -> f64 {
        f64::from(self.up + self.down)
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

    pub fn count(&mut self, before: &[u8], now: &[u8], room: Point) {
        self.steps += 1;
        for (changes, (&was, &is)) in self.changes.iter_mut().zip(before.iter().zip(now)).filter(|(_, (was, is))| was != is) {
            changes.up += u32::from(is > was);
            changes.down += u32::from(is < was);
            changes.small += u32::from(is.abs_diff(was) <= SMALL);
            changes.cleared += u32::from(is > was && is & was != was && is - was <= SMALL);
        }
        let away = self.away.entry(room).or_insert_with(|| vec![false; now.len()]);
        away.iter_mut().zip(now.iter().zip(&self.origin)).for_each(|(away, (now, origin))| *away |= now != origin);
    }

    fn rooms(&self, byte: usize) -> usize {
        self.away.values().filter(|away| away[byte]).count()
    }

    /// Goes up rarely and stays.
    fn gained(&self, byte: usize, rooms: usize) -> bool {
        let changes = self.changes[byte];
        changes.up > changes.down
            && changes.all() <= RARE * f64::from(self.steps)
            && f64::from(changes.up) >= ONE_WAY * changes.all()
            && self.rooms(byte) >= rooms
    }

    fn spent(&self, byte: usize) -> bool {
        let changes = self.changes[byte];
        changes.up >= 1 && changes.down >= SPENT * changes.up && changes.mostly_small() && self.rooms(byte) >= ROOMS
    }

    /// Falls in small steps now and then, as ammunition does and an item doesn't.
    fn drops(&self, byte: usize) -> bool {
        self.changes[byte].down > 0 && self.changes[byte].mostly_small()
    }

    fn counts(&self, byte: usize) -> bool {
        self.changes[byte].cleared > 0
    }

    /// Seen rising, never falling.
    pub fn lasting(&self) -> Vec<usize> {
        (0..self.changes.len()).filter(|&byte| self.changes[byte].down == 0 && self.gained(byte, ROOMS)).collect()
    }

    /// The bytes that are gained or spent, one for all that moved as one: which of them stands for the rest is as good as the next, but a preferred one goes first.
    fn movers(&self, preferred: &BTreeSet<u32>, junk: &BTreeSet<u32>) -> BTreeSet<u32> {
        let mut together: FxHashMap<(u32, u32, Vec<bool>), Vec<u32>> = FxHashMap::default();
        for byte in (0..self.changes.len()).filter(|&byte| self.gained(byte, ROOMS) || self.spent(byte)) {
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
    clocks: BTreeSet<u32>,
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

    fn vouched(&self, tally: &Tally) -> BTreeSet<u32> {
        self.froze.keys().copied().filter(|&byte| tally.gained(byte as usize, ROOMS)).collect()
    }

    /// One room is enough: the freeze vouches for an item.
    fn items(&self, tally: &Tally) -> BTreeSet<u32> {
        let is_item = |byte: u32| tally.gained(byte as usize, 1) && !tally.drops(byte as usize) && !self.in_play.contains(&byte) && !self.clocks.contains(&byte);
        self.froze.keys().copied().filter(|&byte| is_item(byte)).collect()
    }
}

/// The bytes that are items for sure: vouched for by a pickup or a boss's death; and lasting changes nothing vouches for.
fn items(tally: &Tally, pickups: &Pickups, bosses: &[Boss]) -> (BTreeSet<u32>, BTreeSet<u32>) {
    let left_by_deaths: BTreeSet<u32> = bosses.iter().flat_map(|boss| &boss.death).filter(|(.., now)| *now != 0).map(|&(byte, ..)| byte as u32).collect();
    let lasting: BTreeSet<u32> = tally.lasting().into_iter().map(|byte| byte as u32).filter(|byte| !pickups.clocks.contains(byte)).collect();
    let sure = &pickups.items(tally) | &(&lasting & &left_by_deaths);
    let unsure = &lasting - &sure;
    (sure, unsure)
}

fn listed(tally: &Tally, bytes: &BTreeSet<u32>, kind: Kind) -> Vec<Entry> {
    let masks = |byte: u32| if tally.counts(byte as usize) { vec![255] } else { (0..8).map(|bit| 1 << bit).collect() };
    bytes.iter().flat_map(|&byte| masks(byte).into_iter().map(move |mask| Entry { byte, mask, kind })).collect()
}

/// Whether the items are others than hoard's: a change to tell every save at once.
pub fn new_items(tally: &Tally, pickups: &Pickups, bosses: &[Boss], hoard: &Hoard) -> bool {
    listed(tally, &items(tally, pickups, bosses).0, Kind::Item) != hoard.items().collect::<Vec<_>>()
}

/// The bytes that may be supplies: what the judge (supplies.rs) is asked about.
pub fn candidates(tally: &Tally, pickups: &Pickups, bosses: &[Boss]) -> BTreeSet<u32> {
    let (sure, unsure) = items(tally, pickups, bosses);
    let none = BTreeSet::new();
    &(&(&tally.movers(&none, &none) | &pickups.vouched(tally)) - &sure) - &unsure
}

pub fn learned(tally: &Tally, pickups: &Pickups, bosses: &[Boss], proven: &BTreeSet<u32>, junk: &BTreeSet<u32>) -> Hoard {
    let (sure, unsure) = items(tally, pickups, bosses);
    let preferred = &(&sure | &unsure) | &pickups.vouched(tally);
    let supplies = &(&(&(&tally.movers(&preferred, junk) | &pickups.vouched(tally)) - junk) - &sure) - &unsure;
    let supply = |&byte: &u32| Entry { byte, mask: 255, kind: if proven.contains(&byte) { Kind::Proven } else { Kind::Supply } };
    let mut entries = [listed(tally, &sure, Kind::Item), listed(tally, &unsure, Kind::Unsure), supplies.iter().map(supply).collect()].concat();
    entries.sort_by_key(|entry| (entry.byte, entry.mask));
    Hoard(entries)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn what_changed_is_told_by_doublings_for_supplies_only() {
        let hoard = Hoard([(1, Kind::Item), (2, Kind::Proven), (3, Kind::Supply)].map(|(byte, kind)| Entry { byte, mask: 255, kind }).to_vec());
        assert_eq!(hoard.changed(&[4, 4, 4], &[5, 7, 8]), [(1, 5), (3, 4)]);
        assert_eq!([0, 1, 2, 3, 4, 255].map(level), [0, 1, 2, 2, 3, 8]);
    }

    #[test]
    fn a_flag_that_gives_way_to_a_higher_one_makes_no_counter() {
        let cleared = |was, is| { let mut tally = Tally::new(vec![0]); tally.count(&[was], &[is], [0, 0]); tally.changes[0].cleared > 0 };
        assert!(cleared(1, 2) && cleared(5, 10) && !cleared(1, 130) && !cleared(1, 3));
    }

    #[test]
    fn a_tally_is_of_as_many_bytes_as_all_its_parts() {
        let mut whole = Tally::new(vec![0; 3]);
        whole.count(&[0; 3], &[1; 3], [0, 0]);
        let broken = |change: fn(&mut Tally)| { let mut tally = whole.clone(); change(&mut tally); tally.is_of(3) };
        assert!(whole.is_of(3) && !whole.is_of(4));
        assert!(!broken(|tally| tally.origin.truncate(2)));
        assert!(!broken(|tally| tally.changes.truncate(2)));
        assert!(!broken(|tally| { tally.away.insert([1, 0], vec![true]); }));
    }
}
