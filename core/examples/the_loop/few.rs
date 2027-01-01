//! Who goes on: a few, each drawn by a contest of her own.
use std::collections::BTreeSet;

use explorer_core::{archive::Save, counts::Hoard, dice::Dice};

pub const FEW: usize = 5;

/// What speaks for one: each thing by itself, the more the better.
pub fn merits(price: u64, can_use_up: bool, save: &Save, hoard: &Hoard, supplies: &BTreeSet<usize>) -> Vec<i64> {
    let held = supplies.iter().map(|&byte| i64::from(hoard.of_byte(&save.visit.held, byte)));
    [-(price as i64), i64::from(can_use_up)].into_iter().chain(held).collect()
}

/// Which of them, each at most once. In each contest all merits come in a new random order: who is best at the first stays, of those the best at the second, and so on.
pub fn by_contests(merits: &[Vec<i64>], dice: &mut Dice) -> Vec<usize> {
    let mut all: Vec<usize> = (0..merits.len()).collect();
    (0..FEW.min(all.len())).map(|_| {
        let mut order: Vec<usize> = (0..merits[0].len()).collect();
        dice.shuffle(&mut order);
        let mut left = all.clone();
        for merit in order {
            let best = left.iter().map(|&one| merits[one][merit]).max().expect("somebody stays");
            left.retain(|&one| merits[one][merit] == best);
        }
        let one = left[dice.below(left.len() as u64) as usize];
        all.retain(|&other| other != one);
        one
    }).collect()
}
