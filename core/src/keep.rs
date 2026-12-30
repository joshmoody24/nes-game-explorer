//! Which saves at one place are worth keeping, judged by what they hold and how long their way was.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::sync::Arc;

use serde::{Deserialize, Deserializer, Serialize};

use crate::counts::{Held, Hoard, Kind, SURE};
use crate::shared::Shared;

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Visit {
    #[serde(deserialize_with = "read")]
    pub held: Arc<[u8]>,
    /// Steps from the start
    pub length: u64,
}

/// What a save holds that is to stay: many hold the very same.
pub fn shared(held: Held) -> Arc<[u8]> {
    static HELD: Shared<u8> = Shared::new();
    HELD.once(held)
}

fn read<'de, D: Deserializer<'de>>(from: D) -> Result<Arc<[u8]>, D::Error> {
    Held::deserialize(from).map(shared)
}

impl Visit {
    /// Whether it makes other unnecessary, as in Pareto dominance: at least as much of everything that surely counts, and more of it or a way no longer.
    pub fn replaces(&self, other: &Visit, hoard: &Hoard) -> bool {
        hoard.covers(&self.held, &other.held, SURE) && (self.length <= other.length || !hoard.covers(&other.held, &self.held, SURE))
    }
}

/// Of those at one place, oldest first, the one who plays there: who is oftenest ahead of another, number by number: in what stays, then in the amounts that matter,
/// for those are found again; of equals who came the shorter way.
pub fn foremost(there: &[&Visit], hoard: &Hoard) -> Option<usize> {
    let sorted = |k: usize| {
        let mut all: Vec<u8> = there.iter().map(|visit| visit.held[k]).collect();
        all.sort_unstable();
        (k, all)
    };
    let numbers = [&[Kind::Item, Kind::Won][..], &[Kind::Proven]].map(|kinds| kinds.iter().flat_map(|&kind| hoard.of(kind)).map(sorted).filter(|(_, all)| all.first() < all.last()).collect::<Vec<_>>());
    let ahead = |visit: &Visit| numbers.each_ref().map(|numbers| numbers.iter().map(|(k, all)| all.partition_point(|&held| held < visit.held[*k])).sum::<usize>());
    (0..there.len()).min_by_key(|&one| (Reverse(ahead(there[one])), there[one].length))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::Entry;

    #[test]
    fn how_far_on_a_number_is_makes_nobody_better() {
        let hoard = Hoard(vec![Entry { byte: 0, mask: 255, kind: Kind::Proven }, Entry { byte: 1, mask: 255, kind: Kind::Down }]);
        let visit = |held: [u8; 2], length| Visit { held: held.into(), length };
        let replaces = |one: Visit, other: Visit| one.replaces(&other, &hoard);
        assert!(replaces(visit([5, 0], 3), visit([5, 200], 900)) && !replaces(visit([5, 200], 900), visit([5, 0], 3)));
        assert!(replaces(visit([6, 0], 900), visit([5, 200], 3)) && !replaces(visit([5, 200], 3), visit([6, 0], 900)));
    }

    #[test]
    fn a_winner_stays_beside_who_has_more_shots_and_goes_first() {
        let hoard = Hoard([Kind::Proven, Kind::Won].into_iter().enumerate().map(|(byte, kind)| Entry { byte, mask: 255, kind }).collect());
        let (winner, strong) = (Visit { held: [1, 1].into(), length: 9 }, Visit { held: [9, 0].into(), length: 1 });
        assert!(!strong.replaces(&winner, &hoard) && !winner.replaces(&strong, &hoard));
        assert_eq!(foremost(&[&strong, &winner], &hoard), Some(1));
    }

    #[test]
    fn who_is_ahead_of_most_is_foremost_and_nobody_is_ahead_of_an_equal() {
        let hoard = Hoard([0, 1].map(|byte| Entry { byte, mask: 255, kind: Kind::Proven }).to_vec());
        let visits = [[0, 1], [0, 1], [1, 0]].map(|held| Visit { held: held.into(), length: 1 });
        assert_eq!(foremost(&visits.each_ref(), &hoard), Some(2));
    }
}
