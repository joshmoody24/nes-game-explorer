//! Which save is played next: rarely tried ones, few at their place, with a rare look, on young ground.
#![forbid(unsafe_code)]
use rustc_hash::FxHashMap;

use crate::archive::Archive;
use crate::counts::Held;
use crate::dice::Dice;
use crate::log::Id;
use crate::place::Place;

const REUSE: usize = 200; // choices by the same weights: at least this many, or a thousandth of the archive

#[derive(Default)]
pub struct Choice {
    ids: Vec<Id>,
    /// Running sums of the saves' weights
    cumulative: Vec<u64>,
    left: usize,
}

impl Choice {
    pub fn pick(&mut self, archive: &Archive, dice: &mut Dice) -> Id {
        loop {
            if self.left == 0 || archive.len() * 100 > self.ids.len() * 101 {
                self.weigh(archive);
            }
            self.left -= 1;
            let id = self.ids[dice.drawn(&self.cumulative)];
            if archive.get(id).is_some() {
                return id;
            }
            self.left = 0;
        }
    }

    fn weigh(&mut self, archive: &Archive) {
        (self.ids, self.cumulative) = archive.saves().map(|(id, _)| id).zip(cumulative(weights(archive))).unzip();
        self.left = REUSE.max(self.ids.len() / 1000);
    }
}

fn cumulative(weights: Vec<u64>) -> impl Iterator<Item = u64> {
    weights.into_iter().scan(0, |sum, weight| { *sum += weight; Some(*sum) })
}

/// The saves of a spot that differ only in the health a boss has left (dreams.rs), drawn as one: they share its tries evenly, so a false name takes few from
/// other spots. A true one loses by it: nearly all its tries go to the many saves that hardly hurt him, and nobody wears him down.
struct One {
    place: Place,
    look: i64,
    ground: Id,
    tries: u64,
    saves: u64,
}

/// Each save's, in the archive's order.
pub fn weights(archive: &Archive) -> Vec<u64> {
    let (ones, of) = ones(archive);
    let (mut crowds, mut looks) = (FxHashMap::<Place, u64>::default(), FxHashMap::<i64, u64>::default());
    for one in &ones {
        *crowds.entry(one.place).or_default() += 1;
        *looks.entry(one.look).or_default() += 1;
    }
    let mut ages: Vec<Id> = ones.iter().map(|one| one.ground).collect();
    ages.sort_unstable();
    let weights: Vec<u64> = ones.iter().map(|one| {
        let at_least_as_old = ages.partition_point(|&ground| ground <= one.ground) as u64;
        let alike = crowds[&one.place] * looks[&one.look];
        (rarely_tried(one.tries) * at_least_as_old / alike / one.saves).max(1)
    }).collect();
    of.into_iter().map(|one| weights[one]).collect()
}

/// And which of them each save belongs to.
fn ones(archive: &Archive) -> (Vec<One>, Vec<usize>) {
    let mut ones: Vec<One> = Vec::with_capacity(archive.len());
    let mut split: FxHashMap<(Place, Held), usize> = FxHashMap::default();
    let of = archive.saves().map(|(_, save)| {
        let place = save.place.without_health();
        let new = ones.len();
        let k = if place == save.place { new } else { *split.entry((place, archive.hoard.lasting(&save.visit.held))).or_insert(new) };
        if k == new {
            ones.push(One { place, look: save.look, ground: save.ground, tries: 0, saves: 0 });
        }
        let one = &mut ones[k];
        (one.ground, one.tries, one.saves) = (one.ground.min(save.ground), one.tries + save.tries, one.saves + 1);
        k
    }).collect();
    (ones, of)
}

/// 2^20 / sqrt(1 + tries), rounded down.
fn rarely_tried(tries: u64) -> u64 {
    ((1u64 << 40) / (1 + tries)).isqrt()
}
