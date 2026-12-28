//! The saves worth keeping, by place. Some are awake: any try may begin from them. The others sleep: only a goal knows what they are worth, and wakes them.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::ops::Bound::{Excluded, Unbounded};
use std::sync::Arc;

use anyhow::{ensure, Result};
use rustc_hash::{FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};

use crate::counts::{Entry, Held, Hoard, Kind};
use crate::dreams::{furthest, outdated, Boss, Level};
use crate::keep::{contest, Visit};
use crate::lines::Id;
use crate::packed::{in_order, Packed};
use crate::place::{Place, Point};
use crate::play::Find;

const SLACK: usize = 16; // the archive may pass its budget by a 16th, so that many new saves pay for a sort of all
const SPARED: usize = 16; // a 16th of the budget is for the saves furthest along with a boss

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Save {
    pub place: Place,
    pub visit: Visit,
    /// Id(0): none, the run began here
    #[serde(skip)] // these follow from its line (World::give_back)
    pub parent: Id,
    pub position: Point,
    #[serde(skip)]
    pub look: i64,
    pub style: Vec<i16>,
    /// Frames the run had played when it was found
    pub at: u64,
    pub tries: u64,
    /// Of them, how many up to the last came to nothing: no other spot, no boss's health moved, no save kept. Her buttons may do nothing there any more
    #[serde(default)] // what a file from before doesn't tell counts as none
    pub stayed: u64,
    /// Saves its tries found
    pub found: u64,
    /// The save that made its ground new: the first at its place, or a later one that first brought an item it holds to its room
    pub ground: Id,
    /// The room its line was in last before; None: in no other, or it is of a file that didn't note it, or of a run begun from one's saves
    #[serde(default)]
    pub before: Option<Point>,
    /// None: its line began in its room
    pub came_in: Option<Entrance>,
    #[serde(skip)]
    pub state: Packed,
}

/// How a save's line came into its room.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Entrance {
    /// The first of the line in the room: its buttons led in
    pub by: Id,
    /// Before those buttons
    pub position: Point,
    #[serde(skip)]
    pub state: Packed,
}

impl Save {
    /// As it was found: the rest is the world's and the archive's to say.
    pub fn new(parent: Id, place: Place, find: Find<Packed>, style: Vec<i16>) -> Self {
        let Find { held, length, position, before, look, state } = find;
        Save { place, visit: Visit { held, length }, parent, position, look, style, at: 0, tries: 0, stayed: 0, found: 0, ground: Id(0), before, came_in: None, state }
    }

    /// How many of the turns that fall to her she takes: one try that comes to anything, and it's all of them again.
    pub fn takes(&self) -> f64 {
        1.0 / (1 + self.stayed) as f64
    }

    fn boss(&self) -> Option<Level> {
        match self.place {
            Place::Scroll { health, .. } => health,
            Place::Beaten | Place::Lost => None,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
struct Spot {
    first: Id,
    /// Oldest first, as those asleep
    #[serde(skip)] // these follow from where the saves stand (Archive::give_places)
    live: Vec<Id>,
    #[serde(skip)]
    asleep: Vec<Id>,
    /// Given up for room, not beaten: finding the same again is no news
    pruned: Vec<(Id, Visit)>,
}

fn insert(ids: &mut Vec<Id>, id: Id) {
    ids.insert(ids.partition_point(|&other| other < id), id);
}

impl Spot {
    fn found_by(first: Id) -> Self {
        Spot { first, live: Vec::new(), asleep: Vec::new(), pruned: Vec::new() }
    }

    fn turns_away(&self, visit: &Visit) -> bool {
        self.pruned.iter().any(|(_, old)| old.beats(visit))
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Archive {
    pub hoard: Hoard,
    budget: usize,
    /// Shared with its copies: only a save that changes is made twice
    saves: BTreeMap<Id, Arc<Save>>,
    /// Who isn't among the saves, though nobody at her place holds as much of all that counts
    sleepers: BTreeMap<Id, Arc<Save>>,
    #[serde(serialize_with = "in_order")]
    spots: FxHashMap<Place, Spot>,
    /// The first save to hold an item in a room
    #[serde(serialize_with = "in_order")]
    brought: FxHashMap<(u32, u8, u8, Point), Id>,
    /// Frames of the tries begun in each room
    #[serde(serialize_with = "in_order")]
    pub played: FxHashMap<Point, u64>,
}

impl Archive {
    pub fn new(budget: usize) -> Self {
        Archive { hoard: Hoard::default(), budget, saves: BTreeMap::new(), sleepers: BTreeMap::new(), spots: FxHashMap::default(), brought: FxHashMap::default(), played: FxHashMap::default() }
    }

    pub fn give_room(&mut self, budget: usize) -> Result<()> {
        ensure!(budget >= self.budget, "a run that may hold {} saves can be given room for more, not told to keep {budget}", self.budget);
        self.budget = budget;
        Ok(())
    }

    /// The awake.
    pub fn len(&self) -> usize {
        self.saves.len()
    }

    pub fn asleep(&self) -> usize {
        self.sleepers.len()
    }

    pub fn is_empty(&self) -> bool {
        self.saves.is_empty()
    }

    pub fn get(&self, id: Id) -> Option<&Save> {
        self.saves.get(&id).map(Arc::as_ref)
    }

    /// The live saves, oldest first: those awake.
    pub fn saves(&self) -> impl Iterator<Item = (Id, &Save)> {
        self.saves.iter().map(|(&id, save)| (id, &**save))
    }

    pub fn with_sleepers(&self) -> impl Iterator<Item = (Id, &Save)> {
        self.saves().chain(self.sleepers.iter().map(|(&id, save)| (id, &**save)))
    }

    pub fn newest(&self) -> Id {
        [&self.saves, &self.sleepers].into_iter().filter_map(|saves| Some(*saves.last_key_value()?.0)).max().unwrap_or(Id(0))
    }

    /// The saves made after this one, awake or asleep.
    pub fn since(&self, id: Id) -> impl Iterator<Item = Id> + '_ {
        [&self.saves, &self.sleepers].into_iter().flat_map(move |saves| saves.range((Excluded(id), Unbounded)).map(|(&id, _)| id))
    }

    pub fn all_mut(&mut self) -> impl Iterator<Item = (Id, &mut Save)> {
        self.saves.iter_mut().chain(&mut self.sleepers).map(|(&id, save)| (id, Arc::make_mut(save)))
    }

    /// To an archive read from a file.
    pub fn give_places(&mut self) {
        for (saves, awake) in [(&self.saves, true), (&self.sleepers, false)] {
            for (&id, save) in saves {
                let spot = self.spots.get_mut(&save.place).expect("a save's place is known");
                if awake { spot.live.push(id) } else { spot.asleep.push(id) }
            }
        }
    }

    /// Awake or asleep.
    pub fn find(&self, id: Id) -> Option<&Save> {
        self.saves.get(&id).or_else(|| self.sleepers.get(&id)).map(Arc::as_ref)
    }

    /// How many live saves share a place.
    pub fn crowd(&self, place: &Place) -> usize {
        self.spots.get(place).map_or(0, |spot| spot.live.len())
    }

    pub fn places(&self) -> usize {
        self.spots.len()
    }

    /// Those told apart from another only by how low a boss there is.
    pub fn split_by_bosses(&self) -> usize {
        self.spots.keys().filter(|&&place| place != place.without_health()).count()
    }

    /// For tests: every visit a find at a place must better; empty: nobody was there.
    pub fn visits(&self, place: &Place) -> Vec<Visit> {
        let Some(spot) = self.spots.get(place) else { return Vec::new() };
        spot.live.iter().map(|id| self.saves[id].visit.clone()).chain(spot.pruned.iter().map(|(_, visit)| visit.clone())).collect()
    }

    /// Whether offer would keep such a save, awake or asleep.
    pub fn wants(&self, place: &Place, visit: &Visit) -> bool {
        self.spots.get(place).is_none_or(|spot| !spot.turns_away(visit) && (!self.is_covered(spot, visit) || self.retired_by(spot, visit).is_some()))
    }

    fn is_covered(&self, spot: &Spot, visit: &Visit) -> bool {
        spot.live.iter().chain(&spot.asleep).filter_map(|&id| self.find(id)).any(|other| self.hoard.covers(&other.visit.held, &visit.held))
    }

    /// Whom visit drives from a place, None if one there keeps it out.
    fn retired_by(&self, spot: &Spot, visit: &Visit) -> Option<Vec<Id>> {
        let others: Vec<&Visit> = spot.live.iter().map(|old| &self.saves[old].visit).collect();
        Some(contest(&self.hoard, visit, &others)?.into_iter().map(|k| spot.live[k]).collect())
    }

    /// Keeps a save unless one at its place makes it unnecessary, and says whether it is awake. save's tries, found and ground are the archive's to say.
    pub fn offer(&mut self, id: Id, mut save: Save) -> bool {
        let spot = self.spots.entry(save.place).or_insert_with(|| Spot::found_by(id));
        if spot.turns_away(&save.visit) {
            return false;
        }
        let first = spot.first;
        let Some(retired) = self.join(id, &save) else {
            self.lay_down(id, Arc::new(Save { tries: 0, found: 0, ground: first, ..save }));
            return false;
        };
        // The place's tries go on being counted, but with new items its old ground is worth trying anew.
        let same_items = |old: &&Arc<Save>| self.hoard.of(Kind::Item).all(|k| old.visit.held[k] == save.visit.held[k]);
        (save.tries, save.found) = retired.values().find(same_items).map_or((0, 0), |old| (old.tries, old.found));
        save.ground = first.max(self.first_with(&save, id));
        if let Some(parent) = self.saves.get_mut(&save.parent) {
            Arc::make_mut(parent).found += 1;
        }
        self.wake(id, Arc::new(save), retired);
        true
    }

    fn wake(&mut self, id: Id, save: Arc<Save>, retired: BTreeMap<Id, Arc<Save>>) {
        self.drop_covered(&save);
        self.saves.insert(id, save);
        retired.into_iter().for_each(|(id, old)| self.lay_down(id, old));
    }

    /// Lets a save sleep that the awake at its place keep out.
    fn lay_down(&mut self, id: Id, save: Arc<Save>) {
        if !self.is_covered(&self.spots[&save.place], &save.visit) {
            self.drop_covered(&save);
            insert(&mut self.spots.get_mut(&save.place).expect("its place was entered").asleep, id);
            self.sleepers.insert(id, save);
        }
    }

    /// The sleepers at save's place who hold nothing more than it go.
    fn drop_covered(&mut self, save: &Save) {
        let spot = self.spots.get_mut(&save.place).expect("its place was entered");
        let covered = |id: &mut Id| self.hoard.covers(&save.visit.held, &self.sleepers[id].visit.held);
        let gone: Vec<Id> = spot.asleep.extract_if(.., covered).collect();
        gone.iter().for_each(|id| { self.sleepers.remove(id); });
    }

    /// The saves that save drives from its place, None if they keep it out.
    fn join(&mut self, id: Id, save: &Save) -> Option<BTreeMap<Id, Arc<Save>>> {
        let retired = self.retired_by(&self.spots[&save.place], &save.visit)?;
        let spot = self.spots.get_mut(&save.place).expect("its place was entered");
        spot.live.retain(|old| !retired.contains(old));
        insert(&mut spot.live, id);
        spot.pruned.retain(|(_, old)| !save.visit.beats(old));
        Some(retired.into_iter().filter_map(|old| Some((old, self.saves.remove(&old)?))).collect())
    }

    /// The latest of the saves that first brought one of save's items to its room; an item not known there came with since.
    fn first_with(&mut self, save: &Save, since: Id) -> Id {
        let Some(room) = save.place.room() else { return since };
        let items = self.hoard.0.iter().zip(&save.visit.held).filter(|(entry, held)| entry.kind == Kind::Item && **held > 0);
        items.map(|(entry, &held)| *self.brought.entry((entry.byte, entry.mask, held, room)).or_insert(since)).max().unwrap_or(Id(0))
    }

    /// A try from start ended.
    /// room: the start's, which may be gone by now. stayed: it came to nothing, not even to another spot.
    pub fn tried(&mut self, start: Id, room: Option<Point>, frames: u64, stayed: bool) {
        if let Some(save) = self.saves.get_mut(&start).or_else(|| self.sleepers.get_mut(&start)) {
            let save = Arc::make_mut(save);
            save.tries += 1;
            save.stayed = if stayed { save.stayed + 1 } else { 0 };
        }
        if let Some(room) = room {
            *self.played.entry(room).or_default() += frames;
        }
    }

    /// Gives up the least productive saves past the budget, the oldest first among equals. playing: a start whose finds are still to come.
    pub fn trim(&mut self, bosses: &[Boss], playing: Id) {
        self.trim_sleepers();
        if self.saves.len() <= self.budget + self.budget / SLACK {
            return;
        }
        let worth = |save: &Save| save.takes() * (1 + save.found) as f64 / (1 + save.tries) as f64;
        let mut worths: Vec<(f64, Id, &Save)> = self.saves.iter().map(|(&id, save)| (worth(save), id, &**save)).collect();
        worths.sort_unstable_by(|a, b| (b.0, b.1).partial_cmp(&(a.0, a.1)).expect("counts are numbers"));
        let ranked: Vec<(Id, &Save)> = worths.into_iter().map(|(_, id, save)| (id, save)).collect();
        let mut spared = self.furthest(&ranked, bosses);
        spared.insert(playing);
        let room = self.budget.saturating_sub(spared.len());
        let given_up: Vec<Id> = ranked.into_iter().map(|(id, _)| id).filter(|id| !spared.contains(id)).skip(room).collect();
        given_up.into_iter().for_each(|id| self.prune(id));
    }

    /// The sleepers have what room the awake leave them.
    fn trim_sleepers(&mut self) {
        let all = self.saves.len() + self.sleepers.len();
        if all <= self.budget + self.budget / SLACK {
            return;
        }
        let too_many = all - self.budget;
        let gone: Vec<Id> = if too_many >= self.sleepers.len() { self.sleepers.keys().copied().collect() } else { self.least_needed_sleepers(too_many) };
        for id in gone {
            let place = self.sleepers.remove(&id).expect("a sleeper").place;
            self.spots.get_mut(&place).expect("a save's place is known").asleep.retain(|&asleep| asleep != id);
        }
    }

    /// First those who hold no more than another in their room, then the oldest.
    fn least_needed_sleepers(&self, count: usize) -> Vec<Id> {
        let mut best: FxHashMap<Option<Point>, Vec<(Id, &Visit)>> = FxHashMap::default();
        for (id, save) in self.with_sleepers() {
            let best = best.entry(save.place.room()).or_default();
            let covers = |one: &Visit, other: &Visit| self.hoard.covers(&one.held, &other.held);
            if !best.iter().any(|(_, other)| covers(other, &save.visit)) {
                best.retain(|(_, other)| !covers(&save.visit, other));
                best.push((id, &save.visit));
            }
        }
        let best: FxHashSet<Id> = best.into_values().flatten().map(|(id, _)| id).collect();
        let mut ranked: Vec<Id> = self.sleepers.keys().copied().collect();
        ranked.sort_by_key(|id| (best.contains(id), *id));
        ranked.truncate(count);
        ranked
    }

    fn furthest(&self, ranked: &[(Id, &Save)], bosses: &[Boss]) -> FxHashSet<Id> {
        let with_room = |(k, (_, save)): (usize, &(Id, &Save))| save.place.room().map(|room| (k, room, save.boss()));
        let saves: Vec<_> = ranked.iter().enumerate().filter_map(with_room).collect();
        let won = |boss: &Boss| {
            let is_left = |entry: &Entry| boss.signs.iter().any(|&(byte, _, now)| byte == entry.byte as usize && entry.mask & now != 0);
            let left: Vec<usize> = self.hoard.of(Kind::Item).filter(|&k| is_left(&self.hoard.0[k])).collect();
            move |k: usize| left.iter().any(|&entry| ranked[k].1.visit.held[entry] > 0)
        };
        furthest(bosses, &saves, won, self.budget / SPARED).into_iter().map(|k| ranked[k].0).collect()
    }

    fn prune(&mut self, id: Id) {
        let Some(save) = self.saves.remove(&id) else { return };
        let spot = self.spots.get_mut(&save.place).expect("a save's place is known");
        spot.live.retain(|&live| live != id);
        spot.pruned.push((id, Arc::unwrap_or_clone(save).visit));
    }

    /// These go as if they had never been: where nobody awake is left, and nobody was given up for room, the place is new again, and who slept there competes for it.
    pub fn lose(&mut self, gone: &[Id]) {
        for id in gone {
            let Some(save) = self.saves.remove(id).or_else(|| self.sleepers.remove(id)) else { continue };
            let spot = self.spots.get_mut(&save.place).expect("a save's place is known");
            spot.live.retain(|live| live != id);
            spot.asleep.retain(|asleep| asleep != id);
        }
        self.spots.retain(|_, spot| !spot.live.is_empty() || !spot.pruned.is_empty());
        let homeless: Vec<(Id, Arc<Save>)> = self.sleepers.extract_if(.., |_, save| !self.spots.contains_key(&save.place)).collect();
        homeless.into_iter().for_each(|(id, save)| self.settle(id, save));
    }

    /// Finds a save a place anew, awake if it can be.
    fn settle(&mut self, id: Id, save: Arc<Save>) {
        self.spots.entry(save.place).or_insert_with(|| Spot::found_by(id));
        match self.join(id, &save) {
            Some(retired) => self.wake(id, save, retired),
            None => self.lay_down(id, save),
        }
    }

    /// The saves kept by the health of a boss nobody names any more stand at the plain place again, and compete there, oldest first.
    pub fn forget_bosses(&mut self, bosses: &[Boss]) {
        let forgotten = |place: &Place| matches!(place, Place::Scroll { room, health, .. } if outdated(bosses, *room, *health));
        self.spots.retain(|place, _| !forgotten(place));
        let homeless: Vec<(Id, Arc<Save>)> = self.saves.extract_if(.., |_, save| forgotten(&save.place)).collect();
        let homeless_sleepers: Vec<(Id, Arc<Save>)> = self.sleepers.extract_if(.., |_, save| forgotten(&save.place)).collect();
        for (id, mut save) in homeless {
            Arc::make_mut(&mut save).place = save.place.without_health();
            self.settle(id, save);
        }
        for (id, mut save) in homeless_sleepers {
            Arc::make_mut(&mut save).place = save.place.without_health();
            // Nobody awake left there: the place is new again, and a sleeper mustn't make it old.
            if self.spots.contains_key(&save.place) {
                self.lay_down(id, save);
            }
        }
    }

    /// Every save the archive compares others with, by id: live, asleep and pruned.
    pub fn compared(&self) -> BTreeMap<Id, &Visit> {
        let pruned = self.spots.values().flat_map(|spot| &spot.pruned).map(|(id, visit)| (*id, visit));
        self.with_sleepers().map(|(id, save)| (id, &save.visit)).chain(pruned).collect()
    }

    /// From now on hoard is what counts. held: what each of the compared holds of it, in their order. They compete anew at each place, oldest first.
    pub fn rehoard(&mut self, hoard: Hoard, held: Vec<Held>) {
        let mut held: FxHashMap<Id, Held> = self.compared().into_keys().zip(held).collect();
        self.hoard = hoard;
        for spot in self.spots.values_mut() {
            spot.live.clear();
            spot.asleep.clear();
            spot.pruned.iter_mut().for_each(|(id, visit)| visit.held = held.remove(id).expect("told of every save"));
        }
        let sleepers = std::mem::take(&mut self.sleepers);
        for (id, mut save) in std::mem::take(&mut self.saves) {
            Arc::make_mut(&mut save).visit.held = held.remove(&id).expect("told of every save");
            match self.join(id, &save) {
                Some(retired) => {
                    // An item listed only now makes no ground young where its holder already stood.
                    Arc::make_mut(&mut save).ground = save.ground.max(self.first_with(&save, save.ground));
                    self.wake(id, save, retired);
                }
                None => self.lay_down(id, save),
            }
        }
        for (id, mut save) in sleepers {
            Arc::make_mut(&mut save).visit.held = held.remove(&id).expect("told of every save");
            self.lay_down(id, save);
        }
    }
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;

    use super::*;

    const KINDS: [Kind; 5] = [Kind::Item, Kind::Item, Kind::Unsure, Kind::Supply, Kind::Proven];

    fn hoard(from: usize) -> Hoard {
        Hoard((0..5).map(|byte| Entry { byte: byte as u32, mask: 255, kind: KINDS[(from + byte) % 5] }).collect())
    }

    impl Archive {
        fn without_sleepers(mut self) -> Self {
            self.sleepers.clear();
            self.spots.values_mut().for_each(|spot| spot.asleep.clear());
            self
        }
    }

    fn at(cell: i64, held: [u8; 5]) -> Save {
        let place = Place::Scroll { room: [cell / 10, 0], cell: [cell, 0], health: None };
        Save { place, visit: Visit { held: held.to_vec(), length: 1 }, parent: Id(0), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, stayed: 0, found: 0, ground: Id(0), before: None, came_in: None, state: Packed::default() }
    }

    #[test]
    fn a_copy_stays_as_it_was_and_holds_no_save_twice_that_did_not_change() {
        let mut archive = Archive::new(9);
        archive.rehoard(hoard(0), Vec::new());
        [1, 2].iter().for_each(|&id| assert!(archive.offer(Id(id), at(id as i64, [1, 0, 0, 0, 0]))));
        let copy = archive.clone();
        archive.tried(Id(1), None, 0, false);
        assert_eq!([&archive, &copy].map(|archive| archive.find(Id(1)).unwrap().tries), [1, 0]);
        assert!(std::ptr::eq(archive.find(Id(2)).unwrap(), copy.find(Id(2)).unwrap()));
    }

    #[test]
    fn one_try_that_leaves_her_spot_brings_all_her_turns_back() {
        let mut archive = Archive::new(9);
        archive.rehoard(hoard(0), Vec::new());
        archive.offer(Id(1), at(1, [1, 0, 0, 0, 0]));
        let mut left = |tries: &[bool]| {
            tries.iter().for_each(|&stayed| archive.tried(Id(1), None, 0, stayed));
            archive.find(Id(1)).unwrap().takes()
        };
        assert_eq!([left(&[]), left(&[false; 5]), left(&[true]), left(&[true; 3]), left(&[false]), left(&[true]), left(&[true; 4998])], [1.0, 1.0, 0.5, 0.2, 1.0, 0.5, 0.0002]);
        archive.saves.remove(&Id(1)).into_iter().for_each(|save| { archive.sleepers.insert(Id(1), save); });
        archive.tried(Id(1), None, 0, false);
        assert_eq!(archive.find(Id(1)).unwrap().stayed, 0, "asleep too");
    }

    #[test]
    fn who_takes_anothers_place_takes_over_her_tries_but_not_that_they_stayed() {
        let mut archive = Archive::new(9);
        archive.rehoard(hoard(0), Vec::new());
        archive.offer(Id(1), at(1, [1, 0, 0, 0, 0]));
        (0..7).for_each(|_| archive.tried(Id(1), None, 0, true));
        archive.offer(Id(2), Save { stayed: 1, ..at(1, [1, 0, 0, 0, 9]) });
        assert_eq!(archive.saves().map(|(id, save)| (id.0, save.tries, save.stayed)).collect::<Vec<_>>(), [(2, 7, 1)]);
        assert!(!archive.offer(Id(3), Save { stayed: 1, tries: 4, found: 2, ground: Id(9), ..at(1, [0, 0, 0, 0, 10]) }));
        assert_eq!(archive.find(Id(3)).map(|save| (save.stayed, save.tries, save.found, save.ground)), Some((1, 0, 0, Id(1))), "who sleeps at once keeps only that of what is known of her");
    }

    #[test]
    fn past_the_budget_sleepers_go_first_who_hold_no_more_than_another_in_their_room() {
        let mut archive = Archive::new(4);
        archive.rehoard(hoard(0), Vec::new());
        (1..).zip([at(1, [1, 0, 0, 0, 0]), at(2, [0, 0, 0, 0, 1])]).for_each(|(id, save)| { archive.offer(Id(id), save); });
        let sleepers = [at(3, [0, 0, 0, 0, 5]), at(1, [0, 0, 0, 0, 1]), at(12, [0, 0, 0, 0, 1]), at(2, [0, 0, 0, 0, 3])];
        (3..).zip(sleepers).for_each(|(id, save)| { archive.spots.entry(save.place).or_insert_with(|| Spot::found_by(Id(id))).asleep.push(Id(id)); archive.sleepers.insert(Id(id), save.into()); });
        archive.trim(&[], Id(0));
        assert_eq!(archive.with_sleepers().map(|(id, _)| id.0).collect::<Vec<_>>(), [1, 2, 3, 5], "4 and 6 hold no more than 3");
        assert!(archive.spots.values().flat_map(|spot| &spot.asleep).all(|id| archive.sleepers.contains_key(id)));
        archive.trim(&[], Id(0));
        assert_eq!(archive.sleepers.len(), 2, "within the budget all stay");
    }

    #[test]
    fn past_the_budget_the_first_who_won_what_a_boss_leaves_stays_however_worn() {
        let mut archive = Archive::new(2 * SPARED);
        archive.rehoard(hoard(0), Vec::new());
        let boss = Boss { room: [0, 0], health: crate::dreams::Move::down(7), death: vec![(0, 0, 1), (1, 1, 0), (1, 2, 2)], signs: vec![(0, 0, 1), (1, 1, 0)] };
        let worn = [(50, [1, 0, 0, 0, 0]), (60, [1, 0, 0, 0, 0]), (40, [0, 1, 0, 0, 0])];
        let fresh = std::iter::repeat_n((0, [0; 5]), 3 * SPARED);
        for (cell, (tries, held)) in (0..).zip(worn.into_iter().chain(fresh)) {
            let id = Id(cell as u64 + 1);
            archive.offer(id, at(cell, held));
            (0..tries).for_each(|_| archive.tried(id, None, 0, false));
        }
        archive.trim(&[boss], Id(0));
        let left: Vec<u64> = archive.saves().map(|(id, _)| id.0).filter(|&id| id <= 3).collect();
        assert_eq!((left, archive.len()), (vec![1], 2 * SPARED - 1), "one is spared for a boss of a 16th of 32; the one in play has a place kept");
    }

    #[test]
    fn past_the_budget_who_found_much_a_try_stays_and_half_as_worthy_if_she_lets_half_her_turns_pass() {
        let mut archive = Archive::new(20);
        archive.rehoard(hoard(0), Vec::new());
        let [once_stayed, fruitful, worn, lost] = [(1, 1, 0), (19, 0, 8), (30, 0, 0), (6, 6, 0)];
        for (id, (tries, stayed, found)) in (1..).zip([lost, worn, fruitful, once_stayed].iter().flat_map(|&save| [save; 10])) {
            archive.offer(Id(id), Save { stayed, ..at(id as i64, [0; 5]) });
            let save = Arc::make_mut(archive.saves.get_mut(&Id(id)).unwrap());
            (save.tries, save.found) = (tries, found);
        }
        archive.trim(&[], Id(0));
        assert!(archive.saves().count() > 15 && archive.saves().all(|(id, _)| id.0 > 20));
    }

    #[test]
    fn who_is_lost_turns_nobody_away() {
        let mut archive = Archive::new(9);
        archive.rehoard(hoard(0), Vec::new());
        let [alone, pruned, kept_out] = [at(1, [1, 0, 0, 0, 0]), at(2, [0, 0, 0, 0, 1]), at(3, [0, 0, 0, 0, 1])];
        let stronger = Save { visit: Visit { held: vec![1, 0, 0, 0, 0], length: 1 }, ..kept_out.clone() };
        (1..).zip([&alone, &pruned, &kept_out, &stronger]).for_each(|(id, save)| { archive.offer(Id(id), save.clone()); });
        archive.prune(Id(2));
        let ids = |archive: &Archive| [archive.saves.keys(), archive.sleepers.keys()].map(|ids| ids.map(|id| id.0).collect::<Vec<_>>());
        assert_eq!(ids(&archive), [vec![1, 4], vec![3]]);
        let mut without_a_sleeper = archive.clone();
        without_a_sleeper.lose(&[Id(3)]);
        assert_eq!((ids(&without_a_sleeper), without_a_sleeper.places()), ([vec![1, 4], Vec::new()], 3));
        assert!(without_a_sleeper.spots.values().all(|spot| spot.asleep.is_empty()));
        archive.lose(&[Id(1), Id(4), Id(9)]);
        assert_eq!((ids(&archive), archive.places()), ([vec![3], Vec::new()], 2), "nothing keeps her out any more");
        assert_eq!((archive.spots[&kept_out.place].first, archive.crowd(&kept_out.place)), (Id(3), 1));
        assert!(!archive.offer(Id(5), pruned) && archive.offer(Id(6), alone) && !archive.offer(Id(7), kept_out));
    }

    proptest! {
        #![proptest_config(ProptestConfig::with_cases(2000))]
        /// So free play goes as if nobody slept.
        #[test]
        fn who_sleeps_changes_nothing_for_the_awake(finds in proptest::collection::vec((0..3i64, proptest::collection::vec(0..4u8, 5), 0..6u64, 0..4u8, 0..12u8), 1..80), budget in 2..40usize) {
            let mut with = Archive::new(budget);
            with.rehoard(hoard(0), Vec::new());
            let mut without = with.clone();
            for (k, (cell, held, length, health, then)) in finds.into_iter().enumerate() {
                let place = Place::Scroll { room: [cell / 2, 0], cell: [cell, 0], health: (health > 0).then_some((crate::dreams::Move::down(7), health)) };
                let save = Save { place, visit: Visit { held, length }, parent: Id(k as u64 / 2), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 9, stayed: 0, found: 9, ground: Id(0), before: None, came_in: None, state: Packed::default() };
                let step = |archive: &mut Archive| {
                    let kept = archive.offer(Id(k as u64 + 1), save.clone());
                    archive.tried(Id(k as u64 / 3 + 1), Some([0, 0]), 100, false);
                    archive.trim(&[], Id(0));
                    match then {
                        0 => archive.forget_bosses(&[]),
                        1 => {
                            let held = archive.compared().values().map(|visit| visit.held.clone()).collect();
                            archive.rehoard(hoard(k), held);
                        }
                        _ => {}
                    }
                    kept
                };
                prop_assert_eq!(step(&mut with), step(&mut without));
                without = without.without_sleepers();
                prop_assert_eq!(&with.clone().without_sleepers(), &without);
            }
        }
    }
}
