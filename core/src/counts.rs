//! What saves hold: which bytes of memory last and which are supplies, learned from how kept saves differ from the saves they came from.
#![forbid(unsafe_code)]
use std::collections::BTreeSet;

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::place::Point;

// General shapes with rough cutoffs, the same for every game.
const RARE: f64 = 0.01; // what lasts changes on at most this share of the steps from a save to the next
const ONE_WAY: f64 = 0.9; // ... with at least this share of its changes the same way
const SPENT: u32 = 2; // a supply falls at least this many times as often as it rises
const SMALL: u8 = 16; // a change of at most this is a small step
const SMALL_SHARE: f64 = 0.99; // a supply's changes are nearly all small
const ROOMS: usize = 2; // rooms whose saves hold the byte away from where it began: one room's object isn't a supply

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum Kind {
    /// Rose and never fell: an item, a door opened, a boss's death, or junk
    Lasting,
    /// Spent and refilled
    Supply,
    /// A supply that trying it proved to be one
    Proven,
}

/// Bits of a byte of memory. A lasting byte is one whole number if it counts, else one entry a bit.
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

impl Hoard {
    pub fn held(&self, memory: &[u8]) -> Held {
        self.0.iter().map(|entry| entry.read(memory)).collect()
    }

    /// The positions of a kind's entries.
    pub fn of(&self, kind: Kind) -> impl Iterator<Item = usize> + '_ {
        self.0.iter().enumerate().filter(move |(_, entry)| entry.kind == kind).map(|(k, _)| k)
    }

    pub fn lasting(&self) -> impl Iterator<Item = Entry> + '_ {
        self.of(Kind::Lasting).map(|k| self.0[k])
    }

    pub fn position(&self, byte: u32, mask: u8) -> Option<usize> {
        self.0.iter().position(|entry| (entry.byte, entry.mask) == (byte, mask))
    }

    /// The more the better, the first number first: what lasts, proven supplies, all supplies.
    pub fn health(&self, held: &[u8]) -> [u32; 3] {
        let told = |kind| self.of(kind).map(|k| u32::from(held[k])).sum::<u32>();
        let proven = told(Kind::Proven);
        [told(Kind::Lasting), proven, proven + told(Kind::Supply)]
    }

    /// How much is held of each proven supply, by doublings: 0, 1, 2-3, 4-7, on to 128-255, are 0 to 8.
    pub fn levels(&self, held: &[u8]) -> Vec<u8> {
        self.of(Kind::Proven).map(|k| (u8::BITS - held[k].leading_zeros()) as u8).collect()
    }

    pub fn has_all_lasting_of(&self, mine: &[u8], its: &[u8]) -> bool {
        self.of(Kind::Lasting).all(|k| mine[k] >= its[k])
    }
}

/// How often each byte changed from a save to the save its try found, and how.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
struct Changes {
    up: u32,
    down: u32,
    small: u32,
    /// Rose while losing a bit: it counts, it is no set of bits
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

#[derive(Clone, Debug, PartialEq)]
pub struct Tally {
    origin: Vec<u8>,
    /// Bytes that change while nobody plays
    clocks: BTreeSet<u32>,
    changes: Vec<Changes>,
    steps: u32,
    /// For each room, the bytes some save there held away from the origin's value
    away: FxHashMap<Point, Vec<bool>>,
}

impl Tally {
    pub fn new(origin: Vec<u8>, clocks: &[u32]) -> Self {
        Tally { clocks: clocks.iter().copied().collect(), changes: vec![Changes::default(); origin.len()], origin, steps: 0, away: FxHashMap::default() }
    }

    pub fn count(&mut self, before: &[u8], now: &[u8], room: Point) {
        self.steps += 1;
        for (changes, (&was, &is)) in self.changes.iter_mut().zip(before.iter().zip(now)).filter(|(_, (was, is))| was != is) {
            changes.up += u32::from(is > was);
            changes.down += u32::from(is < was);
            changes.small += u32::from(is.abs_diff(was) <= SMALL);
            changes.cleared += u32::from(is > was && is & was != was);
        }
        let away = self.away.entry(room).or_insert_with(|| vec![false; now.len()]);
        away.iter_mut().zip(now.iter().zip(&self.origin)).for_each(|(away, (now, origin))| *away |= now != origin);
    }

    fn rooms(&self, byte: usize) -> usize {
        self.away.values().filter(|away| away[byte]).count()
    }

    /// Goes up rarely and stays.
    fn gained(&self, byte: usize) -> bool {
        let changes = self.changes[byte];
        changes.up > changes.down
            && changes.all() <= RARE * f64::from(self.steps)
            && f64::from(changes.up) >= ONE_WAY * changes.all()
            && self.rooms(byte) >= if changes.down == 0 { 1 } else { ROOMS } // arm: one room is enough to last
    }

    fn spent(&self, byte: usize) -> bool {
        let changes = self.changes[byte];
        changes.up >= 1 && changes.down >= SPENT * changes.up && changes.mostly_small() && self.rooms(byte) >= ROOMS
    }

    fn counts(&self, byte: usize) -> bool {
        self.changes[byte].cleared > 0
    }

    /// Seen rising, never falling.
    pub fn lasting(&self) -> Vec<usize> {
        (0..self.changes.len()).filter(|&byte| self.changes[byte].down == 0 && self.gained(byte) && !self.clocks.contains(&(byte as u32))).collect()
    }

    /// The bytes that are gained or spent and have fallen, one for all that moved as one: which of them stands for the rest is as good as the next.
    fn movers(&self, junk: &BTreeSet<u32>) -> BTreeSet<u32> {
        let mut together: FxHashMap<(u32, u32, Vec<bool>), Vec<u32>> = FxHashMap::default();
        for byte in (0..self.changes.len()).filter(|&byte| self.changes[byte].down > 0 && (self.gained(byte) || self.spent(byte))) {
            let rooms = self.away.values().map(|away| away[byte]).collect();
            together.entry((self.changes[byte].up, self.changes[byte].down, rooms)).or_default().push(byte as u32);
        }
        together.values().filter(|bytes| !bytes.iter().any(|byte| junk.contains(byte))).map(|bytes| bytes[0]).collect()
    }
}

/// The bytes that may be supplies: what the judge (supplies.rs) is asked about.
pub fn candidates(tally: &Tally) -> BTreeSet<u32> {
    tally.movers(&BTreeSet::new())
}

pub fn learned(tally: &Tally, proven: &BTreeSet<u32>, junk: &BTreeSet<u32>) -> Hoard {
    let masks = |byte: usize| if tally.counts(byte) { vec![255] } else { (0..8).map(|bit| 1 << bit).collect() };
    let lasting = tally.lasting().into_iter().flat_map(|byte| masks(byte).into_iter().map(move |mask| Entry { byte: byte as u32, mask, kind: Kind::Lasting }));
    let supply = |byte: u32| Entry { byte, mask: 255, kind: if proven.contains(&byte) { Kind::Proven } else { Kind::Supply } };
    let mut entries: Vec<Entry> = lasting.chain(tally.movers(junk).into_iter().map(supply)).collect();
    entries.sort_by_key(|entry| (entry.byte, entry.mask));
    Hoard(entries)
}

#[cfg(test)]
mod tests {
    use super::*;

    const LASTS: usize = 0;

    /// 1000 steps between two rooms, in which a byte rises once and lasts; tell changes what each step from memory to memory sees.
    fn told(clocks: &[u32], rooms: i64, tell: impl Fn(usize, &mut [u8; 3], &mut [u8; 3])) -> Tally {
        let mut tally = Tally::new(vec![0; 3], clocks);
        for step in 0..1000 {
            let (mut before, mut now) = ([u8::from(step > 500), 0, 0], [u8::from(step >= 500), 0, 0]);
            tell(step, &mut before, &mut now);
            tally.count(&before, &now, [step as i64 % rooms, 0]);
        }
        tally
    }

    #[test]
    fn what_rose_for_good_in_two_rooms_lasts() {
        let nothing_more = |_, _: &mut _, _: &mut _| {};
        assert_eq!(told(&[], 2, nothing_more).lasting(), [LASTS]);
        assert!(told(&[], 1, nothing_more).lasting().is_empty(), "one room's object");
        assert!(told(&[LASTS as u32], 2, nothing_more).lasting().is_empty(), "a clock");
        let fell_once = told(&[], 2, |step, before, now| if step == 900 { (before[LASTS], now[LASTS]) = (1, 0) });
        assert!(fell_once.lasting().is_empty());
        let rises_often = told(&[], 2, |step, before, now| (before[1], now[1]) = ((step / 10) as u8, (step + 1).div_euclid(10) as u8));
        assert_eq!(rises_often.lasting(), [LASTS]);
    }

    #[test]
    fn a_byte_is_lasting_or_a_supply_never_both() {
        const SPENT: usize = 1;
        const JUNK: usize = 2;
        // Refilled from 1 to 9 every so many steps, and then spent one by one
        let spend = |byte: usize, every: usize| move |step: usize, before: &mut [u8; 3], now: &mut [u8; 3]| {
            let left = |since: usize| 9 - since.min(8) as u8;
            let since = step % every;
            (before[byte], now[byte]) = (if since == 0 { 1 } else { left(since - 1) }, left(since));
        };
        let tally = told(&[], 2, |step, before, now| { spend(SPENT, 300)(step, before, now); spend(JUNK, 200)(step, before, now) });
        assert_eq!(candidates(&tally).into_iter().collect::<Vec<_>>(), [SPENT as u32, JUNK as u32]);
        let hoard = learned(&tally, &BTreeSet::from([SPENT as u32]), &BTreeSet::from([JUNK as u32]));
        let kinds: Vec<(u32, u8, Kind)> = hoard.0.iter().map(|entry| (entry.byte, entry.mask, entry.kind)).collect();
        let bits = (0..8).map(|bit| (LASTS as u32, 1 << bit, Kind::Lasting));
        assert_eq!(kinds, bits.chain([(SPENT as u32, 255, Kind::Proven)]).collect::<Vec<_>>());
    }

    #[test]
    fn levels_double_and_are_of_proven_supplies_alone() {
        let entry = |(byte, kind)| Entry { byte, mask: 255, kind };
        let hoard = Hoard((0..).zip([Kind::Lasting, Kind::Proven, Kind::Supply, Kind::Proven]).map(entry).collect());
        for (held, level) in [(0, 0), (1, 1), (2, 2), (3, 2), (4, 3), (127, 7), (128, 8), (255, 8)] {
            assert_eq!(hoard.levels(&[9, held, 9, 1]), [level, 1]);
        }
    }
}
