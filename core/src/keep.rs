//! Which saves at one place are worth keeping, judged by what they hold and how long their way was.
#![forbid(unsafe_code)]
use serde::{Deserialize, Serialize};

use crate::counts::{Held, Hoard};

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Visit {
    pub held: Held,
    /// Steps from the start
    pub length: u64,
}

impl Visit {
    /// Whether it makes other unnecessary: at least as much of everything, and more of something or a path no longer.
    /// But for the numbers worth moving on: a place tells how far on they are, and elsewhere the byte tells of something else.
    pub fn beats(&self, other: &Visit, hoard: &Hoard) -> bool {
        let both = || hoard.0.iter().zip(self.held.iter().zip(&other.held)).filter(|(entry, _)| !entry.is_number()).map(|(_, both)| both);
        both().all(|(mine, its)| mine >= its) && (self.length <= other.length || both().any(|(mine, its)| mine > its))
    }

    fn healthier(&self, other: &Visit, hoard: &Hoard) -> bool {
        self.beats(other, hoard) || !other.beats(self, hoard) && hoard.health(&self.held) > hoard.health(&other.held)
    }
}

/// A visit joining the others at its place: which of those it retires, or None if they keep it out.
/// Saves compete if one has every item of the other; the healthiest stays.
pub fn contest(hoard: &Hoard, visit: &Visit, others: &[&Visit]) -> Option<Vec<usize>> {
    if others.iter().any(|other| other.beats(visit, hoard)) {
        return None;
    }
    let rivals: Vec<usize> = (0..others.len())
        .filter(|&k| hoard.has_every_item_of(&visit.held, &others[k].held) || hoard.has_every_item_of(&others[k].held, &visit.held))
        .collect();
    rivals.iter().all(|&k| visit.healthier(others[k], hoard)).then_some(rivals)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::{Entry, Kind};

    #[test]
    fn how_far_on_a_number_is_makes_nobody_better() {
        let hoard = Hoard(vec![Entry { byte: 0, mask: 255, kind: Kind::Proven }, Entry { byte: 1, mask: 255, kind: Kind::Down }]);
        let visit = |held: [u8; 2], length| Visit { held: held.to_vec(), length };
        let beats = |one: Visit, other: Visit| one.beats(&other, &hoard);
        assert!(beats(visit([5, 0], 3), visit([5, 200], 900)) && !beats(visit([5, 200], 900), visit([5, 0], 3)));
        assert!(beats(visit([6, 0], 900), visit([5, 200], 3)) && !beats(visit([5, 200], 3), visit([6, 0], 900)));
    }
}
