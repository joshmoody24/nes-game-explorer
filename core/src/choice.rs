//! Which save is played next: rarely tried ones, few at their place, with a rare look, on young ground.
#![forbid(unsafe_code)]
use rustc_hash::FxHashMap;

use crate::archive::{Archive, Save};
use crate::dice::Dice;
use crate::log::Id;

const REUSE: usize = 200; // choices by the same weights: at least this many, or a thousandth of the archive

#[derive(Default)]
pub struct Choice {
    ids: Vec<Id>,
    /// Running sums of the saves' weights
    cumulative: Vec<u64>,
    left: usize,
    made: usize,
}

impl Choice {
    pub fn pick(&mut self, archive: &Archive, dice: &mut Dice) -> Id {
        loop {
            if self.left == 0 || if crate::variant("made") { archive.made * 100 > self.made * 101 } else { archive.len() * 100 > self.ids.len() * 101 } {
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
        self.made = archive.made;
        self.left = REUSE.max(self.ids.len() / 1000);
    }
}

fn cumulative(weights: Vec<u64>) -> impl Iterator<Item = u64> {
    weights.into_iter().scan(0, |sum, weight| { *sum += weight; Some(*sum) })
}

/// In the archive's order.
pub fn weights(archive: &Archive) -> Vec<u64> {
    let mut looks: FxHashMap<i64, u64> = FxHashMap::default();
    archive.saves().for_each(|(_, save)| *looks.entry(save.look).or_default() += 1);
    let mut ages: Vec<Id> = archive.saves().map(|(_, save)| save.ground).collect();
    ages.sort_unstable();
    let at_least_as_old = |save: &Save| ages.partition_point(|&ground| ground <= save.ground) as u64;
    archive.saves().map(|(_, save)| {
        let alike = archive.crowd(&save.place) as u64 * looks[&save.look];
        (rarely_tried(save.tries) * at_least_as_old(save) / alike).max(1)
    }).collect()
}

/// 2^20 / sqrt(1 + tries), rounded down.
fn rarely_tried(tries: u64) -> u64 {
    ((1u64 << 40) / (1 + tries)).isqrt()
}
