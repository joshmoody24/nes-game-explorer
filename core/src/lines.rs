//! What she pressed: for each save the one it came from and the buttons since. A save's state follows from them.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BinaryHeap};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use anyhow::{ensure, Context, Result};
use rustc_hash::{FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};

use crate::packed::Packed;
use crate::play::{Rules, FRAMES_PER_STEP};
use crate::pool::{Player, Pool};

/// The later the save was made, the higher.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
pub struct Id(pub u64);

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Leg {
    /// Id(0): the run began here
    pub parent: Id,
    /// Since the parent, a position in the rules' presses for each step
    pub presses: Vec<u8>,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Lines {
    made: u64,
    legs: BTreeMap<Id, Leg>,
    /// The states the run began from
    begun: BTreeMap<Id, Packed>,
}

impl Lines {
    /// presses: what led to the state from the game's first moment of play, if anybody knows.
    pub fn begin(&mut self, presses: Vec<u8>, state: Packed) -> Id {
        let id = self.go_on(Id(0), presses);
        self.begun.insert(id, state);
        id
    }

    pub fn go_on(&mut self, parent: Id, presses: Vec<u8>) -> Id {
        self.made += 1;
        let id = Id(self.made);
        self.legs.insert(id, Leg { parent, presses });
        id
    }

    /// A forgotten save, by who still knows (diary.rs), those before it on its line first: one whose beginning nobody knows stays forgotten.
    pub fn recall(&mut self, id: Id, leg: Leg) {
        if self.legs.contains_key(&leg.parent) {
            self.legs.entry(id).or_insert(leg);
        }
    }

    /// Saves whose way is known.
    pub fn len(&self) -> usize {
        self.legs.len()
    }

    pub fn is_empty(&self) -> bool {
        self.legs.is_empty()
    }

    pub fn leg(&self, id: Id) -> Result<&Leg> {
        self.legs.get(&id).with_context(|| format!("no way to save {} is known", id.0))
    }

    /// The save that id's line began with, and all that was pressed until id, that one's own presses first.
    pub fn way(&self, id: Id) -> Result<(Id, Vec<u8>)> {
        let mut parts = vec![self.leg(id)?];
        let mut root = id;
        while parts[parts.len() - 1].parent != Id(0) {
            root = parts[parts.len() - 1].parent;
            parts.push(self.leg(root)?);
        }
        Ok((root, parts.into_iter().rev().flat_map(|leg| &leg.presses).copied().collect()))
    }

    pub fn begun(&self, root: Id) -> Option<&Packed> {
        self.begun.get(&root)
    }

    /// The saves the run began from.
    pub fn roots(&self) -> impl Iterator<Item = Id> + '_ {
        self.begun.keys().copied()
    }

    /// Forgets every save that isn't one of these, on the way to one, or one the run began from: from those the diary's dead can be played again.
    pub fn keep(&mut self, saves: impl IntoIterator<Item = Id>) {
        let mut kept: FxHashSet<Id> = self.roots().collect();
        for mut at in saves {
            while at != Id(0) && kept.insert(at) {
                at = self.legs[&at].parent;
            }
        }
        self.legs.retain(|id, _| kept.contains(id));
    }

    /// Plays every line again, each leg once, and tells the states of these saves.
    pub fn states(self: &Arc<Self>, pool: &Pool, rules: &Arc<Rules>, of: FxHashSet<Id>) -> Result<FxHashMap<Id, Packed>> {
        let mut next: FxHashMap<Id, Vec<Id>> = FxHashMap::default();
        let mut steps_after: FxHashMap<Id, usize> = FxHashMap::default();
        for (&id, leg) in self.legs.iter().rev() {
            next.entry(leg.parent).or_default().push(id);
            let after = steps_after.get(&id).copied().unwrap_or(0) + leg.presses.len();
            let most = steps_after.entry(leg.parent).or_default();
            *most = after.max(*most);
        }
        // Of saves from one try the later goes on from the earlier.
        next.values_mut().for_each(|ids| ids.sort_by_key(|id| &self.legs[id].presses));
        let mut open = Open { of, steps_after, ..Open::default() };
        self.begun.iter().for_each(|(&id, state)| open.reach(id, state.clone()));
        let open = Arc::new(Mutex::new(open));
        let (shared, lines, rules) = (open.clone(), self.clone(), rules.clone());
        pool.each(move |player| {
            let locked = || shared.lock().expect("a thread died");
            loop {
                let from = locked().next();
                match from {
                    Next::Way(from, state) => {
                        let ids = next.get(&from).map_or(&[][..], Vec::as_slice);
                        let states = lines.play(player, &rules, &state, ids);
                        let mut open = locked();
                        open.playing -= 1;
                        ids.iter().zip(states?).for_each(|(&id, state)| open.reach(id, state));
                    }
                    Next::Wait => std::thread::sleep(Duration::from_micros(100)),
                    Next::Done => return Ok(()),
                }
            }
        })?;
        let Open { of, told, .. } = Arc::into_inner(open).expect("what the threads were given is free once they told").into_inner().expect("a thread died");
        ensure!(told.len() == of.len(), "{} saves come from none that the run began from", of.len() - told.len());
        Ok(told)
    }

    /// The states of these saves, all from one, in the order of their presses.
    fn play(&self, player: &mut Player, rules: &Rules, from: &Packed, ids: &[Id]) -> Result<Vec<Packed>> {
        let from = player.packer.unpack(from)?;
        player.console.load(&from)?;
        let (mut pressed, mut state): (&[u8], _) = (&[], Vec::new());
        ids.iter().map(|id| {
            let presses = &self.legs[id].presses;
            let rest = match presses.strip_prefix(pressed) {
                Some(rest) => rest,
                None => {
                    player.console.load(&from)?;
                    presses
                }
            };
            rest.iter().for_each(|&press| player.console.hold(rules.presses[usize::from(press)], FRAMES_PER_STEP));
            pressed = presses;
            player.console.save(&mut state)?;
            player.packer.pack(&state)
        }).collect()
    }
}

/// How far the threads got that play the lines again.
#[derive(Default)]
struct Open {
    /// The saves whose states are wanted
    of: FxHashSet<Id>,
    told: FxHashMap<Id, Packed>,
    steps_after: FxHashMap<Id, usize>,
    /// Saves that others came from, the longest line first, or one thread ends up alone with it
    ways: BinaryHeap<(usize, Id)>,
    states: FxHashMap<Id, Packed>,
    /// Threads that may still open ways
    playing: usize,
}

enum Next {
    Way(Id, Packed),
    Wait,
    Done,
}

impl Open {
    fn reach(&mut self, id: Id, state: Packed) {
        if self.of.contains(&id) {
            self.told.insert(id, state.clone());
        }
        if let Some(&steps) = self.steps_after.get(&id) {
            self.ways.push((steps, id));
            self.states.insert(id, state);
        }
    }

    fn next(&mut self) -> Next {
        match self.ways.pop() {
            Some((_, id)) => {
                self.playing += 1;
                Next::Way(id, self.states.remove(&id).expect("reached with its state"))
            }
            None if self.playing > 0 => Next::Wait,
            None => Next::Done,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn who_is_on_the_way_to_a_living_save_stays_and_no_other() {
        let mut lines = Lines::default();
        let [one, other] = [1, 2].map(|press| lines.begin(vec![press], Packed::default()));
        let dead = lines.go_on(one, vec![3, 3]);
        let living = lines.go_on(dead, vec![4]);
        let gone = [lines.go_on(living, vec![5]), lines.go_on(dead, vec![6]), lines.go_on(other, vec![7])];
        let after_it = lines.go_on(gone[2], vec![8]);
        lines.keep([living]);
        assert_eq!(lines.way(living).unwrap(), (one, vec![1, 3, 3, 4]));
        assert_eq!(lines.way(dead).unwrap(), (one, vec![1, 3, 3]));
        assert!(gone.iter().all(|&id| lines.leg(id).is_err()) && lines.leg(after_it).is_err());
        assert_eq!((lines.roots().collect::<Vec<_>>(), lines.way(other).unwrap()), (vec![one, other], (other, vec![2])));
        lines.recall(gone[1], Leg { parent: dead, presses: vec![6] });
        lines.recall(after_it, Leg { parent: gone[2], presses: vec![8] });
        assert_eq!(lines.way(gone[1]).unwrap(), (one, vec![1, 3, 3, 6]));
        assert!(lines.leg(after_it).is_err(), "nobody told of who it came from");
        assert!(lines.go_on(living, Vec::new()) > *gone.iter().max().unwrap(), "no id is given twice");
    }
}
