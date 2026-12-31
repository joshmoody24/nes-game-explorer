//! The saves worth keeping, by place: at each, everybody whom nobody else there makes unnecessary (keep.rs).
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet};
use std::ops::Bound::{Excluded, Unbounded};
use std::sync::Arc;

use rustc_hash::{FxHashMap, FxHashSet};
use serde::{de::Error, Deserialize, Deserializer, Serialize, Serializer};

use crate::counts::{Held, Hoard, Kind, SURE};
use crate::dreams::{outdated, Pushed};
use crate::game::CELL;
use crate::keep::{foremost, shared, Visit};
use crate::lines::Id;
use crate::packed::{in_order, Packed};
use crate::place::{Place, Point, SCREEN};
use crate::play::Find;
use crate::roads::Gave;

const SLACK: usize = 16; // the archive may pass its budget by a 16th, so that many new saves pay for a sort of all

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Save {
    pub place: Place,
    pub visit: Visit,
    /// Id(0): none, the run began here
    #[serde(skip)] // these follow from its line (World::give_back)
    pub parent: Id,
    pub position: Point,
    /// None: read from a file and not played again yet
    #[serde(skip)]
    pub look: Option<i64>,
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
    /// What its line held and gave for something that stays, as a key for an open door, by the room where the try began
    #[serde(default, skip_serializing_if = "BTreeSet::is_empty")]
    pub gave: Gave,
    #[serde(skip)]
    pub state: Packed,
}

#[cfg(test)]
impl Save {
    /// Whom nobody tried yet
    pub fn there(place: Place, held: Vec<u8>) -> Self {
        Save { place, visit: Visit { held: held.into(), length: 1 }, parent: Id(0), position: [0, 0], look: Some(0), at: 0, tries: 0, ground: Id(0), before: None, came_in: None, gave: BTreeSet::new(), state: Packed::default() }
    }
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
        Save { place, visit: Visit { held: shared(held), length }, parent, position, look: Some(look), at: 0, tries: 0, ground: Id(0), before, came_in: None, gave: BTreeSet::new(), state }
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
struct Spot {
    first: Id,
    /// The foremost, then the oldest first, each with her visit: every find is asked about all of them while others wait, and to look each up among millions of
    /// saves takes three times as long
    #[serde(skip)] // follows from where the saves stand (Archive::give_places)
    live: Vec<(Id, Visit)>,
}

/// Many hold the very same, so a file has each different list once, and beside every save which it is.
fn write_saves<S: Serializer>(saves: &BTreeMap<Id, Arc<Save>>, to: S) -> Result<S::Ok, S::Error> {
    let (mut lists, mut numbers) = (Vec::new(), FxHashMap::default());
    let mut number = |held| *numbers.entry(held).or_insert_with(|| { lists.push(held); lists.len() - 1 });
    let saves: Vec<(&Id, usize, &Arc<Save>)> = saves.iter().map(|(id, save)| (id, number(&save.visit.held), save)).collect();
    (lists, saves).serialize(to)
}

fn read_saves<'de, D: Deserializer<'de>>(from: D) -> Result<BTreeMap<Id, Arc<Save>>, D::Error> {
    let (lists, saves) = <(Vec<Held>, Vec<(Id, usize, Arc<Save>)>)>::deserialize(from)?;
    let lists: Vec<Arc<[u8]>> = lists.into_iter().map(shared).collect();
    saves.into_iter().map(|(id, which, mut save)| {
        let held = lists.get(which).ok_or_else(|| D::Error::custom(format!("save {} holds list {which} of {}", id.0, lists.len())))?;
        Arc::make_mut(&mut save).visit.held = held.clone();
        Ok((id, save))
    }).collect()
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Archive {
    pub hoard: Hoard,
    /// Live saves at most. What a file says no longer counts: run.rs asks the memory
    pub(crate) budget: usize,
    /// Shared with its copies: only a save that changes is made twice
    #[serde(serialize_with = "write_saves", deserialize_with = "read_saves")]
    saves: BTreeMap<Id, Arc<Save>>,
    #[serde(serialize_with = "in_order")]
    spots: FxHashMap<Place, Spot>,
    /// The first save to hold an item in a room
    #[serde(serialize_with = "in_order")]
    brought: FxHashMap<(usize, u8, u8, Point), Id>,
    /// Frames of the tries begun in each room
    #[serde(serialize_with = "in_order")]
    pub played: FxHashMap<Point, u64>,
    /// How many went for want of room
    #[serde(default)]
    pub crowded_out: u64,
}

impl Archive {
    pub fn new(budget: usize) -> Self {
        Archive { hoard: Hoard::default(), budget, saves: BTreeMap::new(), spots: FxHashMap::default(), brought: FxHashMap::default(), played: FxHashMap::default(), crowded_out: 0 }
    }

    /// Room for a sixteenth fewer than it holds now, or had room for. Returns for how many.
    pub fn shrink(&mut self) -> usize {
        let most = self.len().min(self.budget);
        self.budget = most - most / SLACK;
        self.budget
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
    pub fn since(&self, id: Id) -> impl Iterator<Item = (Id, &Save)> {
        self.saves.range((Excluded(id), Unbounded)).map(|(&id, save)| (id, &**save))
    }

    /// Not for their places or visits: spots has both too (rehoard changes them together).
    pub fn all_mut(&mut self) -> impl Iterator<Item = (Id, &mut Save)> {
        self.saves.iter_mut().map(|(&id, save)| (id, Arc::make_mut(save)))
    }

    /// To an archive read from a file.
    pub fn give_places(&mut self) {
        for (&id, save) in &self.saves {
            self.spots.get_mut(&save.place).expect("a save's place is known").live.push((id, save.visit.clone()));
        }
        let places: Vec<Place> = self.spots.keys().copied().collect();
        places.iter().for_each(|place| self.arrange(place));
    }

    fn at(&self, place: &Place) -> &[(Id, Visit)] {
        self.spots.get(place).map_or(&[], |spot| &spot.live)
    }

    /// Of each place one, oldest first: a map read from a file has another order, and the dice fall on whoever comes at their number.
    pub fn foremost(&self) -> impl Iterator<Item = (Id, &Save)> {
        let mut ids: Vec<Id> = self.spots.values().filter_map(|spot| Some(spot.live.first()?.0)).collect();
        ids.sort_unstable();
        ids.into_iter().map(|id| (id, &*self.saves[&id]))
    }

    /// After who stands there changed.
    fn arrange(&mut self, place: &Place) {
        let spot = self.spots.get_mut(place).expect("a save's place is known");
        spot.live.sort_unstable_by_key(|(id, _)| *id);
        let visits: Vec<&Visit> = spot.live.iter().map(|(_, visit)| visit).collect();
        if let Some(foremost) = foremost(&visits, &self.hoard) {
            spot.live[..=foremost].rotate_right(1);
        }
    }

    /// The foremost in each cell of a room, but for who moved a number on there
    pub fn foremost_in(&self, room: Point) -> impl Iterator<Item = (Point, &Save)> {
        let [columns, rows] = [0, 1].map(|k| room[k] * SCREEN[k] / CELL..(room[k] + 1) * SCREEN[k] / CELL);
        let cells = columns.flat_map(move |x| rows.clone().map(move |y| [x, y]));
        cells.filter_map(move |cell| Some((cell, self.find(self.at(&Place::Scroll { room, cell, pushed: None }).first()?.0)?)))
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
        !self.at(place).iter().any(|(_, other)| other.replaces(visit, &self.hoard))
    }

    /// Keeps a save unless one at its place makes it unnecessary. save's tries and ground are the archive's to say.
    pub fn offer(&mut self, id: Id, mut save: Save) -> bool {
        if !self.wants(&save.place, &save.visit) {
            return false;
        }
        // With new items old ground is worth trying anew.
        let has_her_items = |other: &Visit| self.hoard.covers(&other.held, &save.visit.held, &[Kind::Item]);
        save.tries = self.at(&save.place).iter().filter(|(_, other)| has_her_items(other)).map(|(id, _)| self.saves[id].tries).max().unwrap_or(0);
        let first = self.spots.get(&save.place).map_or(id, |spot| spot.first);
        save.ground = first.max(self.first_with(&save, id));
        let place = self.admit(id, Arc::new(save));
        self.arrange(&place);
        true
    }

    /// Each finds her place, oldest first, unless somebody there makes her unnecessary.
    fn enter(&mut self, saves: Vec<(Id, Arc<Save>)>) {
        let mut changed: FxHashSet<Place> = FxHashSet::default();
        for (id, save) in saves {
            if self.wants(&save.place, &save.visit) {
                changed.insert(self.admit(id, save));
            }
        }
        changed.iter().for_each(|place| self.arrange(place));
    }

    /// She is wanted there. Whom she makes unnecessary goes.
    #[must_use = "her place is to be arranged"]
    fn admit(&mut self, id: Id, save: Arc<Save>) -> Place {
        let place = save.place;
        let spot = self.spots.entry(place).or_insert_with(|| Spot { first: id, live: Vec::new() });
        let gone: Vec<(Id, Visit)> = spot.live.extract_if(.., |(_, other)| save.visit.replaces(other, &self.hoard)).collect();
        spot.live.push((id, save.visit.clone()));
        gone.iter().for_each(|(other, _)| { self.saves.remove(other); });
        self.saves.insert(id, save);
        place
    }

    /// Those of them who live go. Where they stood.
    fn remove(&mut self, gone: impl IntoIterator<Item = Id>) -> FxHashSet<Place> {
        let left: FxHashSet<Place> = gone.into_iter().filter_map(|id| self.saves.remove(&id)).map(|save| save.place).collect();
        for place in &left {
            self.spots.get_mut(place).expect("a save's place is known").live.retain(|(id, _)| self.saves.contains_key(id));
            self.arrange(place);
        }
        left
    }

    /// The latest of the saves that first brought one of save's items to its room; an item not known there came with since.
    fn first_with(&mut self, save: &Save, since: Id) -> Id {
        let Some(room) = save.place.room() else { return since };
        let items = self.hoard.0.iter().zip(&*save.visit.held).filter(|(entry, held)| entry.kind == Kind::Item && **held > 0);
        items.map(|(entry, &held)| *self.brought.entry((entry.byte, entry.mask, held, room)).or_insert(since)).max().unwrap_or(Id(0))
    }

    /// A try from start ended.
    /// room: the start's, which may be gone by now.
    pub fn tried(&mut self, start: Id, room: Option<Point>, frames: u64) {
        let place = self.saves.get(&start).map(|save| save.place);
        for (id, _) in place.iter().flat_map(|place| &self.spots[place].live) {
            Arc::make_mut(self.saves.get_mut(id).expect("a live save")).tries += 1;
        }
        if let Some(room) = room {
            *self.played.entry(room).or_default() += frames;
        }
    }

    /// Past the budget every place gives up its saves in turn, for nobody can tell which place is worth more: first whom another in the room
    /// covers, the foremost too; then the oldest, the foremost last. Whom nobody in any room covers goes after all others: what she holds, nobody else would.
    /// playing: a start whose finds are still to come.
    pub fn trim(&mut self, playing: Id) {
        if self.saves.len() <= self.budget.saturating_add(self.budget / SLACK) {
            return;
        }
        let uncovered = self.uncovered();
        let in_turn = |spot: &Spot| {
            let mut there: Vec<Id> = spot.live.iter().take(1).chain(spot.live.iter().skip(1).rev()).map(|(id, _)| *id).collect();
            there.sort_by_key(|id| !uncovered.contains(id));
            there.into_iter().enumerate()
        };
        let mut ranked: Vec<_> = self.spots.values().flat_map(in_turn).map(|(turn, id)| (turn, Reverse(id))).collect();
        ranked.sort_unstable();
        let held = |id: Id| &*self.saves[&id].visit.held;
        let sure: Vec<usize> = SURE.iter().flat_map(|&kind| self.hoard.of(kind)).collect();
        let sum = |held: &[u8]| sure.iter().map(|&k| u64::from(held[k])).sum::<u64>();
        let mut fullest: Vec<(u64, Id, &[u8])> = uncovered.iter().map(|&id| (sum(held(id)), id, held(id))).collect();
        fullest.sort_unstable_by_key(|&(sum, id, _)| Reverse((sum, id)));
        // Whoever covers her holds as much in all: the fullest first, for she is one of tens of thousands
        let is_covered = |id: Id, gone: &FxHashSet<Id>| {
            let (hers, its) = (held(id), sum(held(id)));
            fullest.iter().take_while(|(sum, ..)| *sum >= its).any(|&(_, other, more)| other != id && self.hoard.covers(more, hers, SURE) && !gone.contains(&other))
        };
        let excess = self.saves.len() - self.budget;
        let (mut gone, mut sole) = (FxHashSet::default(), Vec::new());
        for (_, Reverse(id)) in ranked.into_iter().rev().filter(|(_, Reverse(id))| *id != playing) {
            if gone.len() == excess {
                break;
            }
            if !uncovered.contains(&id) || is_covered(id, &gone) { gone.insert(id); } else { sole.push(id); }
        }
        gone.extend(sole.into_iter().take(excess - gone.len()));
        self.crowded_out += gone.len() as u64;
        self.remove(gone);
    }

    /// Those whom nobody in their room covers.
    fn uncovered(&self) -> FxHashSet<Id> {
        let mut rooms: FxHashMap<Option<Point>, Vec<(Id, &[u8])>> = FxHashMap::default();
        let mut seen: FxHashSet<(Option<Point>, &[u8])> = FxHashSet::default(); // most hold what an older one there holds, and to compare them all takes seconds
        for (id, save) in self.saves().filter(|(_, save)| seen.insert((save.place.room(), &save.visit.held))) {
            let there = rooms.entry(save.place.room()).or_default();
            let held = &*save.visit.held;
            if !there.iter().any(|(_, other)| self.hoard.covers(other, held, SURE)) {
                there.retain(|(_, other)| !self.hoard.covers(held, other, SURE));
                there.push((id, held));
            }
        }
        rooms.into_values().flatten().map(|(id, _)| id).collect()
    }

    /// These go as if they had never been: where nobody is left the place is new again.
    pub fn lose(&mut self, gone: &[Id]) {
        for place in self.remove(gone.iter().copied()) {
            if self.spots[&place].live.is_empty() {
                self.spots.remove(&place);
            }
        }
    }

    /// The saves told apart by a number that doesn't count any more stand at the plain place again, and compete there, oldest first.
    pub fn forget_pushed(&mut self, numbers: &[Pushed]) {
        let forgotten = |place: &Place| matches!(place, Place::Scroll { room, pushed, .. } if outdated(numbers, *room, *pushed));
        self.spots.retain(|place, _| !forgotten(place));
        let homeless: Vec<(Id, Arc<Save>)> = self.saves.extract_if(.., |_, save| forgotten(&save.place)).collect();
        self.enter(homeless.into_iter().map(|(id, save)| (id, Arc::new(Save { place: save.place.plain(), ..Arc::unwrap_or_clone(save) }))).collect());
    }

    /// From now on hoard is what counts. held: what each of the saves holds of it, in their order. They compete anew at each place, oldest first.
    pub fn rehoard(&mut self, hoard: Hoard, held: Vec<Arc<[u8]>>) {
        assert_eq!(held.len(), self.saves.len(), "told of every save");
        self.hoard = hoard;
        self.spots.values_mut().for_each(|spot| spot.live.clear());
        let anew = std::mem::take(&mut self.saves).into_iter().zip(held).map(|((id, mut save), held)| {
            let new = Arc::make_mut(&mut save);
            new.visit.held = held;
            // An item listed only now makes no ground young where its holder already stood.
            new.ground = new.ground.max(self.first_with(new, new.ground));
            (id, save)
        }).collect();
        self.enter(anew);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::Entry;

    const KINDS: [Kind; 5] = [Kind::Item, Kind::Item, Kind::Item, Kind::Up, Kind::Proven];

    fn hoard(from: usize) -> Hoard {
        Hoard((0..5).map(|byte| Entry { byte, mask: 255, kind: KINDS[(from + byte) % 5] }).collect())
    }

    fn at(cell: i64, held: [u8; 5]) -> Save {
        let place = Place::Scroll { room: [cell / 10, 0], cell: [cell, 0], pushed: None };
        Save { place, visit: Visit { held: held.into(), length: 1 }, parent: Id(0), position: [0, 0], look: Some(0), at: 0, tries: 0, ground: Id(0), before: None, came_in: None, gave: BTreeSet::new(), state: Packed::default() }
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
    fn a_file_has_what_many_hold_once_and_every_save_gets_her_own_again() {
        let mut archive = Archive::new(9);
        archive.rehoard(hoard(0), Vec::new());
        let held = [[1, 0, 0, 0, 7], [0; 5], [1, 0, 0, 0, 7], [1, 1, 0, 0, 7], [0; 5]];
        (1..).zip(held).for_each(|(id, held)| assert!(archive.offer(Id(id), at(id as i64, held))));
        let written = rmp_serde::to_vec_named(&archive).unwrap();
        assert_eq!(written.windows(5).filter(|part| *part == held[0]).count(), 1);
        let read: Archive = rmp_serde::from_slice(&written).unwrap();
        assert_eq!(read.saves().map(|(_, save)| save.visit.held.to_vec()).collect::<Vec<_>>(), held);
    }

    #[test]
    fn a_save_that_holds_a_list_the_file_lacks_is_refused() {
        let read = |lists: Vec<Held>| {
            let written = rmp_serde::to_vec_named(&(lists, [(Id(1), 1, at(1, [0; 5]))])).unwrap();
            read_saves(&mut rmp_serde::Deserializer::from_read_ref(&written)).map(|saves| saves.len())
        };
        assert_eq!(read(vec![vec![0; 5], vec![1; 5]]).unwrap(), 1);
        assert!(read(vec![vec![0; 5]]).unwrap_err().to_string().contains("save 1 holds list 1 of 1"));
    }

    #[test]
    fn past_the_budget_every_place_gives_up_in_turn_whom_another_in_the_room_covers_then_the_oldest_then_the_foremost_and_last_who_is_covered_nowhere() {
        let mut archive = Archive::new(9);
        archive.rehoard(hoard(0), Vec::new());
        // 2 is the foremost of place 1; 5 at place 2 covers 3
        let finds = [at(1, [0, 0, 0, 0, 9]), at(1, [0, 0, 1, 0, 0]), at(1, [0, 1, 0, 0, 0]), at(1, [1, 0, 0, 0, 0]), at(2, [0, 1, 0, 0, 1]), at(2, [0, 0, 1, 0, 0]), at(12, [0; 5])];
        (1..).zip(finds).for_each(|(id, save)| { archive.offer(Id(id), save); });
        let left = |archive: &Archive, budget: usize, playing: u64| {
            let mut archive = Archive { budget, ..archive.clone() };
            archive.trim(Id(playing));
            assert_eq!((archive.crowded_out, archive.len()), (7 - budget as u64, budget));
            archive.saves.keys().map(|id| id.0).collect::<Vec<_>>()
        };
        assert_eq!(left(&archive, 7, 0), [1, 2, 3, 4, 5, 6, 7]);
        assert_eq!(left(&archive, 6, 0), [1, 2, 4, 5, 6, 7]);
        assert_eq!(left(&archive, 6, 3), [1, 2, 3, 4, 5, 7], "a start stays");
        assert_eq!(left(&archive, 5, 0), [1, 2, 4, 5, 7], "2 holds all that 6 does, in another room");
        assert_eq!(left(&archive, 4, 0), [1, 2, 4, 5], "nobody but 1 holds nine, and nobody but 4 her item");
        assert_eq!(left(&archive, 3, 0), [2, 4, 5], "each is the only one of her kind: every place in turn");
    }

    #[test]
    fn whoever_shrinks_holds_fewer_each_time() {
        let mut archive = Archive::new(usize::MAX);
        archive.rehoard(hoard(0), Vec::new());
        let most = |archive: &mut Archive, ids: std::ops::Range<u64>| ids.map(|id| { archive.offer(Id(id), at(id as i64, [0; 5])); archive.trim(Id(0)); archive.len() }).max();
        assert_eq!(most(&mut archive, 1..65), Some(64));
        assert_eq!((archive.shrink(), most(&mut archive, 65..200)), (60, Some(63)));
        assert_eq!((archive.shrink(), most(&mut archive, 200..300)), (57, Some(60)));
    }

    #[test]
    fn a_sixteenth_past_the_budget_waits_for_the_next_sort() {
        let mut archive = Archive::new(16);
        archive.rehoard(hoard(0), Vec::new());
        let left = (1..=18).map(|id| { archive.offer(Id(id), at(id as i64, [0; 5])); archive.trim(Id(0)); archive.len() });
        assert_eq!(left.skip(15).collect::<Vec<_>>(), [16, 17, 16]);
    }

    #[test]
    fn who_brings_a_new_item_begins_with_no_tries_though_her_place_was_given_up() {
        let mut archive = Archive::new(1);
        archive.rehoard(hoard(0), Vec::new());
        archive.offer(Id(1), at(1, [0; 5]));
        (0..500).for_each(|_| archive.tried(Id(1), None, 0));
        archive.offer(Id(2), at(2, [0; 5]));
        archive.trim(Id(2));
        assert!(archive.find(Id(1)).is_none() && archive.offer(Id(3), at(1, [1, 0, 0, 0, 0])));
        assert_eq!(archive.find(Id(3)).unwrap().tries, 0);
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
