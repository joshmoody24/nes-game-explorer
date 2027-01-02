//! All a run knows. Its file holds this and nothing else of what happened (file.rs): what isn't kept here is forgotten.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use anyhow::{Context, Result};
use rustc_hash::{FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};

use crate::archive::{Archive, Entrance, Save};
use crate::counts::{learned, Hoard, Memories, Tally};
use crate::dreams::{ever_won, once_sure, pushed, Dream, Move, Origin, Pushed};
use crate::dice::Dice;
use crate::fights::{fought, AllCosts};
use crate::goals::{self, Goal};
use crate::lend::{End, Lent, Thing};
use crate::loans::{Loan, Loans};
use crate::lines::{Id, Lines};
use crate::packed::{in_order, Packed};
use crate::place::{Place, Point};
use crate::play::Tried;
use crate::roads::{Roads, Stand, To};
use crate::supplies::Evidence;

const LEARN_EVERY: u64 = 1_000_000; // frames between looks at what is worth holding, at least
const LEARN_FRAMES_A_PLACE: u64 = 250; // each costs a read of every save, so the wait grows with them

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct World {
    pub archive: Archive,
    pub lines: Lines,
    pub tally: Tally,
    pub evidence: Evidence,
    pub dreams: Vec<Dream>,
    /// What the dreams could be lent
    #[serde(default)]
    pub lent: Lent,
    /// What the dreams of each room were lent by dice, and how many of those got on
    #[serde(default)]
    pub loans: BTreeMap<Point, Loans>,
    /// What it takes to get on from one room to another, where enough dreams did; this and the next follow from the dreams (World::learn_pushed)
    #[serde(skip)]
    pub needs: BTreeMap<(Point, Point), Vec<Thing>>,
    #[serde(skip)]
    pub pushed: Vec<Pushed>,
    /// By every try, whether or not a save was kept where it came to or of what it won: where the crowd has long been, nothing new is
    pub roads: Roads,
    /// What fighting took
    pub costs: AllCosts,
    /// Every room a try came to, by the order first seen
    #[serde(serialize_with = "in_order")]
    pub rooms: FxHashMap<Point, u32>,
    pub frames: u64,
    pub dreamt: u64,
    pub tries: u64,
    /// Of them, those begun from who goes toward a goal
    pub tries_for_goals: u64,
    pub made: u64,
    pub beaten: Option<Id>,
    /// The sum of each program that played it, with the run's frames when it began to. Runs from before Dec 31, 2026 don't say who began them
    #[serde(default)]
    pub programs: Vec<(u64, String)>,
    /// The run's frames when it last learned, and what was dreamt since
    learned_at: u64,
}

impl World {
    pub fn new(origin: Vec<u8>, clocks: &[usize], budget: usize) -> Self {
        World {
            archive: Archive::new(budget),
            lines: Lines::default(),
            tally: Tally::new(origin, clocks),
            evidence: Evidence::default(),
            dreams: Vec::new(),
            lent: Lent::default(),
            loans: BTreeMap::new(),
            needs: BTreeMap::new(),
            pushed: Vec::new(),
            roads: Roads::default(),
            costs: AllCosts::new(),
            rooms: FxHashMap::default(),
            frames: 0,
            dreamt: 0,
            tries: 0,
            tries_for_goals: 0,
            made: 0,
            beaten: None,
            programs: Vec::new(),
            learned_at: 0,
        }
    }

    /// What it came to of all that can be wished for: rooms where nobody stood, things she hadn't and some dream took, and how far on she moved the numbers of the room.
    pub fn tried(&mut self, tried: Tried) -> Vec<Goal> {
        self.frames += tried.frames;
        self.tries += 1;
        self.tries_for_goals += u64::from(tried.for_a_goal);
        if let Some(Memories { before, after, room, screens }) = &tried.memories {
            self.tally.count(before, after, *room);
            self.tally.came_on(before, after, *screens);
        }
        let mut all_won: Vec<Goal> = tried.came.iter().filter(|room| !self.rooms.contains_key(*room)).copied().map(Goal::Stand).collect();
        let came: Vec<u32> = tried.came.iter().map(|&room| {
            let next = self.rooms.len() as u32;
            *self.rooms.entry(room).or_insert(next)
        }).collect();
        if let Some((&from, others)) = came.split_first() {
            let hoard = &self.archive.hoard;
            let held = goals::holding(&self.roads.things, hoard, &tried.held);
            let seen = if tried.seen_bits.is_empty() { &tried.most } else { &tried.seen_bits };
            let gains = tried.began.iter().zip(&tried.most).zip(seen);
            let won: Vec<To> = hoard.0.iter().zip(gains).flat_map(|(entry, ((&began, &most), &bits))| goals::won(entry, began, most, bits, &self.roads.things)).collect();
            let fought = fought(&self.pushed, hoard, tried.came[0], &won, &tried.began, &tried.landed);
            fought.iter().for_each(|step| self.costs.entry((tried.came[0], step.number)).or_default().tried(hoard, &tried, step));
            let steps = fought.iter().flat_map(|one| std::iter::once(To::Watched(one.number)).chain(std::iter::repeat_n(To::Step(one.number), one.steps().into())));
            let dreamt_of = won.iter().filter_map(|to| if let To::Won(byte, bits) = *to { Some((byte, bits)).filter(|thing| bits != 255 && self.roads.things.contains(thing)) } else { None });
            all_won.extend(dreamt_of.map(|(byte, bits)| Goal::from(Thing { byte, bits, least: bits })));
            all_won.extend(fought.iter().filter_map(|one| Some(Goal::Hold { what: one.number, least: one.moved_to()?, only_in: Some(tried.came[0]), from: None })));
            let stand = Stand { room: from, before: tried.before.and_then(|room| self.rooms.get(&room).copied()) };
            self.roads.ended(stand, &held, &tried.gave, &others.iter().map(|&room| To::Room(room)).chain(won.iter().copied()).chain(steps).collect::<Vec<_>>());
        }
        self.archive.tried(tried.start, tried.came.first().copied(), tried.frames);
        self.archive.trim(tried.start);
        all_won
    }

    /// Another list of what is worth holding, and how much of it each save has; None: the list is the old one.
    pub fn judged(&mut self, evidence: Evidence, anew: Option<(Hoard, Vec<Arc<[u8]>>)>) {
        self.evidence = evidence;
        self.learned_at = self.frames;
        if let Some((hoard, held)) = anew {
            self.archive.rehoard(hoard, held);
        }
        self.learn_pushed(); // by the tally of now, as who reads the file does
        self.roads.things.extend(self.archive.hoard.supplies().map(|byte| (byte, 255))); // a fight may use up what no dream took
    }

    /// Each with what it was lent, if that was drawn by dice.
    pub fn dreamt(&mut self, dreams: Vec<(Dream, Option<Vec<Loan>>)>) {
        let frames: u64 = dreams.iter().map(|(dream, _)| dream.frames).sum();
        (self.frames, self.dreamt) = (self.frames + frames, self.dreamt + frames);
        self.learned_at += frames; // or after many dreams nobody would play before the next
        for (dream, drawn) in dreams {
            debug_assert_eq!(dream.drawn, drawn.is_some());
            if let Some(loans) = drawn { self.loans.entry(dream.room).or_default().add(&loans, dream.ends.iter().map(|end| end.room)) }
            self.dreams.push(dream);
        }
        self.learn_pushed();
        self.roads.things.extend(self.needs.values().flatten().map(|thing| (thing.byte, thing.bits))); // from here on tries say how much they held of it
    }

    /// Whether a number that dreams named can be a fight, whatever they say of it.
    pub fn may_count(&self) -> impl Fn(Move) -> bool + use<> {
        let mut bytes: BTreeSet<usize> = self.dreams.iter().flat_map(|dream| &dream.found).map(|found| found.number.byte).collect();
        bytes.retain(|&byte| !self.tally.is_clock(byte)); // its places would be as many as it has values
        bytes.retain(|&byte| !self.tally.goes_with_picture(byte)); // nobody can bring a map's number to an end
        move |number| bytes.contains(&number.byte)
    }

    fn learn_needs(&mut self) {
        self.needs = self.loans.iter().flat_map(|(&from, loans)| loans.needs().map(move |(end, needs)| ((from, end), needs))).collect();
    }

    /// What the ways on take and which numbers win something, by all that is known; and no save keeps a place by one that no longer does.
    pub fn learn_pushed(&mut self) {
        self.learn_needs();
        let may_count = self.may_count();
        self.pushed = pushed(&self.dreams, |byte| self.tally.counts(byte)).into_iter().filter(|one| may_count(one.number)).collect();
        // What an end is may change with each dream. But places made one can't be parted again: so where numbers win, sure once is enough.
        let sure = self.pushed.iter().filter(|one| one.at.is_some()).map(|one| one.room).collect();
        let ends: BTreeSet<Point> = [sure, once_sure(&self.dreams, &may_count)].into_iter().filter_map(|rooms| goals::last_reached(self, rooms)).collect();
        let perhaps = ends.into_iter().flat_map(|end| ever_won(&self.dreams, end));
        let is_new = |one: &Pushed| may_count(one.number) && !self.pushed.iter().any(|sure| (sure.room, sure.number) == (one.room, one.number));
        self.pushed.extend(perhaps.filter(is_new).collect::<Vec<_>>());
        self.archive.forget_pushed(&self.pushed);
    }

    /// By all that is known, and evidence.
    pub fn worth_holding(&self, evidence: &Evidence) -> Hoard {
        let mut hoard = learned(&self.tally, &self.pushed, &evidence.proven());
        hoard.0.extend(goals::to_tell(self, &hoard));
        hoard.0.sort_by_key(|entry| (entry.byte, entry.mask));
        hoard
    }

    /// Its number.
    pub fn room_of(&self, place: &Place) -> Option<u32> {
        self.rooms.get(&place.room()?).copied()
    }

    /// Of somebody who came into a room from this one, how, and the cell where she stands now
    pub fn way_into(&self, room: Point, from: Point, dice: &mut Dice) -> Option<(&Entrance, Point)> {
        let ways: Vec<(&Entrance, Point)> = self.archive.foremost_in(room).filter(|(_, save)| save.before == Some(from)).filter_map(|(cell, save)| Some((save.came_in.as_ref()?, cell))).collect();
        (!ways.is_empty()).then(|| ways[dice.below(ways.len() as u64) as usize])
    }

    /// The save the run begins from.
    pub fn begin(&mut self, save: Save, memory: &[u8]) {
        let id = self.lines.begin(save.state.clone());
        self.keep(id, save, memory);
    }

    /// A save that a try from another came to, by these presses. None: it isn't kept.
    pub fn found(&mut self, from: &Save, presses: Vec<u8>, save: Save, memory: &[u8]) -> Option<Id> {
        if !self.archive.wants(&save.place, &save.visit) {
            return None;
        }
        let (id, save) = self.line_goes_on(from, presses, save);
        self.keep(id, save, memory);
        Some(id)
    }

    fn line_goes_on(&mut self, from: &Save, presses: Vec<u8>, mut save: Save) -> (Id, Save) {
        let id = self.lines.go_on(save.parent, presses);
        save.came_in = if from.place.room() == save.place.room() { from.came_in.clone() } else { Some(Entrance { by: id, position: from.position, state: from.state.clone() }) };
        let given = from.place.room().map(|room| self.archive.hoard.given(&from.visit.held, &save.visit.held).into_iter().map(move |thing| (thing, room)));
        save.gave = from.gave.iter().copied().chain(given.into_iter().flatten()).collect();
        (id, save)
    }

    /// The archive wants it.
    fn keep(&mut self, id: Id, save: Save, memory: &[u8]) {
        let is_end = save.place == Place::Beaten;
        self.archive.offer(id, Save { at: self.frames, ..save });
        self.made += 1;
        if is_end {
            self.beaten.get_or_insert(id);
        }
        self.tally.see(memory);
    }

    /// Forgets the ways to saves that are gone. No try may be at play: its start may be gone by now.
    pub fn forget_the_dead(&mut self) {
        self.lines.keep(self.archive.saves().map(|(id, _)| id).chain(self.beaten));
    }

    /// Of each living save, and of those that lines came into their rooms from.
    pub fn states(&self) -> impl Iterator<Item = (Id, &Packed)> {
        let before = |entrance: &Entrance| self.lines.leg(entrance.by).expect("a living save's way is known").parent;
        self.archive.saves().flat_map(move |(id, save)| [(id, &save.state)].into_iter().chain(save.came_in.iter().map(move |entrance| (before(entrance), &entrance.state))))
    }

    /// The buttons to these saves don't lead to what they were. The living among them go, and are returned; whoever came from one and is what she was stays.
    pub fn lose(&mut self, untrue: &FxHashSet<Id>) -> Vec<Id> {
        let gone: Vec<Id> = self.archive.saves().map(|(id, _)| id).filter(|id| untrue.contains(id)).collect();
        if !gone.is_empty() {
            self.archive.lose(&gone);
            self.beaten = self.archive.saves().find(|(_, save)| save.place == Place::Beaten).map(|(id, _)| id);
            self.forget_the_dead();
        }
        gone
    }

    /// Gives a world read from a file what follows from its lines: the states, and how each living save looks, in their order.
    pub fn give_back(&mut self, states: &FxHashMap<Id, Packed>, looks: Vec<i64>) -> Result<()> {
        for ((id, save), look) in self.archive.all_mut().zip(looks) {
            (save.state, save.look, save.parent) = (states[&id].clone(), Some(look), self.lines.leg(id)?.parent);
            if let Some(entrance) = &mut save.came_in {
                entrance.state = states[&self.lines.leg(entrance.by)?.parent].clone();
            }
        }
        Ok(())
    }

    /// The save as the start of a dream.
    pub fn stands(&self, id: Id) -> Result<Origin<Packed>> {
        let save = self.save(id)?;
        Ok(Origin { state: save.state.clone(), position: save.position, way_in: Vec::new() })
    }

    /// The save from which its line came into its room, and the buttons that led in; the save itself where the line began in the room.
    pub fn comes_in(&self, id: Id) -> Result<Origin<Packed>> {
        match &self.save(id)?.came_in {
            Some(Entrance { by, position, state }) => Ok(Origin { state: state.clone(), position: *position, way_in: self.lines.leg(*by)?.presses.clone() }),
            None => self.stands(id),
        }
    }

    /// A copy of as much of it as turns::who_goes looks at.
    pub fn for_who_goes(&self) -> World {
        let World { archive, tally, evidence, loans, needs, pushed, roads, costs, rooms, frames, dreamt, tries, .. } = self;
        let dreams = self.dreams.iter().map(|dream| Dream { again: Vec::new(), ..dream.clone() }).collect();
        let (archive, pushed, roads) = (archive.clone(), pushed.clone(), roads.clone());
        World { archive, tally: tally.clone(), evidence: evidence.clone(), loans: loans.clone(), needs: needs.clone(), pushed, roads, costs: costs.clone(), rooms: rooms.clone(), dreams, frames: *frames, dreamt: *dreamt, tries: *tries, ..World::new(Vec::new(), &[], 0) }
    }

    /// The rooms a dream got on to, where it is known what that takes.
    pub fn came<'a>(&'a self, dream: &'a Dream) -> impl Iterator<Item = &'a End> {
        dream.ends.iter().filter(|end| self.is_sure(dream.room, end.room) == Some(true))
    }

    /// Of a way that some dream went, whether it is known what it takes. None: it is none, for it takes being lent another whereabouts.
    pub fn is_sure(&self, from: Point, end: Point) -> Option<bool> {
        let needs = self.needs.get(&(from, end));
        (!needs.is_some_and(|needs| needs.iter().any(|thing| self.evidence.says_where(thing.byte)))).then_some(needs.is_some())
    }

    /// The rooms that dreams got on from to where nobody stood yet, each with whether more dreams can't tell more of what any of those ways takes.
    pub fn ways_on(&self) -> BTreeMap<Point, bool> {
        let new: BTreeSet<(Point, Point)> = self.dreams.iter().flat_map(|dream| dream.ends.iter().map(|end| (dream.room, end.room))).filter(|(_, end)| !self.rooms.contains_key(end)).collect();
        let is_told = |from, end| self.loans.get(&from).is_some_and(|loans| !loans.may_tell_more(end));
        new.into_iter().filter_map(|(from, end)| Some((from, self.is_sure(from, end)? && is_told(from, end)))).fold(BTreeMap::new(), |mut all, (from, is_told)| {
            *all.entry(from).or_insert(true) &= is_told;
            all
        })
    }

    /// The rooms from where old dreams came into one that nobody stood in yet. Whether she gets on from there, only new ones can tell.
    /// TODO by Jan 16, 2027: goes with Dream::came_into.
    pub fn ways_of_old(&self) -> BTreeSet<Point> {
        self.dreams.iter().filter(|dream| dream.came_into.iter().any(|new| !self.rooms.contains_key(&new.room))).map(|dream| dream.room).collect()
    }

    pub fn came_to<'a>(&'a self, end: Point, dream: &'a Dream) -> Option<&'a End> {
        self.came(dream).find(|came| came.room == end)
    }

    /// From where this dream made its last step to the end: the last room on its way that somebody stood in by now.
    pub fn door(&self, dream: &Dream, end: &End) -> Point {
        end.through.iter().copied().rfind(|room| self.rooms.contains_key(room)).unwrap_or(dream.room)
    }

    /// The askings of these rooms that tell what coming from there to end costs. Once somebody stands in the end nobody is told of coming there: then those up to the last who came.
    pub fn asked_for(&self, end: Point, rooms: &BTreeSet<Point>) -> Vec<&Dream> {
        let mut askings: Vec<&Dream> = self.dreams.iter().filter(|dream| rooms.contains(&dream.room) && dream.tries.is_some()).collect();
        if self.rooms.contains_key(&end) {
            askings.truncate(askings.iter().rposition(|dream| self.came_to(end, dream).is_some()).map_or(0, |last| last + 1));
        }
        askings
    }

    /// Of all frames those that weren't dreamt: a clock that stands still while she dreams.
    pub fn played(&self) -> u64 {
        self.frames - self.dreamt
    }

    /// Whether it is time to learn anew what is worth holding.
    pub fn learns_next(&self) -> bool {
        self.frames - self.learned_at > LEARN_EVERY.max(LEARN_FRAMES_A_PLACE * self.archive.places() as u64)
    }

    pub fn save(&self, id: Id) -> Result<&Save> {
        self.archive.find(id).with_context(|| format!("no save {}", id.0))
    }
}

#[cfg(test)]
impl World {
    /// As if dreams had told that getting on from one room to the other takes this.
    pub fn takes(&mut self, from: Point, end: Point, things: &[Thing]) {
        self.loans.entry(from).or_default().takes(end, things);
        self.learn_needs();
    }
}

#[cfg(test)]
mod tests {

    use super::*;
    use crate::lend::Thing;
    use crate::counts::{Entry, Held, Kind};
    use crate::dreams::Again;
    use crate::keep::Visit;
    use crate::play::Sights;
    use crate::roads::{Gave, Holding, LastStep};

    fn find(world: &mut World, length: u64, parent: Id, place: Place, now: Vec<u8>) {
        let save = Save {
            place, visit: Visit { held: world.archive.hoard.held(&now).into(), length }, parent, position: [0, 0], look: Some(0), at: 0, tries: 0, ground: Id(0),
            before: None, came_in: None, gave: BTreeSet::new(), state: Packed::default(),
        };
        world.found(&save.clone(), Vec::new(), save, &now);
    }

    fn cell(at: u64) -> Place {
        Place::Scroll { room: [0, 0], cell: [at as i64, 0], pushed: None }
    }

    #[test]
    fn the_way_into_a_room_is_that_of_somebody_who_came_from_hers() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        let steps_there = Some((Move::down(3), 3));
        // In the first and the last cell of the room, and of two others in between
        for (id, cell, before, pushed) in [(1, [16, -30], [0, -2], None), (2, [31, -16], [0, -2], None), (3, [18, -20], [2, -2], None), (4, [19, -20], [0, -2], steps_there)] {
            find(&mut world, id, Id(0), Place::Scroll { room: [1, -2], cell, pushed }, vec![0; 4]);
            let last = world.archive.newest();
            let save = world.archive.all_mut().find(|(its, _)| *its == last).unwrap().1;
            (save.before, save.came_in) = (Some(before), Some(Entrance { by: last, position: cell, state: Packed::default() }));
        }
        let mut dice = Dice::new(&[1]);
        let mut ways = |room, from| (0..99).filter_map(|_| world.way_into(room, from, &mut dice)).map(|(entrance, cell)| (entrance.position, cell)).collect::<BTreeSet<_>>();
        assert_eq!(ways([1, -2], [0, -2]), [[16, -30], [31, -16]].map(|cell| (cell, cell)).into());
        assert!(ways([1, -2], [1, 1]).is_empty() && ways([0, -1], [0, -2]).is_empty());
    }

    #[test]
    fn it_learns_anew_after_a_while_that_grows_with_the_places() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        let learns = |world: &mut World, wait| { (world.learned_at, world.frames) = (3 * LEARN_EVERY, 3 * LEARN_EVERY + wait); world.learns_next() };
        assert!(!learns(&mut world, LEARN_EVERY) && learns(&mut world, LEARN_EVERY + 1));
        let places = LEARN_EVERY / LEARN_FRAMES_A_PLACE + 1;
        (1..=places).for_each(|at| find(&mut world, at, Id(1), cell(at), vec![0; 4]));
        assert!(!learns(&mut world, places * LEARN_FRAMES_A_PLACE) && learns(&mut world, places * LEARN_FRAMES_A_PLACE + 1));
        assert!(!learns(&mut world, 1));
        world.dreamt(vec![(Dream { frames: 2 * places * LEARN_FRAMES_A_PLACE, ..Dream::default() }, None)]);
        assert!(!world.learns_next(), "after many dreams she plays first");
    }

    #[test]
    fn who_is_untrue_goes_and_no_other() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        world.archive.rehoard(Hoard(vec![Entry { byte: 1, mask: 255, kind: Kind::Proven }, Entry { byte: 2, mask: 1, kind: Kind::Item }]), Vec::new());
        let save = |parent, place, held: [u8; 2]| Save {
            place, visit: Visit { held: held.into(), length: 1 }, parent: Id(parent), position: [0, 0], look: Some(0), at: 0, tries: 0, ground: Id(0),
            before: None, came_in: None, gave: BTreeSet::new(), state: Packed::default(),
        };
        let next_door = |cell| Place::Scroll { room: [1, 0], cell: [cell, 0], pushed: None };
        world.begin(save(0, cell(0), [0, 0]), &[0; 4]);
        for (parent, place, held) in [(1, next_door(0), [0, 0]), (2, next_door(1), [0, 0]), (2, Place::Beaten, [1, 0]), (3, Place::Beaten, [0, 1])] {
            let from = world.archive.find(Id(parent)).unwrap().clone();
            world.found(&from, vec![1], save(parent, place, held), &[0; 4]);
        }
        assert!(world.beaten == Some(Id(4)) && world.archive.find(Id(4)).is_some());
        let without = |untrue: &[u64]| {
            let mut world = world.clone();
            let gone = world.lose(&untrue.iter().map(|&id| Id(id)).collect());
            assert!(world.archive.saves().all(|(id, _)| world.lines.way(id).is_ok()));
            let ids = |ids: Vec<Id>| ids.into_iter().map(|id| id.0).collect::<Vec<_>>();
            (ids(gone), ids(world.archive.saves().map(|(id, _)| id).collect()), world.beaten, world.lines.len())
        };
        assert_eq!(without(&[]), (vec![], vec![1, 2, 3, 4, 5], Some(Id(4)), 5));
        assert_eq!(without(&[9]), without(&[]));
        assert_eq!(without(&[2]), (vec![2], vec![1, 3, 4, 5], Some(Id(4)), 5), "it is still on the way of others");
        assert_eq!(without(&[5]), (vec![5], vec![1, 2, 3, 4], Some(Id(4)), 4));
        assert_eq!(without(&[4, 5]), (vec![4, 5], vec![1, 2, 3], None, 3));
        assert_eq!(without(&[3, 4]), (vec![3, 4], vec![1, 2, 5], Some(Id(5)), 4));
    }

    #[test]
    fn what_went_as_something_else_came_was_given_and_her_line_remembers_it() {
        const KEY: ((usize, u8), Point) = ((1, 1), [0, 0]);
        let mut world = World::new(vec![0; 4], &[], 1000);
        world.archive.rehoard(Hoard([(1, 1, Kind::Item), (1, 2, Kind::Item), (2, 1, Kind::Won), (3, 255, Kind::Proven)].map(|(byte, mask, kind)| Entry { byte, mask, kind }).to_vec()), Vec::new());
        let holds = |held: [u8; 4], gave: &[((usize, u8), Point)]| Save {
            place: cell(0), visit: Visit { held: held.into(), length: 1 }, parent: Id(1), position: [0, 0], look: Some(0), at: 0, tries: 0, ground: Id(0),
            before: None, came_in: None, gave: gave.iter().copied().collect(), state: Packed::default(),
        };
        world.begin(holds([1, 0, 0, 9], &[]), &[0; 4]);
        let mut comes = |from: Save, to| world.line_goes_on(&from, Vec::new(), holds(to, &[])).1;
        let opened = comes(holds([1, 0, 0, 9], &[]), [0, 2, 0, 9]);
        assert_eq!((&opened.gave, opened.visit.held[0]), (&BTreeSet::from([KEY]), 0));
        assert_eq!(comes(opened.clone(), [0, 2, 1, 5]).gave, [KEY].into());
        assert!(comes(holds([1, 0, 0, 1], &[]), [0, 0, 0, 9]).gave.is_empty(), "it only went, as a supply came");
    }

    #[test]
    fn a_try_that_kept_nothing_shows_the_ways_from_its_start() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        let mut far = |came: &[Point]| {
            world.tried(Tried { came: came.to_vec(), ..Tried::default() });
            [1, 2].map(|room| world.roads.tries_to(&[LastStep::to(room, None)].into(), &Holding::default()).remove(&(room - 1)))
        };
        assert_eq!([far(&[[0, 0]]), far(&[])], [[None; 2]; 2]);
        assert_eq!(far(&[[0, 0], [1, 0], [2, 0]]), [Some(3), None], "nobody knows whether the second leads to the third");
    }

    #[test]
    fn whose_line_had_just_come_from_a_room_says_nothing_about_the_way_there() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        let mut price = |before| {
            world.tried(Tried { came: vec![[2, 0], [1, 0]], ..Tried::default() });
            (0..9).for_each(|_| { world.tried(Tried { before, came: vec![[2, 0]], ..Tried::default() }); });
            world.roads.tries_to(&[LastStep::to(1, None)].into(), &Holding::default())[&0]
        };
        assert!(price(Some([1, 0])) < price(None));
    }

    #[test]
    fn what_a_try_won_is_an_item_though_no_save_of_it_is_kept_and_what_a_game_over_undoes_is_none() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        let mut items = |[before, after]: [u8; 2], room| {
            world.tried(Tried { memories: Some(Memories { before: vec![0, before, 0, 0], after: vec![0, after, 0, 0], room, screens: [0, 0] }), ..Tried::default() });
            world.worth_holding(&world.evidence).items().count()
        };
        (1..200).for_each(|_| assert_eq!(items([0, 0], Some([0, 0])), 0));
        assert_eq!([items([0, 1], Some([0, 0])), items([1, 0], None)], [8, 0]);
    }

    #[test]
    fn a_counted_pickup_also_confirms_the_fight_that_awarded_it() {
        let mut world = World::new(vec![0; 2], &[], 100);
        let item = Entry { byte: 0, mask: 255, kind: Kind::Item };
        let hits = Entry { byte: 1, mask: 255, kind: Kind::Up };
        let room = [0, 0];
        world.archive.rehoard(Hoard(vec![item, hits]), Vec::new());
        world.pushed = vec![Pushed { room, number: Move { byte: 1, rises: true }, leaves: vec![(0, 3, 2)], signs: vec![], at: Some(5), from: None }];
        world.roads.things.insert((0, 255));
        world.tried(Tried { held: vec![1, 4], began: vec![1, 4], most: vec![2, 4], came: vec![room], ..Tried::default() });
        assert_eq!(world.roads.times_won(To::Won(0, 255)), 1);
        assert_eq!(world.roads.times_won(To::Step(hits)), 1);

        world.roads.things.insert((0, 1));
        let began = vec![0, 4];
        let mut sights = Sights::of(&began);
        sights.read(&vec![1, 4]);
        sights.read(&vec![2, 4]);
        assert_eq!(sights.most, vec![2, 4]);
        assert_eq!(sights.seen_bits, vec![3, 4]);
        let won = world.tried(Tried { held: vec![0, 4], began, most: sights.most, seen_bits: sights.seen_bits, came: vec![room], ..Tried::default() });
        assert!(won.contains(&Goal::from(Thing { byte: 0, bits: 1, least: 1 })));
        assert_eq!(world.roads.times_won(To::Won(0, 255)), 3);
    }

    #[test]
    fn what_a_try_won_counts_as_every_try_does_though_no_save_of_it_is_kept() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        let entry = |byte, mask, kind| Entry { byte, mask, kind };
        world.archive.rehoard(Hoard(vec![entry(1, 1, Kind::Item), entry(2, 255, Kind::Proven), entry(3, 255, Kind::Item)]), Vec::new());
        world.roads.things = [(1, 1), (2, 255), (3, 1), (3, 4)].into();
        let mut tried = |most: Held| {
            world.tried(Tried { held: vec![0; 3], began: vec![0; 3], came: vec![[0, 0]], most, ..Tried::default() });
            [To::Won(1, 1), To::Won(2, 255), To::Won(3, 1), To::Won(3, 4)].map(|thing| {
                let is_known = world.roads.won_from(thing).count() > 0;
                is_known.then(|| world.roads.tries_to(&[LastStep::to(0, Some(thing))].into(), &Holding::default())[&0])
            })
        };
        assert_eq!(tried(Vec::new()), [None; 4]);
        assert_eq!(tried(vec![1, 0, 0]), [Some(2), None, None, None], "two tries, of which one won: (2 + 2) / (1 + 1)");
        assert_eq!(tried(vec![0, 6, 5]), [Some(3), Some(1), Some(3), Some(3)], "six of an amount, an item bit by bit");
        assert_eq!((0..997).map(|_| tried(vec![1, 6, 5])).last(), Some([Some(2), Some(1), Some(2), Some(2)]), "it costs no more for being won again and again");
    }

    #[test]
    fn a_try_says_how_much_it_held_of_what_dreams_took_so_far_whatever_that_counts_as() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        let hoard = |kinds: &[Kind]| Hoard((0..).zip(kinds).map(|(byte, &kind)| Entry { byte, mask: 255, kind }).collect());
        let told_of = |world: &mut World, byte| {
            world.takes([byte as i64, 0], [9, 9], &[Thing { byte, bits: 255, least: 3 }]);
            world.dreamt(Vec::new());
        };
        let tried = |world: &mut World, held: Held| world.tried(Tried { held, came: vec![[0, 0], [1, 0]], ..Tried::default() });
        let mut noted = Vec::new();
        let by = |things: &[((usize, u8), u8)]| Holding::new(things.iter().copied());
        world.archive.rehoard(hoard(&[Kind::Proven, Kind::Item]), Vec::new());
        tried(&mut world, vec![5, 1]);
        noted.push(by(&[]));
        told_of(&mut world, 0);
        for kinds in [[Kind::Proven, Kind::Item], [Kind::Up, Kind::Item]] {
            world.archive.rehoard(hoard(&kinds), Vec::new());
            tried(&mut world, vec![5, 1]);
        }
        tried(&mut world, vec![0, 1]);
        noted.extend([by(&[((0, 255), 3)]), by(&[((0, 255), 0)])]);
        told_of(&mut world, 1);
        tried(&mut world, vec![5, 1]);
        noted.push(by(&[((0, 255), 3), ((1, 255), 1)]));
        world.archive.rehoard(hoard(&[Kind::Proven]), Vec::new());
        tried(&mut world, vec![5]);
        let mut roads = Roads::default().as_if_asked_for(BTreeSet::from([(0, 255), (1, 255)]));
        for (held, times) in noted.iter().zip([1, 2, 1, 1]).chain([(&noted[1], 1)]) {
            (0..times).for_each(|_| roads.ended(Stand { room: 0, before: None }, held, &Gave::new(), &[To::Room(1)]));
        }
        assert_eq!(world.roads, roads);
        assert_eq!(world.roads.holdings(), 4);
    }

    #[test]
    fn a_count_that_wins_raise_is_worth_holding_though_it_does_not_tell_who_won() {
        const ROOM: Point = [0, 0];
        let mut world = World::new(vec![0; 4], &[], 1000);
        let mut count = |times: i64, was: u8, is: u8| (0..times).for_each(|step| world.tally.count(&[0, was, 0, 0], &[0, is, 0, 0], Some([step % 2, 0])));
        count(10_000, 0, 0);
        count(50, 1, 2);
        count(1, 2, 1); // so it isn't on the list by its own right
        let is_item = |world: &World| world.worth_holding(&world.evidence).items().any(|item| (item.byte, item.mask) == (1, 255));
        assert!(!is_item(&world));

        let found = crate::dreams::Found { number: Move::down(2), marks: vec![(1, 3, 2), (3, 1, 1)], wins: 9, tries: 9, at: None, before: None, began: None };
        world.dreamt(vec![(Dream { found: vec![found.clone()], again: vec![Again { number: found.number, held: 2, failed: 0 }], ..Dream::default() }, None)]);
        assert!(is_item(&world));
        let has_level = |memory: [u8; 4]| crate::dreams::still_to_go(&world.pushed, ROOM, &memory).is_some();
        assert_eq!([[0, 5, 9, 1], [0, 2, 9, 0]].map(has_level), [false, true], "a killer by another count, and one who only has the count");

        world.tally.count(&[0, 0, 0, 1], &[0, 0, 0, 2], None);
        world.judged(world.evidence.clone(), None);
        assert_eq!(world.pushed[0].signs, [(1, 3, 2), (3, 1, 1)], "now both count something");
    }

    #[test]
    fn a_number_that_tells_her_row_is_no_fight_and_no_single_try_makes_one_of_a_health() {
        const ROW: usize = 0;
        const HEALTH: usize = 2;
        let mut world = World::new(vec![0; 4], &[], 1000);
        let found = [ROW, HEALTH].map(|byte| crate::dreams::Found { number: Move::down(byte), marks: vec![(1, 1, 1)], wins: 9, tries: 9, at: None, before: None, began: None });
        let again = found.iter().map(|one| Again { number: one.number, held: 2, failed: 0 }).collect();
        world.dreamt(vec![(Dream { found: found.to_vec(), again, ..Dream::default() }, None)]);
        let mut fights_after = |tries: std::ops::Range<u8>| {
            for step in tries {
                let up = step % 2;
                let row = 14 - (1 - up) + u8::from(step % 5 == 4); // where two rows meet the game may already tell the next
                let memories = Memories { before: vec![14 - up, 0, 91 - step, 0], after: vec![row, 0, 90 - step, 0], room: Some([0, 0]), screens: [0, i64::from(up) * 2 - 1] };
                world.tried(Tried { memories: Some(memories), ..Tried::default() });
            }
            world.judged(world.evidence.clone(), None);
            world.pushed.iter().map(|one| one.number.byte).collect::<Vec<_>>()
        };
        assert_eq!(fights_after(0..1), [ROW, HEALTH], "both came a row up with her, once");
        assert_eq!(fights_after(1..40), [HEALTH]);
    }

    #[test]
    fn a_name_that_no_longer_holds_counts_no_more_and_its_saves_stay() {
        let number = Move::down(2);
        let found = crate::dreams::Found { number, marks: vec![(1, 1, 1)], wins: 9, tries: 9, at: None, before: None, began: None };
        let asked = |held, failed| Dream { room: [0, 0], found: vec![found.clone(); held as usize], again: vec![Again { number, held, failed }], ..Dream::default() };
        let mut world = World::new(vec![0; 4], &[], 1000);
        world.dreamt(vec![(asked(2, 2), None)]);
        assert_eq!(world.pushed.len(), 1);
        for (id, left) in [(1, 90), (2, 50), (3, 60)] {
            find(&mut world, id, Id(id - 1), Place::Scroll { room: [0, 0], cell: [id as i64, 0], pushed: Some((number, left)) }, vec![0, 0, left, 0]);
        }
        let split = |world: &World| world.archive.split_by_numbers();
        assert_eq!(split(&world), 3);
        world.dreamt(vec![(asked(0, 9999), None)]);
        assert_eq!((world.pushed.len(), split(&world), world.archive.saves().count()), (0, 0, 3));
    }

    #[test]
    fn once_tries_show_that_a_number_is_no_fight_nobody_keeps_a_place_by_it_though_nobody_dreams() {
        let number = Move::down(0);
        let found = crate::dreams::Found { number, marks: vec![(1, 1, 1)], wins: 9, tries: 9, at: None, before: None, began: None };
        let mut world = World::new(vec![0; 4], &[], 1000);
        world.dreamt(vec![(Dream { found: vec![found], again: vec![Again { number, held: 2, failed: 0 }], ..Dream::default() }, None)]);
        find(&mut world, 1, Id(0), Place::Scroll { room: [0, 0], cell: [0, 0], pushed: Some((number, 9)) }, vec![9, 0, 0, 0]);
        let told = |world: &World| [world.pushed.len(), world.archive.split_by_numbers(), world.archive.len()];
        assert_eq!(told(&world), [1, 1, 1]);
        for _ in 0..40 {
            let came_up_with_her = Memories { before: vec![13, 0, 0, 0], after: vec![14, 0, 0, 0], room: Some([0, 0]), screens: [0, 1] };
            world.tried(Tried { memories: Some(came_up_with_her), ..Tried::default() });
        }
        world.judged(world.evidence.clone(), None);
        assert_eq!(told(&world), [0, 0, 1]);
    }

    #[test]
    fn whoever_is_in_the_midst_of_a_fight_stays_there_while_others_walk_into_new_rooms() {
        const HERE: Point = [0, 0];
        const ELSEWHERE: Point = [9, 9];
        const CLOCK: usize = 0;
        let found = |byte| crate::dreams::Found { number: Move::down(byte), marks: vec![(1, 1, 1)], wins: 9, tries: 9, at: Some(0), before: None, began: None };
        let asked = |room, sure: &[usize], once: &[usize]| Dream { room, found: sure.iter().chain(once).map(|&byte| found(byte)).collect(), again: sure.iter().map(|&byte| Again { number: Move::down(byte), held: 2, failed: 0 }).collect(), ..Dream::default() };
        let mut world = World::new(vec![0; 4], &[CLOCK], 1000);
        world.rooms.insert(HERE, 0);
        world.dreamt(vec![(asked(HERE, &[2], &[3, CLOCK]), None)]);
        assert_eq!(world.pushed.iter().map(|one| one.number.byte).collect::<Vec<_>>(), [2, 3]);
        for (id, left) in [(1, 90), (2, 50)] {
            find(&mut world, id, Id(id - 1), Place::Scroll { room: HERE, cell: [0, 0], pushed: Some((Move::down(3), left)) }, vec![0, 0, 0, left]);
        }
        let again = |held, failed| Dream { again: vec![Again { number: Move::down(2), held, failed }], ..asked(HERE, &[], &[]) };
        world.dreamt(vec![(again(0, 20), None)]);
        assert_eq!((goals::rooms_wanted(&world).len(), world.archive.split_by_numbers()), (0, 2), "what made it an end is doubted, and she keeps her place");
        world.dreamt(vec![(again(20, 0), None)]);
        world.rooms.insert(ELSEWHERE, 1);
        world.dreamt(vec![(asked(ELSEWHERE, &[CLOCK], &[3]), None)]);
        assert_eq!(world.archive.split_by_numbers(), 2);
        world.dreamt(vec![(asked(ELSEWHERE, &[2], &[]), None)]);
        assert_eq!(world.archive.split_by_numbers(), 0, "that is an end, and she reached it");
    }

    #[test]
    fn a_clock_never_counts_whatever_dreams_say() {
        let number = Move::down(2);
        let found = crate::dreams::Found { number, marks: vec![(1, 1, 1)], wins: 9, tries: 9, at: None, before: None, began: None };
        let named = |clocks: &[usize]| {
            let mut world = World::new(vec![0; 4], clocks, 1000);
            world.dreamt(vec![(Dream { found: vec![found.clone()], again: vec![Again { number, held: 2, failed: 0 }], ..Dream::default() }, None)]);
            world.pushed.len()
        };
        assert_eq!([named(&[]), named(&[2])], [1, 0]);
    }
}
