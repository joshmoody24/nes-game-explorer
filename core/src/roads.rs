//! How far one room lies from another: as many tries as it costs to get there.
#![forbid(unsafe_code)]
use std::collections::BTreeSet;

use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
struct Exits {
    /// Begun in the room
    tries: u64,
    /// Of them, those that came to each other room
    came: FxHashMap<u32, u64>,
}

/// What came of tries, by the room where they began. Rooms by their numbers in World::rooms.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Roads(FxHashMap<u32, Exits>);

impl Roads {
    /// came: each room once.
    pub fn tried(&mut self, from: u32, came: impl IntoIterator<Item = u32>) {
        let exits = self.0.entry(from).or_default();
        exits.tries += 1;
        came.into_iter().filter(|&to| to != from).for_each(|to| *exits.came.entry(to).or_default() += 1);
    }

    /// Of a crowd: its own tries a passage, as if it had come through once before at what a passage cost everybody. So it takes a road that others found
    /// until its own tries tell that it isn't there for it: one room's number may stand for two places, or the others are stronger.
    fn length(&self, crowd: &Roads, from: u32, to: u32) -> u64 {
        let of = |roads: &Roads| roads.0.get(&from).map_or((0, 0), |exits| (exits.tries, exits.came.get(&to).copied().unwrap_or(0)));
        let ((tries, came), (its_tries, its_came)) = (of(self), of(crowd));
        (its_tries * came + tries).div_ceil(came * (its_came + 1))
    }

    /// How many tries a crowd is away from the nearest of these rooms, for the rooms with a way. self: everybody's, the crowd's among them.
    pub fn tries_to(&self, rooms: &[u32], crowd: &Roads) -> FxHashMap<u32, u64> {
        let mut before: FxHashMap<u32, Vec<u32>> = FxHashMap::default();
        self.0.iter().flat_map(|(from, exits)| exits.came.keys().map(move |to| (from, to))).for_each(|(&from, &to)| before.entry(to).or_default().push(from));
        let mut far = FxHashMap::default();
        let mut next: BTreeSet<(u64, u32)> = rooms.iter().map(|&room| (0, room)).collect();
        while let Some((tries, here)) = next.pop_first() {
            if far.contains_key(&here) {
                continue;
            }
            far.insert(here, tries);
            let open = before.get(&here).into_iter().flatten().filter(|from| !far.contains_key(from));
            next.extend(open.map(|&from| (tries + self.length(crowd, from, here), from)));
        }
        far
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn roads(tries: &[(u32, &[u32], usize)]) -> Roads {
        let mut roads = Roads::default();
        tries.iter().for_each(|&(from, came, times)| (0..times).for_each(|_| roads.tried(from, [&[from], came].concat())));
        roads
    }

    #[test]
    fn a_way_is_as_long_as_the_tries_it_costs() {
        let all = roads(&[(0, &[1], 1), (0, &[], 9), (0, &[2], 5), (1, &[3], 1), (2, &[1], 1)]);
        assert_eq!(all.tries_to(&[3], &Roads::default()), FxHashMap::from_iter([(3, 0), (1, 1), (2, 2), (0, 5)]), "three tries to 2 and two from there, not fifteen to 1");
        assert_eq!(all.tries_to(&[0, 2], &Roads::default()), FxHashMap::from_iter([(0, 0), (2, 0)]));
    }

    #[test]
    fn a_crowd_leaves_a_road_that_others_pass_and_it_never_does() {
        let others = [(0, &[1][..], 50), (0, &[], 50), (0, &[2], 1), (1, &[3], 1), (2, &[3], 1)];
        let far = |vain: usize, to: &[u32]| {
            let its = [(0, &[][..], vain), (0, to, 10)];
            roads(&[&others[..], &its].concat()).tries_to(&[3], &roads(&its))[&0]
        };
        assert_eq!([far(0, &[1]), far(90, &[1])], [3, 11], "it passes as the others do, or one time in ten");
        assert_eq!([far(90, &[]), far(90, &[2])], [106, 12], "no way for it, or by the road that hardly any other took");
    }
}
