//! All a run knows. Its file holds this and nothing else of what happened (file.rs): what isn't kept here is forgotten.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use anyhow::{Context, Result};
use rustc_hash::{FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};

use crate::archive::{Archive, Entrance, Save};
use crate::counts::{learned, level, sure_entries, Entry, Held, Hoard, Pickups, Tally};
use crate::dreams::{bosses, read_of_any_time, Again, Boss, Dream, Known};
use crate::goals;
use crate::lend::Thing;
use crate::lines::{Id, Lines};
use crate::packed::{in_order, Packed};
use crate::place::{Place, Point};
use crate::roads::{Compared, Far, Price, Roads, Stand, To};
use crate::supplies::Evidence;

const LEARN_EVERY: u64 = 1_000_000; // frames between looks at what is worth holding, at least
const LEARN_FRAMES_A_PLACE: u64 = 250; // each costs a read of every save, so the wait grows with them

/// The memory of a save and of the one it came from.
pub struct Memories {
    pub before: Vec<u8>,
    pub now: Vec<u8>,
}

/// What another run had learnt of the game, for one that begins from its saves.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Learnt {
    pub tally: Tally,
    pub pickups: Pickups,
    pub evidence: Evidence,
    /// played: 0, for the new run has played nowhere
    pub dreams: Vec<Dream>,
    /// Saves it made beside those handed over
    pub made: u64,
}

/// What a try showed beside its saves.
#[derive(Clone, Debug, Default)]
pub struct Tried {
    pub start: Id,
    /// Where it stood in its room; None: in none
    pub spot: Option<Point>,
    /// archive.rs's Save::before, of the start
    pub before: Option<Point>,
    /// What the start held: a better save may have taken its place since
    pub held: Held,
    /// Its start was drawn from those who go toward a goal
    pub for_a_goal: bool,
    pub frames: u64,
    /// It came to nothing, not even to another spot
    pub stayed: bool,
    pub acquired: Vec<(u32, u8)>,
    pub in_play: Vec<u32>,
    /// Rooms it came to, whether or not a save was kept there: its start's, then in the order first seen, each once. The room a game over puts
    /// her back in counts like one behind a door.
    /// So they tell ways from the start only: there, back and on to a third room reads like from there to the third.
    pub came: Vec<Point>,
    /// Of each entry of the hoard, the bits it rose by over what the start had, whether or not a save was kept there; empty: none
    pub won: Held,
}

/// Where a dream begins.
pub struct Beginning {
    pub state: Packed,
    pub position: Point,
    /// The presses that lead from there into the room; none: it is in the room
    pub way_in: Vec<u8>,
}

/// When some save first had each bit of the memory set, in frames of the run: people ask (show.rs), and the saves that had it first are long gone.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Firsts {
    seen: Vec<u8>,
    at: BTreeMap<(usize, u8), u64>,
}

impl Firsts {
    fn see(&mut self, memory: &[u8], frames: u64) {
        self.seen.resize(memory.len(), 0);
        for (byte, (seen, now)) in self.seen.iter_mut().zip(memory).enumerate().filter(|(_, (seen, now))| **now & !**seen != 0) {
            (0..8).map(|bit| 1 << bit).filter(|bit| now & !*seen & bit != 0).for_each(|bit| { self.at.insert((byte, bit), frames); });
            *seen |= now;
        }
    }

    /// When the first of these bits was set.
    pub fn of(&self, byte: usize, mask: u8) -> Option<u64> {
        self.at.range((byte, 0)..=(byte, 255)).filter(|((_, bit), _)| mask & bit != 0).map(|(_, &frames)| frames).min()
    }
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct World {
    pub archive: Archive,
    pub lines: Lines,
    pub firsts: Firsts,
    pub tally: Tally,
    pub pickups: Pickups,
    pub evidence: Evidence,
    /// All that ever counted as items. Only a new one is worth learning anew at once: a byte at the limit of what an item may do drops out and comes back with
    /// every other save (it once took half of a run).
    #[serde(default)]
    were_items: BTreeSet<Entry>,
    pub known: Known,
    #[serde(deserialize_with = "read_of_any_time")]
    pub dreams: Vec<Dream>,
    /// Of files from before there was one way of dreaming (take_lendings)
    #[serde(default, skip_serializing)]
    lendings: Vec<Dream>,
    pub bosses: Vec<Boss>,
    /// By every try, whether or not a save was kept where it came to or of what it won: where the crowd has long been, nothing new is
    pub roads: Roads,
    /// By byte and mask: how much of it kept saves gained on the way from the save they came from, and in which room they then stood
    #[serde(serialize_with = "in_order")]
    pub gained: FxHashMap<(u32, u8), BTreeMap<Point, u64>>,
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
    learned_at: u64,
    learn_now: bool,
}

impl World {
    pub fn new(origin: Vec<u8>, clocks: &[u32], budget: usize) -> Self {
        World {
            archive: Archive::new(budget),
            lines: Lines::default(),
            firsts: Firsts::default(),
            tally: Tally::new(origin),
            pickups: Pickups::new(clocks),
            evidence: Evidence::default(),
            were_items: BTreeSet::new(),
            known: Known::default(),
            dreams: Vec::new(),
            lendings: Vec::new(),
            bosses: Vec::new(),
            roads: Roads::default(),
            gained: FxHashMap::default(),
            rooms: FxHashMap::default(),
            frames: 0,
            dreamt: 0,
            tries: 0,
            tries_for_goals: 0,
            made: 0,
            beaten: None,
            learned_at: 0,
            learn_now: false,
        }
    }

    /// Before the first save.
    pub fn learnt(&mut self, Learnt { tally, pickups, evidence, dreams, made }: Learnt) {
        self.roads.things = goals::taken(&dreams);
        (self.tally, self.pickups, self.evidence, self.dreams, self.made) = (tally, pickups, evidence, dreams, made);
        self.name_bosses();
        self.count_by(self.worth_holding(&self.evidence), Vec::new());
    }

    fn count_by(&mut self, hoard: Hoard, held: Vec<Held>) {
        self.were_items.extend(hoard.items());
        self.archive.rehoard(hoard, held);
    }

    /// Whether something counts as an item that never did: each is new once.
    fn has_new_item(&mut self) -> bool {
        let items = sure_entries(&self.tally, &self.pickups, &self.bosses, &self.evidence.proven());
        items.into_iter().filter(|&item| self.were_items.insert(item)).count() > 0
    }

    pub fn tried(&mut self, tried: Tried) {
        self.frames += tried.frames;
        self.tries += 1;
        self.tries_for_goals += u64::from(tried.for_a_goal);
        let came: Vec<u32> = tried.came.iter().map(|&room| {
            let next = self.rooms.len() as u32;
            *self.rooms.entry(room).or_insert(next)
        }).collect();
        if let Some((&from, others)) = came.split_first() {
            let hoard = &self.archive.hoard;
            let held = goals::holding(&self.roads.things, level, hoard, &tried.held);
            let rose = || hoard.0.iter().zip(&tried.won);
            let did_rise = |&&(byte, bits): &&(usize, u8)| bits != 255 && rose().any(|(entry, rose)| entry.byte as usize == byte && rose & bits != 0);
            let taken = self.roads.things.iter().filter(did_rise).map(|&(byte, bits)| To::Won(byte, bits));
            let won: BTreeSet<To> = rose().flat_map(|(entry, &bits)| goals::won(entry, bits)).chain(taken).collect();
            let stand = Stand { room: from, spot: tried.spot.unwrap_or_default(), before: tried.before.and_then(|room| self.rooms.get(&room).copied()) };
            self.roads.ended(stand, &held, &others.iter().map(|&room| To::Room(room)).chain(won).collect::<Vec<_>>());
        }
        self.archive.tried(tried.start, tried.came.first().copied(), tried.frames, tried.stayed);
        if !tried.acquired.is_empty() || !tried.in_play.is_empty() {
            self.pickups.see(&tried.acquired, &tried.in_play);
            self.learn_now |= self.has_new_item();
        }
        self.archive.trim(&self.bosses, tried.start);
    }

    /// Another list of what is worth holding, and how much of it each save has that the archive compares (Archive::compared); None: the list is the old one.
    pub fn judged(&mut self, evidence: Evidence, anew: Option<(Hoard, Vec<Held>)>) {
        self.evidence = evidence;
        (self.learned_at, self.learn_now) = (self.frames, false);
        self.name_bosses(); // by the tally of now, as who reads the file does
        if let Some((hoard, held)) = anew {
            self.count_by(hoard, held);
        }
    }

    pub fn dreamt(&mut self, dreams: Vec<Dream>) {
        let frames: u64 = dreams.iter().map(|dream| dream.frames).sum();
        (self.frames, self.dreamt) = (self.frames + frames, self.dreamt + frames);
        self.roads.things.extend(goals::taken(&dreams)); // from here on tries say how much they held of it
        self.dreams.extend(dreams);
        self.name_bosses();
        self.archive.forget_bosses(&self.bosses);
    }

    pub fn name_bosses(&mut self) {
        self.bosses = bosses(&self.dreams, |byte| self.tally.counts(byte));
    }

    /// Of a file from before there was one way of dreaming: three took turns, whichever had spent fewer frames, and no name was asked again. Its bosses count until they fail.
    pub fn take_lendings(&mut self) {
        let lendings = std::mem::take(&mut self.lendings).into_iter().map(|lending| (0, lending.of_before()));
        let dreams = std::mem::take(&mut self.dreams).into_iter().map(|dream| (1 + usize::from(dream.tries.is_some()), dream));
        let mut spent = [0; 3];
        let mut all: Vec<(u64, Dream)> = lendings.chain(dreams).map(|(way, dream)| { spent[way] += dream.frames; (spent[way], dream) }).collect();
        all.sort_by_key(|(spent, _)| *spent);
        self.dreams = all.into_iter().map(|(_, dream)| dream).collect();
        for boss in &self.bosses {
            let named = self.dreams.iter_mut().rfind(|dream| dream.room == boss.room && dream.found.iter().any(|found| found.number == boss.health));
            named.into_iter().for_each(|dream| dream.again.push(Again { number: boss.health, held: 1, failed: 0 }));
        }
    }

    /// Of a file from when a dream could take a room for the one beside it. One where somebody stood is there, and no goal any more.
    pub fn forget_unseen_ends(&mut self) {
        let World { dreams, rooms, .. } = self;
        dreams.iter_mut().for_each(|dream| dream.ends.retain(|end| rooms.contains_key(&end.room)));
    }

    /// Of a file from before tries were noted by what dreams took: they were by all that counted at the time.
    pub fn note_by_what_dreams_took(&mut self) {
        self.roads = self.roads.as_if_asked_for(goals::taken(&self.dreams));
    }

    /// By all that is known, and evidence.
    pub fn worth_holding(&self, evidence: &Evidence) -> Hoard {
        learned(&self.tally, &self.pickups, &self.bosses, &evidence.proven(), &evidence.junk())
    }

    /// The number of the room, and the spot in it.
    pub fn where_in(&self, place: &Place) -> Option<(u32, Point)> {
        Some((*self.rooms.get(&place.room()?)?, place.cell()?))
    }

    /// Of the way from there, for who holds this. None: there is none.
    pub fn price(&self, far: &Far, (room, spot): (u32, Point), her: &mut Compared) -> Option<Price> {
        Some(self.roads.price(far.get(&room)?, room, spot, her))
    }

    /// A save the run begins from.
    pub fn begin(&mut self, presses: Vec<u8>, save: Save, memory: &[u8]) {
        let id = self.lines.begin(presses, save.state.clone());
        self.firsts.see(memory, self.frames);
        self.keep(id, save, memory);
    }

    /// A save that a try from another came to, by these presses. Who got lost is none.
    pub fn found(&mut self, from: &Save, presses: Vec<u8>, mut save: Save, Memories { before, now }: &Memories) -> Option<Id> {
        self.firsts.see(now, self.frames);
        if save.place == Place::Lost {
            self.tally.count(before, now, None);
            return None;
        }
        let (place, parent) = (save.place, save.parent);
        let id = self.lines.go_on(parent, presses);
        save.came_in = if from.place.room() == place.room() { from.came_in.clone() } else { Some(Entrance { by: id, position: from.position, state: from.state.clone() }) };
        // What is worth holding is learnt from the awake alone: who sleeps changes no try but a goal's.
        if !self.keep(id, save, now) {
            return Some(id);
        }
        if let Some(room) = place.room() {
            self.tally.count(before, now, Some(room));
            for entry in self.archive.hoard.0.iter().filter(|entry| entry.read(now) > entry.read(before)) {
                let units = if entry.is_amount() { entry.read(now) - entry.read(before) } else { 1 };
                *self.gained.entry((entry.byte, entry.mask)).or_default().entry(room).or_default() += u64::from(units);
            }
            self.learn_now |= self.pickups.rose(before, now) && self.has_new_item();
        }
        Some(id)
    }

    /// Whether it is kept, and awake.
    fn keep(&mut self, id: Id, save: Save, memory: &[u8]) -> bool {
        let is_end = save.place == Place::Beaten;
        if !self.archive.offer(id, Save { at: self.frames, ..save }) {
            return false;
        }
        self.made += 1;
        if is_end {
            self.beaten.get_or_insert(id);
        }
        self.known.see(memory);
        true
    }

    /// Forgets the ways to saves that are gone. No try may be at play: its start may be gone by now.
    pub fn forget_the_dead(&mut self) {
        self.lines.keep(self.archive.with_sleepers().map(|(id, _)| id).chain(self.beaten));
    }

    /// Of each living save, and of those that lines came into their rooms from.
    pub fn states(&self) -> impl Iterator<Item = (Id, &Packed)> {
        let before = |entrance: &Entrance| self.lines.leg(entrance.by).expect("a living save's way is known").parent;
        self.archive.with_sleepers().flat_map(move |(id, save)| [(id, &save.state)].into_iter().chain(save.came_in.iter().map(move |entrance| (before(entrance), &entrance.state))))
    }

    /// The buttons to these saves don't lead to what they were. The living among them go, and are returned; whoever came from one and is what she was stays.
    pub fn lose(&mut self, untrue: &FxHashSet<Id>) -> Vec<Id> {
        let gone: Vec<Id> = self.archive.with_sleepers().map(|(id, _)| id).filter(|id| untrue.contains(id)).collect();
        if !gone.is_empty() {
            self.archive.lose(&gone);
            self.beaten = self.archive.with_sleepers().find(|(_, save)| save.place == Place::Beaten).map(|(id, _)| id);
            self.forget_the_dead();
        }
        gone
    }

    /// Gives a world read from a file what follows from its lines: the states, and how each living save looks, in their order.
    pub fn give_back(&mut self, states: &FxHashMap<Id, Packed>, looks: Vec<i64>) -> Result<()> {
        for ((id, save), look) in self.archive.all_mut().zip(looks) {
            (save.state, save.look, save.parent) = (states[&id].clone(), look, self.lines.leg(id)?.parent);
            if let Some(entrance) = &mut save.came_in {
                entrance.state = states[&self.lines.leg(entrance.by)?.parent].clone();
            }
        }
        Ok(())
    }

    /// The save as the start of a dream.
    pub fn stands(&self, id: Id) -> Result<Beginning> {
        let save = self.save(id)?;
        Ok(Beginning { state: save.state.clone(), position: save.position, way_in: Vec::new() })
    }

    /// The save from which its line came into its room, and the buttons that led in; the save itself where the line began in the room.
    pub fn comes_in(&self, id: Id) -> Result<Beginning> {
        match &self.save(id)?.came_in {
            Some(Entrance { by, position, state }) => Ok(Beginning { state: state.clone(), position: *position, way_in: self.lines.leg(*by)?.presses.clone() }),
            None => self.stands(id),
        }
    }

    /// A copy of as much of it as goals::going looks at.
    pub fn for_who_goes(&self) -> World {
        let World { archive, bosses, roads, gained, rooms, frames, dreamt, tries, .. } = self;
        let dreams = self.dreams.iter().map(|Dream { room, tries, frames, ends, .. }| Dream { room: *room, tries: *tries, frames: *frames, ends: ends.clone(), ..Dream::default() }).collect();
        let (archive, bosses, roads) = (archive.clone(), bosses.clone(), roads.clone());
        World { archive, bosses, roads, gained: gained.clone(), rooms: rooms.clone(), dreams, frames: *frames, dreamt: *dreamt, tries: *tries, ..World::new(Vec::new(), &[], 0) }
    }

    /// The askings of room that tell what coming from there to end costs. Once somebody stands in the end nobody is told of coming there: then those up to the last who came.
    pub fn asked_for(&self, end: Point, room: Point) -> Vec<&Dream> {
        let mut askings: Vec<&Dream> = self.dreams.iter().filter(|dream| dream.room == room && dream.tries.is_some()).collect();
        if self.rooms.contains_key(&end) {
            askings.truncate(askings.iter().rposition(|dream| dream.came_to(end).is_some()).map_or(0, |last| last + 1));
        }
        askings
    }

    /// The rooms where it is won, and how much of it was: where kept saves gained it, and none yet in the room of a boss who dies of it only in dreams.
    pub fn gained_in(&self, thing: &Thing) -> BTreeMap<Point, u64> {
        let gives = |byte: usize, bits: u8| byte == thing.byte && if thing.is_amount() { bits == 255 } else { bits & thing.bits != 0 };
        let dreamt = self.bosses.iter().filter(|boss| boss.death.iter().any(|&(byte, bits, now)| gives(byte, bits & now))).map(|boss| (boss.room, 0));
        let mut rooms: BTreeMap<Point, u64> = dreamt.collect();
        for (room, units) in self.gained.iter().filter(|((byte, mask), _)| gives(*byte as usize, *mask)).flat_map(|(_, rooms)| rooms) {
            *rooms.entry(*room).or_default() += units;
        }
        rooms
    }

    /// Whether it is time to learn anew what is worth holding.
    pub fn learns_next(&self) -> bool {
        self.learn_now || self.frames - self.learned_at > LEARN_EVERY.max(LEARN_FRAMES_A_PLACE * self.archive.places() as u64)
    }

    pub fn save(&self, id: Id) -> Result<&Save> {
        self.archive.find(id).with_context(|| format!("no save {}", id.0))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::lend::End;
    use crate::counts::{Entry, Kind};
    use crate::dreams::Move;
    use crate::keep::Visit;
    use crate::roads::{Holding, LastStep};

    #[test]
    fn the_first_time_of_a_bit_stays() {
        let mut firsts = Firsts::default();
        [(5, [0, 1]), (6, [2, 1]), (7, [6, 0]), (8, [2, 1])].into_iter().for_each(|(frames, memory)| firsts.see(&memory, frames));
        assert_eq!([(0, 2), (0, 4), (0, 6), (0, 8), (1, 255)].map(|(byte, mask)| firsts.of(byte, mask)), [Some(6), Some(7), Some(6), None, Some(5)]);
    }

    /// A save of a world of 4 bytes, the second of which its try took from before to now.
    fn saved(world: &mut World, length: u64, place: Place, [before, now]: [u8; 2]) {
        find(world, length, Id(1), place, [vec![0, before, 0, 0], vec![0, now, 0, 0]]);
    }

    fn find(world: &mut World, length: u64, parent: Id, place: Place, [before, now]: [Vec<u8>; 2]) {
        let save = Save {
            place, visit: Visit { held: world.archive.hoard.held(&now), length }, parent, position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, stayed: 0, found: 0, ground: Id(0),
            before: None, came_in: None, state: Packed::default(),
        };
        world.found(&save.clone(), Vec::new(), save, &Memories { before, now });
    }

    fn cell(at: u64) -> Place {
        Place::Scroll { room: [0, 0], cell: [at as i64, 0], health: None }
    }

    const SAVES: u64 = 200;

    /// A world of SAVES saves in which the second byte rose at a pickup.
    fn with_a_pickup() -> World {
        let mut world = World::new(vec![0; 4], &[], 1000);
        (1..SAVES).for_each(|id| saved(&mut world, id, cell(id), [0, 0]));
        world.tried(Tried { acquired: vec![(1, 1)], ..Tried::default() });
        world
    }

    #[test]
    fn who_is_untrue_goes_and_no_other() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        world.archive.rehoard(Hoard(vec![Entry { byte: 1, mask: 255, kind: Kind::Proven }, Entry { byte: 2, mask: 1, kind: Kind::Item }]), Vec::new());
        let save = |parent, place, held| Save {
            place, visit: Visit { held, length: 1 }, parent: Id(parent), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, stayed: 0, found: 0, ground: Id(0),
            before: None, came_in: None, state: Packed::default(),
        };
        let next_door = |cell| Place::Scroll { room: [1, 0], cell: [cell, 0], health: None };
        world.begin(Vec::new(), save(0, cell(0), vec![0, 0]), &[0; 4]);
        for (parent, place, held) in [(1, next_door(0), vec![0, 0]), (2, next_door(1), vec![0, 0]), (2, Place::Beaten, vec![1, 0]), (3, Place::Beaten, vec![0, 1])] {
            let from = world.archive.find(Id(parent)).unwrap().clone();
            world.found(&from, vec![1], save(parent, place, held), &Memories { before: vec![0; 4], now: vec![0; 4] });
        }
        assert!(world.beaten == Some(Id(4)) && world.archive.get(Id(4)).is_none() && world.archive.find(Id(4)).is_some(), "she sleeps");
        let without = |untrue: &[u64]| {
            let mut world = world.clone();
            let gone = world.lose(&untrue.iter().map(|&id| Id(id)).collect());
            assert!(world.archive.with_sleepers().all(|(id, _)| world.lines.way(id).is_ok()));
            let ids = |ids: Vec<Id>| ids.into_iter().map(|id| id.0).collect::<Vec<_>>();
            (ids(gone), ids(world.archive.with_sleepers().map(|(id, _)| id).collect()), world.beaten, world.lines.len())
        };
        assert_eq!(without(&[]), (vec![], vec![1, 2, 3, 5, 4], Some(Id(4)), 5));
        assert_eq!(without(&[9]), without(&[]));
        assert_eq!(without(&[2]), (vec![2], vec![1, 3, 5, 4], Some(Id(5)), 5), "it is still on the way of others");
        assert_eq!(without(&[5]), (vec![5], vec![1, 2, 3, 4], Some(Id(4)), 4));
        assert_eq!(without(&[4, 5]), (vec![5, 4], vec![1, 2, 3], None, 3));
        assert_eq!(without(&[3, 4]), (vec![3, 4], vec![1, 2, 5], Some(Id(5)), 4));
    }

    #[test]
    fn a_new_item_is_learned_with_the_first_save_that_holds_it() {
        let mut world = with_a_pickup();
        assert!(!world.learn_now, "nobody holds it yet");
        saved(&mut world, SAVES + 1, cell(SAVES + 1), [0, 1]);
        assert!(world.learn_now);
    }

    #[test]
    fn a_byte_at_the_limit_of_what_an_item_may_do_hurries_nobody_twice() {
        let mut world = with_a_pickup();
        let (mut came_and_went, mut hurried) = (0, 0);
        for id in SAVES + 1..4 * SAVES {
            let was = world.archive.hoard.items().count();
            saved(&mut world, id, cell(id), [0, u8::from(was > 0 || id == SAVES + 1)]);
            hurried += usize::from(world.learn_now);
            let hoard = world.worth_holding(&Evidence::default());
            came_and_went += usize::from(hoard.items().count() != was);
            let held = vec![vec![0; hoard.0.len()]; world.archive.compared().len()];
            world.judged(Evidence::default(), Some((hoard, held)));
        }
        assert!(came_and_went > 4, "{came_and_went}");
        assert_eq!(hurried, 1);
    }

    #[test]
    fn an_item_gone_again_before_anybody_looked_hurries_nobody_twice() {
        let mut world = with_a_pickup();
        saved(&mut world, SAVES + 1, cell(SAVES + 1), [0, 1]);
        world.judged(Evidence::default(), None);
        saved(&mut world, SAVES + 2, cell(SAVES + 2), [0, 1]);
        assert!(!world.learn_now);
    }

    #[test]
    fn a_try_that_kept_nothing_shows_the_ways_from_its_start() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        let mut far = |came: &[Point]| {
            world.tried(Tried { came: came.to_vec(), ..Tried::default() });
            [1, 2].map(|room| world.roads.tries_to(&[((room, None), LastStep::default())].into(), &Holding::default()).remove(&(room - 1)))
        };
        assert_eq!([far(&[[0, 0]]), far(&[])], [[None; 2]; 2]);
        assert_eq!(far(&[[0, 0], [1, 0], [2, 0]]), [Some(3), None], "nobody knows whether the second leads to the third");
    }

    #[test]
    fn whose_line_had_just_come_from_a_room_says_nothing_about_the_way_there() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        let mut price = |before| {
            world.tried(Tried { came: vec![[2, 0], [1, 0]], ..Tried::default() });
            (0..9).for_each(|_| world.tried(Tried { before, came: vec![[2, 0]], ..Tried::default() }));
            world.roads.tries_to(&[((1, None), LastStep::default())].into(), &Holding::default())[&0]
        };
        assert!(price(Some([1, 0])) < price(None));
    }

    #[test]
    fn what_a_game_over_undoes_is_no_item() {
        let mut world = with_a_pickup();
        saved(&mut world, SAVES + 1, Place::Lost, [1, 0]);
        assert_eq!(world.archive.len(), SAVES as usize - 1, "who is lost isn't kept");
        saved(&mut world, SAVES + 2, cell(SAVES + 2), [0, 1]);
        assert!(!world.learn_now);
    }

    #[test]
    fn what_a_try_won_counts_as_every_try_does_though_no_save_of_it_is_kept() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        let entry = |byte, mask, kind| Entry { byte, mask, kind };
        world.archive.rehoard(Hoard(vec![entry(1, 1, Kind::Item), entry(2, 255, Kind::Proven), entry(3, 255, Kind::Item)]), Vec::new());
        let mut tried = |won: Held| {
            world.tried(Tried { held: vec![0; 3], came: vec![[0, 0]], won, ..Tried::default() });
            [To::Won(1, 1), To::Won(2, 255), To::Won(3, 1), To::Won(3, 4)].map(|thing| {
                let is_known = world.roads.won_from(thing).count() > 0;
                is_known.then(|| world.roads.tries_to(&[((0, Some(thing)), LastStep::default())].into(), &Holding::default())[&0])
            })
        };
        assert_eq!(tried(Vec::new()), [None; 4]);
        assert_eq!(tried(vec![1, 0, 0]), [Some(2), None, None, None], "two tries, of which one won: (2 + 2) / (1 + 1)");
        assert_eq!(tried(vec![0, 6, 5]), [Some(3), Some(3), Some(3), Some(3)], "an amount as one, an item bit by bit");
        assert_eq!((0..997).map(|_| tried(vec![1, 6, 5])).last(), Some([Some(2); 4]), "it costs no more for being won again and again");
    }

    #[test]
    fn a_try_says_how_much_it_held_of_what_dreams_took_so_far_whatever_that_counts_as() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        let hoard = |kinds: &[Kind]| Hoard((0..).zip(kinds).map(|(byte, &kind)| Entry { byte, mask: 255, kind }).collect());
        let took = |byte| vec![Thing { byte, bits: 255, least: 3 }];
        let dream = |byte| vec![Dream { ends: vec![End { room: [9, 9], took: took(byte), at: 1 }], ..Dream::default() }];
        let tried = |world: &mut World, held: Held| world.tried(Tried { held, came: vec![[0, 0], [1, 0]], ..Tried::default() });
        let mut noted = Vec::new();
        let by = |things: &[((usize, u8), u8)]| Holding::new(things.iter().copied());
        world.archive.rehoard(hoard(&[Kind::Proven, Kind::Item]), Vec::new());
        tried(&mut world, vec![5, 1]);
        noted.push(by(&[]));
        world.dreamt(dream(0));
        for kinds in [[Kind::Proven, Kind::Item], [Kind::Unsure, Kind::Item], [Kind::Supply, Kind::Item]] {
            world.archive.rehoard(hoard(&kinds), Vec::new());
            tried(&mut world, vec![5, 1]);
        }
        tried(&mut world, vec![0, 1]);
        noted.extend([by(&[((0, 255), 3)]), by(&[((0, 255), 0)])]);
        world.dreamt(dream(1));
        tried(&mut world, vec![5, 1]);
        noted.push(by(&[((0, 255), 3), ((1, 255), 1)]));
        world.archive.rehoard(hoard(&[Kind::Proven]), Vec::new());
        tried(&mut world, vec![5]);
        let mut roads = Roads::default().as_if_asked_for(BTreeSet::from([(0, 255), (1, 255)]));
        for (held, times) in noted.iter().zip([1, 3, 1, 1]).chain([(&noted[1], 1)]) {
            (0..times).for_each(|_| roads.ended(Stand { room: 0, spot: [0, 0], before: None }, held, &[To::Room(1)]));
        }
        assert_eq!(world.roads, roads);
        assert_eq!(world.roads.holdings(), 4);
        world.note_by_what_dreams_took();
        assert_eq!(world.roads, roads.as_if_asked_for(roads.things.clone()), "of a file from before: what isn't said was none");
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

        let found = crate::dreams::Found { number: Move::down(2), marks: vec![(1, 3, 2), (3, 1, 1)], wins: 9, tries: 9 };
        world.dreamt(vec![Dream { found: vec![found.clone()], again: vec![Again { number: found.number, held: 1, failed: 0 }], ..Dream::default() }]);
        assert!(is_item(&world));
        assert_eq!(world.gained_in(&Thing { byte: 1, bits: 2, least: 2 }), BTreeMap::from([(ROOM, 0)]));
        let has_level = |memory: [u8; 4]| crate::dreams::level(&world.bosses, ROOM, &memory).is_some();
        assert_eq!([[0, 5, 9, 1], [0, 2, 9, 0]].map(has_level), [false, true], "a killer by another count, and one who only has the count");

        world.tally.count(&[0, 0, 0, 1], &[0, 0, 0, 2], None);
        world.judged(world.evidence.clone(), None);
        assert_eq!(world.bosses[0].signs, [(1, 3, 2), (3, 1, 1)], "now both count something");
    }

    #[test]
    fn a_name_that_no_longer_holds_is_no_boss_and_its_saves_stay() {
        let number = Move::down(2);
        let found = crate::dreams::Found { number, marks: vec![(1, 1, 1)], wins: 9, tries: 9 };
        let asked = |held, failed| Dream { room: [0, 0], found: vec![found.clone(); held as usize], again: vec![Again { number, held, failed }], ..Dream::default() };
        let mut world = World::new(vec![0; 4], &[], 1000);
        world.dreamt(vec![asked(1, 2)]);
        assert_eq!(world.bosses.len(), 1);
        for (id, left) in [(1, 90), (2, 50), (3, 60)] {
            find(&mut world, id, Id(id - 1), Place::Scroll { room: [0, 0], cell: [id as i64, 0], health: Some((number, left)) }, [vec![0; 4], vec![0, 0, left, 0]]);
        }
        let split = |world: &World| world.archive.split_by_bosses();
        assert_eq!(split(&world), 3);
        world.dreamt(vec![asked(0, 9999)]);
        assert_eq!((world.bosses.len(), split(&world), world.archive.saves().count()), (0, 0, 3));
    }
}
