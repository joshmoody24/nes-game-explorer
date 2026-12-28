//! All a run knows. Its file holds this and nothing else of what happened (file.rs): what isn't kept here is forgotten.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use anyhow::{Context, Result};
use rustc_hash::{FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};

use crate::archive::{Archive, Entrance, Save};
use crate::counts::{learned, level, sure_entries, Entry, Held, Hoard, Pickups, Tally};
use crate::dreams::{bosses, read_of_any_time, surely_more, Boss, Dream, Known, Move};
use crate::goals;
use crate::lend::Thing;
use crate::lines::{Id, Lines};
use crate::packed::{in_order, Packed};
use crate::place::{Place, Point};
use crate::roads::{Roads, To};
use crate::supplies::Evidence;

const LEARN_EVERY: u64 = 1_000_000; // frames between looks at what is worth holding, at least
const LEARN_FRAMES_A_PLACE: u64 = 250; // each costs a read of every save, so the wait grows with them

const OFTEN: u64 = 2_000_000; // frames, not dreams: those are of any length. At six of Metroid's saves a true name came 0.4 to 7 times in a million frames, false ones in twelve rooms 0.2 to 0.3 times
const CREPT: u64 = 2; // times a named byte may have come back in part, whatever else it did
const CREPT_SHARE: f64 = 0.01; // of the times it fell; in a run of Python's Kraid's and Ridley's did 0.0007 and 0.002 times, false names 0.05 to 1

/// What play says of a byte that a dream named a health, from saves and the saves they came from in his room: a health falls bit by bit and comes back
/// only whole, with a new one of him; a clock, a scroll or a position creeps up as well.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
struct Named {
    top: u8,
    fell: u64,
    crept: u64,
}

impl Named {
    fn see(&mut self, before: u8, now: u8) {
        self.top = self.top.max(before);
        self.fell += u64::from(now < before);
        self.crept += u64::from(before < now && now < self.top);
    }

    fn is_health(&self) -> bool {
        self.crept <= CREPT || self.crept as f64 <= CREPT_SHARE * self.fell as f64
    }
}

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
    /// What the start held: a better save may have taken its place since
    pub held: Held,
    /// Its start was drawn from those who go toward a goal
    pub for_a_goal: bool,
    pub frames: u64,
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
    #[serde(serialize_with = "in_order")]
    named: FxHashMap<(Point, Move), Named>,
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
            named: FxHashMap::default(),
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
        (self.bosses, self.dreams) = (bosses(&dreams), dreams);
        (self.tally, self.pickups, self.evidence, self.made) = (tally, pickups, evidence, made);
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
            self.roads.tried(from, &held);
            others.iter().map(|&room| To::Room(room)).chain(won).for_each(|to| self.roads.came(from, &held, to));
        }
        self.archive.tried(tried.start, tried.came.first().copied(), tried.frames);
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
        if let Some((hoard, held)) = anew {
            self.count_by(hoard, held);
        }
        if self.bosses.iter().any(|boss| self.does_play_refute(boss.room, boss.health)) {
            self.name_bosses();
        }
    }

    pub fn dreamt(&mut self, dreams: Vec<Dream>) {
        let frames: u64 = dreams.iter().map(|dream| dream.frames).sum();
        (self.frames, self.dreamt) = (self.frames + frames, self.dreamt + frames);
        self.roads.things.extend(goals::taken(&dreams)); // from here on tries say how much they held of it
        self.dreams.extend(dreams);
        self.name_bosses();
    }

    /// Of a file from before there was one way of dreaming: three took turns, whichever had spent fewer frames.
    pub fn take_lendings(&mut self) {
        let lendings = std::mem::take(&mut self.lendings).into_iter().map(|lending| (0, lending.of_before()));
        let dreams = std::mem::take(&mut self.dreams).into_iter().map(|dream| (1 + usize::from(dream.tries.is_some()), dream));
        let mut spent = [0; 3];
        let mut all: Vec<(u64, Dream)> = lendings.chain(dreams).map(|(way, dream)| { spent[way] += dream.frames; (spent[way], dream) }).collect();
        all.sort_by_key(|(spent, _)| *spent);
        self.dreams = all.into_iter().map(|(_, dream)| dream).collect();
    }

    /// Of a file from before tries were noted by what dreams took: they were by all that counted at the time.
    pub fn note_by_what_dreams_took(&mut self) {
        self.roads = self.roads.as_if_asked_for(goals::taken(&self.dreams));
    }

    fn name_bosses(&mut self) {
        self.bosses = self.standing_bosses();
        self.archive.forget_bosses(&self.bosses);
    }

    /// Never what rises: a barrier's hits heal bit by bit, as a clock goes back.
    fn does_play_refute(&self, room: Point, number: Move) -> bool {
        self.named.get(&(room, number)).is_some_and(|named| !named.is_health())
    }

    /// What rises and what dreams of its room, since the first that named it, surely named less than once in OFTEN frames.
    fn seldom_named(&self) -> FxHashSet<(Point, Move)> {
        let mut spent: FxHashMap<Point, u64> = FxHashMap::default();
        let mut names: FxHashMap<(Point, Move), (u64, u32)> = FxHashMap::default();
        for dream in &self.dreams {
            let spent = spent.entry(dream.room).or_default();
            for number in dream.found.iter().map(|found| found.number).filter(|number| number.rises).collect::<BTreeSet<_>>() {
                names.entry((dream.room, number)).or_insert((*spent, 0)).1 += 1;
            }
            *spent += dream.frames;
        }
        let is_seldom = |((room, _), (before, times)): &((Point, Move), (u64, u32))| surely_more(((spent[room] - before) / OFTEN) as u32, *times);
        names.into_iter().filter(is_seldom).map(|(name, _)| name).collect()
    }

    /// What dreams found, less what play or further dreams have refuted since.
    pub fn standing_dreams(&self) -> Vec<Dream> {
        let (mut dreams, seldom) = (self.dreams.clone(), self.seldom_named());
        for dream in &mut dreams {
            dream.found.retain(|found| !self.does_play_refute(dream.room, found.number) && !seldom.contains(&(dream.room, found.number)));
        }
        dreams
    }

    /// What counts from the next Hoard on.
    pub fn standing_bosses(&self) -> Vec<Boss> {
        bosses(&self.standing_dreams())
    }

    /// By all that is known, and evidence.
    pub fn worth_holding(&self, evidence: &Evidence) -> Hoard {
        learned(&self.tally, &self.pickups, &self.standing_bosses(), &evidence.proven(), &evidence.junk())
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
        let came_from = self.archive.get(parent).map(|parent| parent.place);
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
        if let (Some(Place::Scroll { room: from, health: Some((was, before)), .. }), Place::Scroll { room, health: Some((byte, now)), .. }) = (came_from, place) {
            if (from, was) == (room, byte) && !byte.rises {
                let named = self.named.entry((room, byte)).or_default();
                let was_health = named.is_health();
                named.see(before, now);
                self.learn_now |= was_health && !named.is_health();
            }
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
    use crate::keep::Visit;
    use crate::roads::Holding;

    fn named(readings: &[u8]) -> Named {
        let mut named = Named::default();
        readings.windows(2).for_each(|pair| named.see(pair[0], pair[1]));
        named
    }

    #[test]
    fn the_first_time_of_a_bit_stays() {
        let mut firsts = Firsts::default();
        [(5, [0, 1]), (6, [2, 1]), (7, [6, 0]), (8, [2, 1])].into_iter().for_each(|(frames, memory)| firsts.see(&memory, frames));
        assert_eq!([(0, 2), (0, 4), (0, 6), (0, 8), (1, 255)].map(|(byte, mask)| firsts.of(byte, mask)), [Some(6), Some(7), Some(6), None, Some(5)]);
    }

    #[test]
    fn a_health_comes_back_only_whole() {
        let fought: Vec<u8> = (0..50).flat_map(|_| (0..=96).rev()).collect();
        assert!(named(&fought).is_health());
        let healed_a_little_once: Vec<u8> = [&[9, 5, 6][..], &fought].concat();
        assert!(named(&healed_a_little_once).is_health());
        let clock: Vec<u8> = (0..10).flat_map(|_| 0..=96).collect();
        assert!(!named(&clock).is_health());
        let wandering: Vec<u8> = (0..40).flat_map(|k| [90 - k, 70 - k, 80 - k]).collect();
        assert!(!named(&wandering).is_health());
    }

    /// A save of a world of 4 bytes, the second of which its try took from before to now.
    fn saved(world: &mut World, length: u64, place: Place, [before, now]: [u8; 2]) {
        find(world, length, Id(1), place, [vec![0, before, 0, 0], vec![0, now, 0, 0]]);
    }

    fn find(world: &mut World, length: u64, parent: Id, place: Place, [before, now]: [Vec<u8>; 2]) {
        let save = Save {
            place, visit: Visit { held: world.archive.hoard.held(&now), length }, parent, position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, found: 0, ground: Id(0),
            came_in: None, state: Packed::default(),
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
            place, visit: Visit { held, length: 1 }, parent: Id(parent), position: [0, 0], look: 0, style: Vec::new(), at: 0, tries: 0, found: 0, ground: Id(0),
            came_in: None, state: Packed::default(),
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
            [1, 2].map(|room| world.roads.tries_to(&[((room, None), None)].into(), &Holding::default()).remove(&(room - 1)))
        };
        assert_eq!([far(&[[0, 0]]), far(&[])], [[None; 2]; 2]);
        assert_eq!(far(&[[0, 0], [1, 0], [2, 0]]), [Some(3), None], "nobody knows whether the second leads to the third");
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
                is_known.then(|| world.roads.tries_to(&[((0, Some(thing)), None)].into(), &Holding::default())[&0])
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
            (0..times).for_each(|_| { roads.tried(0, held); roads.came(0, held, To::Room(1)); });
        }
        assert_eq!(world.roads, roads);
        assert_eq!(world.roads.holdings(), 4);
        world.note_by_what_dreams_took();
        assert_eq!(world.roads, roads.as_if_asked_for(roads.things.clone()), "of a file from before: what isn't said was none");
    }

    #[test]
    fn a_byte_that_creeps_up_in_play_is_no_boss_any_more_and_its_saves_stay_but_what_rises_may_heal() {
        for rises in [false, true] {
            let slot = Move { byte: 2, rises };
            let found = crate::dreams::Found { number: slot, marks: vec![(1, 1, 1)], wins: 9, tries: 9 };
            let dream = || vec![Dream { room: [0, 0], found: vec![found.clone()], frames: 100, ..Dream::default() }];
            let mut world = World::new(vec![0; 4], &[], 1000);
            world.dreamt(dream());
            assert_eq!(world.bosses.len(), 1);
            let save = |world: &mut World, id: u64, before: u8, left: u8| {
                let place = Place::Scroll { room: [0, 0], cell: [id as i64, 0], health: Some((slot, left)) };
                find(world, id, Id(id - 1), place, [vec![0, 0, before, 0], vec![0, 0, left, 0]]);
            };
            let levels = [90, 50, 60, 40, 55, 30, 35];
            for (k, &left) in levels.iter().enumerate() {
                assert!(!world.learn_now);
                save(&mut world, k as u64 + 1, if k == 0 { 0 } else { levels[k - 1] }, left);
            }
            assert_eq!(world.learns_next(), !rises);
            world.judged(Evidence::default(), None);
            assert_eq!((world.bosses.len(), world.learn_now), (usize::from(rises), false));
            assert_eq!(world.archive.saves().filter(|(_, save)| save.place == save.place.without_health()).count(), if rises { 0 } else { levels.len() });
            world.dreamt(dream());
            assert_eq!(world.bosses.len(), usize::from(rises), "named again though play had shown it to be none");
        }
    }

    #[test]
    fn what_rises_is_no_boss_any_more_once_dreams_of_its_room_surely_name_it_seldom() {
        let dream = |x, numbers: &[Move], frames| {
            let found = numbers.iter().map(|&number| crate::dreams::Found { number, marks: vec![(1, 1, 1)], wins: 9, tries: 9 }).collect();
            Dream { room: [x, 0], found, frames, ..Dream::default() }
        };
        let (rising, falling) = (Move { byte: 2, rises: true }, Move::down(3));
        let mut world = World::new(vec![0; 4], &[], 1000);
        world.dreamt(vec![dream(0, &[], 90 * OFTEN), dream(1, &[rising], 0), dream(0, &[rising, rising], OFTEN / 2), dream(2, &[falling], 90 * OFTEN)]);
        let bosses = |world: &World| world.bosses.iter().map(|boss| (boss.room[0], boss.health)).collect::<BTreeSet<_>>();
        let all = BTreeSet::from([(0, rising), (1, rising), (2, falling)]);
        assert_eq!(bosses(&world), all, "how long nobody had named it doesn't count");
        world.dreamt(vec![dream(0, &[], OFTEN / 2); 18]);
        assert_eq!(bosses(&world), all, "once in nine times as long may still be bad luck, twice in one dream is once");
        world.dreamt(vec![dream(0, &[], OFTEN / 2), dream(2, &[], 90 * OFTEN)]);
        assert_eq!(bosses(&world), BTreeSet::from([(1, rising), (2, falling)]));
    }
}
