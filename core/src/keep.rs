//! Which saves at one place are worth keeping, judged by what they hold and how long their way was.
#![forbid(unsafe_code)]
use serde::{Deserialize, Serialize};

use crate::counts::{Held, Hoard, SURE};

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Visit {
    pub held: Held,
    /// Steps from the start
    pub length: u64,
}

impl Visit {
    /// Whether it makes other unnecessary: at least as much of everything that surely counts, and more of it or a way no longer.
    pub fn replaces(&self, other: &Visit, hoard: &Hoard) -> bool {
        hoard.covers(&self.held, &other.held, SURE) && (self.length <= other.length || !hoard.covers(&other.held, &self.held, SURE))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::{Entry, Kind};

    #[test]
    fn how_far_on_a_number_is_makes_nobody_better() {
        let hoard = Hoard(vec![Entry { byte: 0, mask: 255, kind: Kind::Proven }, Entry { byte: 1, mask: 255, kind: Kind::Down }]);
        let visit = |held: [u8; 2], length| Visit { held: held.to_vec(), length };
        let replaces = |one: Visit, other: Visit| one.replaces(&other, &hoard);
        assert!(replaces(visit([5, 0], 3), visit([5, 200], 900)) && !replaces(visit([5, 200], 900), visit([5, 0], 3)));
        assert!(replaces(visit([6, 0], 900), visit([5, 200], 3)) && !replaces(visit([5, 200], 3), visit([6, 0], 900)));
    }
}
