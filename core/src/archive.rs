//! The saves worth keeping, by place: at each, everybody whom nobody else there makes unnecessary (keep.rs).
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::BTreeMap;
use std::ops::Bound::{Excluded, Unbounded};
use std::sync::Arc;

use anyhow::{ensure, Result};
use rustc_hash::{FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};

use crate::counts::{Held, Hoard, Kind, SURE};
use crate::dreams::{outdated, Pushed};
use crate::keep::Visit;
use crate::lines::Id;
use crate::packed::{in_order, Packed};
use crate::place::{Place, Point};
use crate::play::Find;

const SLACK: usize = 16; // the archive may pass its budget by a 16th, so that many new saves pay for a sort of all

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
    /// Frames the run had played when it was found
    pub at: u64,
    /// From its place, whoever began them, since somebody with all its items first stood there
    pub tries: u64,
    /// The save that made its ground new: the first at its place, or a later one that first brought an item it holds to its room
    pub ground: Id,
    /// The room its line was in last before; None: in no other since the run began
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
    pub fn new(parent: Id, place: Place, find: Find<Packed>) -> Self {
        let Find { held, length, position, before, look, state } = find;
        Save { place, visit: Visit { held, length }, parent, position, look, at: 0, tries: 0, ground: Id(0), before, came_in: None, state }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
struct Spot {
    first: Id,
    /// Oldest first
    #[serde(skip)] // follows from where the saves stand (Archive::give_places)
    live: Vec<Id>,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Archive {
    pub hoard: Hoard,
    budget: usize,
    /// Shared with its copies: only a save that changes is made twice
    saves: BTreeMap<Id, Arc<Save>>,
    #[serde(serialize_with = "in_order")]
    spots: FxHashMap<Place, Spot>,
    /// The first save to hold an item in a room
    #[serde(serialize_with = "in_order")]
    brought: FxHashMap<(u32, u8, u8, Point), Id>,
    /// Who has the most (true) and who the least of a byte in a room, while nobody knows whether that amount matters, nor which way
    #[serde(serialize_with = "in_order")]
    ends: FxHashMap<(u32, bool, Point), Id>,
    /// Frames of the tries begun in each room
    #[serde(serialize_with = "in_order")]
    pub played: FxHashMap<Point, u64>,
}

impl Archive {
    pub fn new(budget: usize) -> Self {
        Archive { hoard: Hoard::default(), budget, saves: BTreeMap::new(), spots: FxHashMap::default(), brought: FxHashMap::default(), ends: FxHashMap::default(), played: FxHashMap::default() }
    }

    pub fn give_room(&mut self, budget: usize) -> Result<()> {
        ensure!(budget >= self.budget, "a run that may hold {} saves can be given room for more, not told to keep {budget}", self.budget);
        self.budget = budget;
        Ok(())
    }

    pub fn len(&self) -> usize {
        self.saves.len()
    }

    pub fn is_empty(&self) -> bool {
        self.saves.is_empty()
    }

    pub fn find(&self, id: Id) -> Option<&Save> {
        self.saves.get(&id).map(Arc::as_ref)
    }

    /// The live saves, oldest first.
    pub fn saves(&self) -> impl Iterator<Item = (Id, &Save)> {
        self.saves.iter().map(|(&id, save)| (id, &**save))
    }

    pub fn newest(&self) -> Id {
        self.saves.last_key_value().map_or(Id(0), |(&id, _)| id)
    }

    /// The saves made after this one.
    pub fn since(&self, id: Id) -> impl Iterator<Item = Id> + '_ {
        self.saves.range((Excluded(id), Unbounded)).map(|(&id, _)| id)
    }

    pub fn all_mut(&mut self) -> impl Iterator<Item = (Id, &mut Save)> {
        self.saves.iter_mut().map(|(&id, save)| (id, Arc::make_mut(save)))
    }

    /// To an archive read from a file.
    pub fn give_places(&mut self) {
        for (&id, save) in &self.saves {
            self.spots.get_mut(&save.place).expect("a save's place is known").live.push(id);
        }
    }

    fn at(&self, place: &Place) -> impl Iterator<Item = (Id, &Save)> {
        self.spots.get(place).into_iter().flat_map(|spot| &spot.live).map(|id| (*id, &*self.saves[id]))
    }

    /// How many live saves share a place.
    pub fn crowd(&self, place: &Place) -> usize {
        self.spots.get(place).map_or(0, |spot| spot.live.len())
    }

    /// The strongest of each place, and which part of its turns each gets: every number that surely counts and tells them apart has as many, for who has the most of it.
    pub fn strongest(&self) -> impl Iterator<Item = (Id, f64)> + '_ {
        let numbers: Vec<usize> = SURE.iter().flat_map(|&kind| self.hoard.of(kind)).collect();
        self.spots.values().flat_map(move |spot| {
            let held: Vec<&Held> = spot.live.iter().map(|id| &self.saves[id].visit.held).collect();
            let strongest = numbers.iter().filter_map(|&k| {
                let most = held.iter().map(|held| held[k]).max()?;
                let those: Vec<usize> = (0..held.len()).filter(|&one| held[one][k] == most).collect();
                (those.len() < held.len()).then_some(those)
            });
            let strongest: Vec<Vec<usize>> = strongest.collect();
            let nothing_tells = strongest.is_empty().then(|| (0..held.len()).collect());
            let strongest: Vec<Vec<usize>> = strongest.into_iter().chain(nothing_tells).collect();
            let mut parts = vec![0.0; held.len()];
            strongest.iter().for_each(|those| those.iter().for_each(|&one| parts[one] += 1.0 / (strongest.len() * those.len()) as f64));
            spot.live.iter().copied().zip(parts).filter(|(_, part)| *part > 0.0)
        })
    }

    pub fn places(&self) -> usize {
        self.spots.len()
    }

    /// Those told apart from another only by how far a number there was moved.
    pub fn split_by_numbers(&self) -> usize {
        self.spots.keys().filter(|&&place| place != place.plain()).count()
    }

    /// Whether offer would keep such a save.
    pub fn wants(&self, place: &Place, visit: &Visit) -> bool {
        self.stays(None, place, visit)
    }

    /// Whether nobody else at her place makes her unnecessary, or she has an end.
    fn stays(&self, id: Option<Id>, place: &Place, visit: &Visit) -> bool {
        !self.at(place).any(|(other, its)| Some(other) != id && its.visit.replaces(visit, &self.hoard)) || self.ends_of(id, place, visit).next().is_some()
    }

    /// The ends of its room's amounts that such a save has, or takes when it comes (id: None).
    fn ends_of<'a>(&'a self, id: Option<Id>, place: &Place, visit: &'a Visit) -> impl Iterator<Item = (u32, bool, Point)> + 'a {
        let ends = self.hoard.of(Kind::Supply).flat_map(|k| [(k, self.hoard.0[k].byte, false), (k, self.hoard.0[k].byte, true)]);
        let is_hers = move |&(k, byte, most): &(usize, u32, bool), room: Point| {
            let Some((by, other)) = self.ends.get(&(byte, most, room)).and_then(|by| Some((by, self.saves.get(by)?))) else { return id.is_none() };
            let (hers, its) = (visit.held[k], other.visit.held[k]);
            Some(*by) == id || if most { hers > its } else { hers < its }
        };
        place.room().into_iter().flat_map(move |room| ends.clone().filter(move |end| is_hers(end, room)).map(move |(_, byte, most)| (byte, most, room)))
    }

    /// Keeps a save unless one at its place makes it unnecessary. save's tries and ground are the archive's to say.
    pub fn offer(&mut self, id: Id, mut save: Save) -> bool {
        if !self.wants(&save.place, &save.visit) {
            return false;
        }
        // With new items old ground is worth trying anew.
        let has_her_items = |other: &Save| self.hoard.covers(&other.visit.held, &save.visit.held, &[Kind::Item]);
        save.tries = self.at(&save.place).filter(|(_, other)| has_her_items(other)).map(|(_, other)| other.tries).max().unwrap_or(0);
        let first = self.spots.get(&save.place).map_or(id, |spot| spot.first);
        save.ground = first.max(self.first_with(&save, id));
        self.enter(id, Arc::new(save));
        true
    }

    /// Whom she makes unnecessary goes, at her place or where only the end that is hers now kept them.
    fn enter(&mut self, id: Id, save: Arc<Save>) {
        let ends: Vec<_> = self.ends_of(None, &save.place, &save.visit).collect();
        let doubtful: Vec<Id> = self.at(&save.place).map(|(other, _)| other).chain(ends.iter().filter_map(|end| self.ends.get(end).copied())).collect();
        self.ends.extend(ends.into_iter().map(|end| (end, id)));
        let live = &mut self.spots.entry(save.place).or_insert_with(|| Spot { first: id, live: Vec::new() }).live;
        live.insert(live.partition_point(|&other| other < id), id);
        self.saves.insert(id, save);
        for other in doubtful {
            if self.find(other).is_some_and(|save| !self.stays(Some(other), &save.place, &save.visit)) {
                self.remove(other);
            }
        }
    }

    /// Finds a save a place anew, if nobody there makes it unnecessary.
    fn settle(&mut self, id: Id, save: Arc<Save>) {
        if self.wants(&save.place, &save.visit) {
            self.enter(id, save);
        }
    }

    fn remove(&mut self, id: Id) {
        let place = self.saves.remove(&id).expect("a live save").place;
        self.spots.get_mut(&place).expect("a save's place is known").live.retain(|&live| live != id);
    }

    /// The latest of the saves that first brought one of save's items to its room; an item not known there came with since.
    fn first_with(&mut self, save: &Save, since: Id) -> Id {
        let Some(room) = save.place.room() else { return since };
        let items = self.hoard.0.iter().zip(&save.visit.held).filter(|(entry, held)| entry.kind == Kind::Item && **held > 0);
        items.map(|(entry, &held)| *self.brought.entry((entry.byte, entry.mask, held, room)).or_insert(since)).max().unwrap_or(Id(0))
    }

    /// A try from start ended.
    /// room: the start's, which may be gone by now.
    pub fn tried(&mut self, start: Id, room: Option<Point>, frames: u64) {
        let there = self.saves.get(&start).map(|save| self.spots[&save.place].live.clone()).unwrap_or_default();
        for id in there {
            Arc::make_mut(self.saves.get_mut(&id).expect("a live save")).tries += 1;
        }
        if let Some(room) = room {
            *self.played.entry(room).or_default() += frames;
        }
    }

    /// Past the budget every place gives up its saves in turn, for nobody can tell which place is worth more: the last one of each stays longest. First go those whom
    /// another in their room covers, and the oldest among equals. playing: a start whose finds are still to come.
    pub fn trim(&mut self, playing: Id) {
        if self.saves.len() <= self.budget + self.budget / SLACK {
            return;
        }
        let uncovered = self.uncovered();
        let mut ranked: Vec<_> = self.spots.values().flat_map(|spot| {
            let mut there: Vec<(bool, Reverse<Id>)> = spot.live.iter().map(|id| (!uncovered.contains(id), Reverse(*id))).collect();
            there.sort_unstable();
            there.into_iter().enumerate().map(|(turn, (is_covered, id))| (id.0 != playing, is_covered, turn, id))
        }).collect();
        ranked.sort_unstable();
        ranked.into_iter().skip(self.budget).for_each(|(.., Reverse(id))| self.remove(id));
    }

    /// Those whom nobody in their room covers.
    fn uncovered(&self) -> FxHashSet<Id> {
        let mut rooms: FxHashMap<Option<Point>, Vec<(Id, &Held)>> = FxHashMap::default();
        for (id, save) in self.saves() {
            let there = rooms.entry(save.place.room()).or_default();
            let held = &save.visit.held;
            if !there.iter().any(|(_, other)| self.hoard.covers(other, held, SURE)) {
                there.retain(|(_, other)| !self.hoard.covers(held, other, SURE));
                there.push((id, held));
            }
        }
        rooms.into_values().flatten().map(|(id, _)| id).collect()
    }

    /// These go as if they had never been: where nobody is left the place is new again.
    pub fn lose(&mut self, gone: &[Id]) {
        for id in gone {
            let Some(place) = self.find(*id).map(|save| save.place) else { continue };
            self.remove(*id);
            if self.crowd(&place) == 0 {
                self.spots.remove(&place);
            }
        }
    }

    /// The saves told apart by a number that doesn't count any more stand at the plain place again, and compete there, oldest first.
    pub fn forget_pushed(&mut self, numbers: &[Pushed]) {
        let forgotten = |place: &Place| matches!(place, Place::Scroll { room, pushed, .. } if outdated(numbers, *room, *pushed));
        self.spots.retain(|place, _| !forgotten(place));
        let homeless: Vec<(Id, Arc<Save>)> = self.saves.extract_if(.., |_, save| forgotten(&save.place)).collect();
        for (id, mut save) in homeless {
            Arc::make_mut(&mut save).place = save.place.plain();
            self.settle(id, save);
        }
    }

    /// From now on hoard is what counts. held: what each of the saves holds of it, in their order. They compete anew at each place, oldest first.
    pub fn rehoard(&mut self, hoard: Hoard, held: Vec<Held>) {
        assert_eq!(held.len(), self.saves.len(), "told of every save");
        self.hoard = hoard;
        self.ends.clear();
        self.spots.values_mut().for_each(|spot| spot.live.clear());
        for ((id, mut save), held) in std::mem::take(&mut self.saves).into_iter().zip(held) {
            let new = Arc::make_mut(&mut save);
            new.visit.held = held;
            // An item listed only now makes no ground young where its holder already stood.
            new.ground = new.ground.max(self.first_with(new, new.ground));
            self.settle(id, save);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::Entry;

    const KINDS: [Kind; 5] = [Kind::Item, Kind::Item, Kind::Item, Kind::Supply, Kind::Proven];

    fn hoard(from: usize) -> Hoard {
        Hoard((0..5).map(|byte| Entry { byte: byte as u32, mask: 255, kind: KINDS[(from + byte) % 5] }).collect())
    }

    fn at(cell: i64, held: [u8; 5]) -> Save {
        let place = Place::Scroll { room: [cell / 10, 0], cell: [cell, 0], pushed: None };
        Save { place, visit: Visit { held: held.to_vec(), length: 1 }, parent: Id(0), position: [0, 0], look: 0, at: 0, tries: 0, ground: Id(0), before: None, came_in: None, state: Packed::default() }
    }

    #[test]
    fn a_copy_stays_as_it_was_and_holds_no_save_twice_that_did_not_change() {
        let mut archive = Archive::new(9);
        archive.rehoard(hoard(0), Vec::new());
        [1, 2].iter().for_each(|&id| assert!(archive.offer(Id(id), at(id as i64, [1, 0, 0, 0, 0]))));
        let copy = archive.clone();
        archive.tried(Id(1), None, 0);
        assert_eq!([&archive, &copy].map(|archive| archive.find(Id(1)).unwrap().tries), [1, 0]);
        assert!(std::ptr::eq(archive.find(Id(2)).unwrap(), copy.find(Id(2)).unwrap()));
    }

    #[test]
    fn past_the_budget_every_place_gives_up_in_turn_first_whom_another_in_the_room_covers() {
        let mut archive = Archive::new(6);
        archive.rehoard(hoard(0), Vec::new());
        // Amounts at places 1 and 2 of one room and 12 of another; 5 has more than all in her room of one thing
        let finds = [at(1, [0, 0, 0, 0, 9]), at(1, [0, 0, 0, 0, 1]), at(1, [0, 0, 1, 0, 0]), at(1, [0, 1, 0, 0, 0]), at(1, [1, 0, 0, 0, 0]), at(2, [0, 1, 0, 0, 0]), at(2, [0, 0, 1, 0, 0]), at(12, [0; 5])];
        (1..).zip(finds).for_each(|(id, save)| { archive.offer(Id(id), save); });
        let ids = |archive: &Archive| archive.saves.keys().map(|id| id.0).collect::<Vec<_>>();
        assert_eq!(ids(&archive), [1, 3, 4, 5, 6, 7, 8]);
        let mut playing = archive.clone();
        archive.trim(Id(0));
        assert_eq!(ids(&archive), [1, 3, 4, 5, 7, 8], "6 holds no more than 4 in her room, and 7 is as good for her place");
        assert!(archive.spots.values().flat_map(|spot| &spot.live).all(|id| archive.saves.contains_key(id)));
        archive.trim(Id(0));
        assert_eq!(archive.len(), 6, "within the budget all stay");
        playing.trim(Id(6));
        assert!(playing.find(Id(6)).is_some() && playing.len() == 6);
    }

    #[test]
    fn who_is_lost_turns_nobody_away() {
        let mut archive = Archive::new(9);
        archive.rehoard(hoard(0), Vec::new());
        [1, 2].iter().for_each(|&id| assert!(archive.offer(Id(id), at(id as i64, [1, 0, 0, 0, 0]))));
        archive.offer(Id(3), at(2, [0, 1, 0, 0, 0]));
        archive.lose(&[Id(1), Id(2), Id(9)]);
        assert_eq!((archive.len(), archive.places()), (1, 1));
        assert!(archive.offer(Id(4), at(1, [0; 5])) && archive.offer(Id(5), at(2, [1, 0, 0, 0, 0])));
        assert_eq!([4, 5].map(|id| archive.find(Id(id)).unwrap().ground), [Id(4), Id(2)], "where somebody is left the ground is as old as it was");
    }
}
