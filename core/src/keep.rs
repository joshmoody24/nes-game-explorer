//! Which saves at one place are worth keeping, judged by what they hold and how long their way was.
#![forbid(unsafe_code)]
use serde::{Deserialize, Serialize};

use crate::counts::{Held, Hoard};
use crate::dreams::Level;

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Visit {
    pub held: Held,
    /// Of each boss of the room
    pub left: Vec<Level>,
    /// Steps from the start
    pub length: u64,
}

impl Visit {
    /// Whether it makes other unnecessary: as much left of each boss, at least as much of everything, and more of something or a path no longer.
    pub fn beats(&self, other: &Visit) -> bool {
        self.left == other.left && self.held.iter().zip(&other.held).all(|(mine, its)| mine >= its) && (self.held != other.held || self.length <= other.length)
    }

    pub fn healthier(&self, other: &Visit, hoard: &Hoard) -> bool {
        self.beats(other) || !other.beats(self) && hoard.health(&self.held) > hoard.health(&other.held)
    }
}

/// A visit joining the others at its place: which of those it retires, or None if they keep it out.
/// Saves compete if one has every item of the other; the healthiest stays, and beside it the healthiest of those with an unsure change it lacks:
/// who opened a door for good spent her shots on it.
pub fn contest(hoard: &Hoard, visit: &Visit, others: &[&Visit]) -> Option<Vec<usize>> {
    if others.iter().any(|other| other.beats(visit)) {
        return None;
    }
    let rivals: Vec<usize> = (0..others.len())
        .filter(|&k| hoard.has_every_item_of(&visit.held, &others[k].held) || hoard.has_every_item_of(&others[k].held, &visit.held))
        .collect();
    // Among equals one it beats: else the shorter way to the same things is kept out by a third as healthy.
    let healthiest = |among: &[usize]| among.iter().copied().max_by_key(|&k| (hoard.health(&others[k].held), visit.beats(others[k])));
    let wins = |among: &[usize]| healthiest(among).is_none_or(|k| visit.healthier(others[k], hoard));
    let first = if wins(&rivals) { None } else { healthiest(&rivals) };
    let best = first.map_or(visit, |k| others[k]);
    let openers: Vec<usize> = rivals.iter().copied().filter(|&k| Some(k) != first && hoard.has_more_unsure(&others[k].held, &best.held)).collect();
    let beaten = |k: &usize| visit.beats(others[*k]);
    match first {
        None => {
            let second = healthiest(&openers);
            Some(rivals.into_iter().filter(|&k| Some(k) != second).collect())
        }
        Some(_) if hoard.has_more_unsure(&visit.held, &best.held) && wins(&openers) => Some(rivals.into_iter().filter(|k| openers.contains(k) || beaten(k)).collect()),
        Some(_) => None,
    }
}
