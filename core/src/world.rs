//! All a run knows, as its log's records tell it: a live run and one that goes on from its file take in the same records by the same function.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use anyhow::{ensure, Context, Result};
use rustc_hash::FxHashMap;

use crate::archive::{Archive, Save};
use crate::counts::{learned, new_items, Hoard, Pickups, Tally};
use crate::dreams::{bosses, Boss, Dream, Known};
use crate::goals::{self, Ends};
use crate::lend::{Lending, Thing};
use crate::keep::Visit;
use crate::log::{Arrival, Id, Learnt, Record, SaveRecord};
use crate::place::{Place, Point};
use crate::roads::{Holding, Roads, To};
use crate::supplies::Evidence;

const LEARN_EVERY: u64 = 1_000_000; // frames between looks at what is worth holding, at least
const LEARN_FRAMES_A_PLACE: u64 = 250; // each costs a read of every save, so the wait grows with them

const CREPT: u64 = 2; // times a named byte may have come back in part, whatever else it did
const CREPT_SHARE: f64 = 0.01; // of the times it fell; in a run of Python's Kraid's and Ridley's did 0.0007 and 0.002 times, false names 0.05 to 1

/// What play says of a byte that a dream named a health, from saves and the saves they came from in his room: a health falls bit by bit and comes back
/// only whole, with a new one of him; a clock, a scroll or a position creeps up as well.
#[derive(Clone, Debug, Default, PartialEq)]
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

#[derive(Clone, Debug, PartialEq)]
pub struct World {
    pub archive: Archive,
    pub tally: Tally,
    pub pickups: Pickups,
    pub evidence: Evidence,
    pub known: Known,
    pub dreams: Vec<Dream>,
    pub bosses: Vec<Boss>,
    pub lendings: Vec<Lending>,
    pub ends: Ends,
    /// By every try, whether or not a save was kept where it came to: where the crowd has long been, nothing new is
    pub roads: Roads,
    /// By byte and mask: how much of it kept saves gained on the way from the save they came from, and in which room they then stood
    pub gained: FxHashMap<(u32, u8), BTreeMap<Point, u64>>,
    /// The last try: the room where it began, what it held, and what its saves won. Their records follow its own
    trying: Option<(u32, Holding, BTreeSet<To>)>,
    named: FxHashMap<(Point, usize), Named>,
    /// Every room a try came to, by its number in the file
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
            tally: Tally::new(origin),
            pickups: Pickups::new(clocks),
            evidence: Evidence::default(),
            known: Known::default(),
            dreams: Vec::new(),
            bosses: Vec::new(),
            lendings: Vec::new(),
            ends: Ends::default(),
            roads: Roads::default(),
            gained: FxHashMap::default(),
            trying: None,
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

    /// memories: a save's.
    pub fn take(&mut self, id: Id, record: Record, memories: Option<Memories>) -> Result<()> {
        match record {
            Record::Began(_) => {}
            Record::Save(save) => self.take_save(id, save, memories.context("a save without its memory")?),
            Record::Tried(tried) => {
                self.frames += tried.frames;
                self.tries += 1;
                self.tries_for_goals += u64::from(tried.for_a_goal);
                self.rooms.extend((self.rooms.len() as u32..).zip(tried.new_rooms).map(|(number, room)| (room, number)));
                self.count_ways(&tried.held, &tried.came);
                let room = tried.came.first().and_then(|first| self.rooms.iter().find(|(_, number)| **number == first.room)).map(|(room, _)| *room);
                self.archive.tried(tried.start, room, tried.frames);
                if !tried.acquired.is_empty() || !tried.in_play.is_empty() {
                    self.pickups.see(&tried.acquired, &tried.in_play);
                    self.learn_now |= new_items(&self.tally, &self.pickups, &self.bosses, &self.evidence.proven(), &self.archive.hoard);
                }
                self.archive.trim(&self.bosses, tried.start);
            }
            Record::Hoard { hoard, held, evidence } => {
                self.evidence = evidence;
                (self.learned_at, self.learn_now) = (self.frames, false);
                if let Some(held) = held {
                    self.archive.rehoard(hoard, held);
                }
                if self.bosses.iter().any(|boss| self.is_refuted(boss.room, boss.health)) {
                    self.name_bosses();
                }
            }
            Record::Dreamt(dreams) => {
                let frames: u64 = dreams.iter().map(|dream| dream.frames).sum();
                self.frames += frames;
                self.dreamt += frames;
                dreams.iter().for_each(|dream| goals::dreamt(&mut self.ends, dream.room, &dream.ends, false));
                self.dreams.extend(dreams);
                self.name_bosses();
            }
            Record::Lent(lendings) => {
                let frames: u64 = lendings.iter().map(|lending| lending.frames).sum();
                self.frames += frames;
                self.dreamt += frames;
                lendings.iter().for_each(|lending| goals::dreamt(&mut self.ends, lending.room, &lending.ends, !lending.doubted.is_empty()));
                self.lendings.extend(lendings);
            }
            Record::Learnt(Learnt { tally, pickups, evidence, dreams, made }) => {
                ensure!(self.archive.is_empty(), "what another run had learnt comes before the first save");
                (self.bosses, self.dreams) = (bosses(&dreams), dreams);
                (self.tally, self.pickups, self.evidence, self.made) = (tally, pickups, evidence, made);
                self.archive.rehoard(self.worth_holding(&self.evidence), Vec::new());
            }
        }
        Ok(())
    }

    fn name_bosses(&mut self) {
        self.bosses = self.standing_bosses();
        self.archive.forget_bosses(&self.bosses);
    }

    fn is_refuted(&self, room: Point, byte: usize) -> bool {
        self.named.get(&(room, byte)).is_some_and(|named| !named.is_health())
    }

    /// What dreams found, less what play has refuted since.
    pub fn standing_dreams(&self) -> Vec<Dream> {
        let mut dreams = self.dreams.clone();
        for dream in &mut dreams {
            dream.found.retain(|found| !self.is_refuted(dream.room, found.byte));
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

    fn take_save(&mut self, id: Id, record: SaveRecord, Memories { before, now }: Memories) {
        let SaveRecord { parent, length, place, position, look, held, style, .. } = record;
        if place == Place::Lost {
            return self.tally.count(&before, &now, None);
        }
        let save = Save { place, visit: Visit { held, length }, parent, position, look, style, at: self.frames, tries: 0, found: 0, ground: id };
        let came_from = self.archive.get(parent).map(|parent| parent.place);
        // What is worth holding is learnt from the awake alone: who sleeps changes no try but a goal's.
        if !self.archive.offer(id, save) {
            return;
        }
        self.made += 1;
        if place == Place::Beaten {
            self.beaten.get_or_insert(id);
        }
        self.known.see(&now);
        if let Some(room) = place.room().filter(|_| parent != Id(0)) {
            self.tally.count(&before, &now, Some(room));
            for entry in self.archive.hoard.0.iter().filter(|entry| entry.read(&now) > entry.read(&before)) {
                let units = if entry.is_amount() { entry.read(&now) - entry.read(&before) } else { 1 };
                *self.gained.entry((entry.byte, entry.mask)).or_default().entry(room).or_default() += u64::from(units);
                let Some((from, held, won)) = &mut self.trying else { continue };
                for thing in goals::won(entry, entry.read(&now) & !entry.read(&before)) {
                    if won.insert(thing) {
                        self.roads.came(*from, held, thing);
                    }
                }
            }
            self.learn_now |= self.pickups.rose(&before, &now) && new_items(&self.tally, &self.pickups, &self.bosses, &self.evidence.proven(), &self.archive.hoard);
        }
        if let (Some(Place::Scroll { room: from, health: Some((was, before)), .. }), Place::Scroll { room, health: Some((byte, now)), .. }) = (came_from, place) {
            if (from, was) == (room, byte) {
                let named = self.named.entry((room, byte)).or_default();
                named.see(before, now);
                self.learn_now |= !named.is_health();
            }
        }
    }

    fn count_ways(&mut self, held: &[u8], came: &[Arrival]) {
        self.trying = came.first().map(|from| (from.room, goals::holding(&self.archive.hoard, &goals::kills(self), held), BTreeSet::new()));
        if let Some((from, held, _)) = &self.trying {
            self.roads.tried(*from, held);
            came[1..].iter().for_each(|to| self.roads.came(*from, held, To::Room(to.room)));
        }
    }

    /// What a try's record says of the rooms it came to, each told once: those new to the run, and its arrivals.
    pub fn numbered(&self, came: Vec<(Point, Vec<u8>)>) -> (Vec<Point>, Vec<Arrival>) {
        let new: Vec<Point> = came.iter().map(|(room, _)| *room).filter(|room| !self.rooms.contains_key(room)).collect();
        let numbers: FxHashMap<Point, u32> = new.iter().copied().zip(self.rooms.len() as u32..).collect();
        let number = |room| *self.rooms.get(&room).unwrap_or_else(|| &numbers[&room]);
        let came = came.into_iter().map(|(room, levels)| Arrival { room: number(room), levels }).collect();
        (new, came)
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
    use crate::counts::{Entry, Kind};
    use crate::log::Tried;

    fn named(readings: &[u8]) -> Named {
        let mut named = Named::default();
        readings.windows(2).for_each(|pair| named.see(pair[0], pair[1]));
        named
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
    fn saved(world: &mut World, id: u64, place: Place, [before, now]: [u8; 2]) {
        let record = SaveRecord { parent: Id(1), presses: Vec::new(), length: 1, place, position: [0, 0], look: 0, held: Vec::new(), style: Vec::new(), state: Default::default() };
        world.take(Id(id), Record::Save(record), Some(Memories { before: vec![0, before, 0, 0], now: vec![0, now, 0, 0] })).unwrap();
    }

    fn cell(at: u64) -> Place {
        Place::Scroll { room: [0, 0], cell: [at as i64, 0], health: None }
    }

    const SAVES: u64 = 200;

    /// A world of SAVES saves in which the second byte rose at a pickup.
    fn with_a_pickup() -> World {
        let mut world = World::new(vec![0; 4], &[], 1000);
        (1..SAVES).for_each(|id| saved(&mut world, id, cell(id), [0, 0]));
        world.take(Id(SAVES), Record::Tried(Tried { acquired: vec![(1, 1)], ..Tried::default() }), None).unwrap();
        world
    }

    #[test]
    fn a_new_item_is_learned_with_the_first_save_that_holds_it() {
        let mut world = with_a_pickup();
        assert!(!world.learn_now, "nobody holds it yet");
        saved(&mut world, SAVES + 1, cell(SAVES + 1), [0, 1]);
        assert!(world.learn_now);
    }

    #[test]
    fn a_try_that_kept_nothing_shows_the_ways_from_its_start() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        let mut far = |new_rooms: Vec<Point>, came: &[u32]| {
            let came = came.iter().map(|&room| Arrival { room, levels: Vec::new() }).collect();
            world.take(Id(0), Record::Tried(crate::log::Tried { new_rooms, came, ..Default::default() }), None).unwrap();
            [1, 2].map(|room| world.roads.tries_to(&BTreeSet::from([(room, None)]), &Holding::default()).remove(&(room - 1)))
        };
        assert_eq!([far(vec![[0, 0]], &[0]), far(Vec::new(), &[])], [[None; 2]; 2]);
        assert_eq!(far(vec![[1, 0], [2, 0]], &[0, 1, 2]), [Some(3), None], "nobody knows whether the second leads to the third");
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
    fn what_a_trys_saves_won_is_told_once_of_that_try() {
        let mut world = World::new(vec![0; 4], &[], 1000);
        world.archive.rehoard(Hoard(vec![Entry { byte: 1, mask: 1, kind: Kind::Item }]), Vec::new());
        let tried = |world: &mut World, room: u32| {
            let came = vec![Arrival { room, levels: Vec::new() }];
            world.take(Id(0), Record::Tried(Tried { held: vec![0], new_rooms: vec![[i64::from(room), 0]], came, ..Tried::default() }), None).unwrap();
        };
        let save = |world: &mut World, id: u64| {
            let record = SaveRecord {
                parent: Id(1), presses: Vec::new(), length: 1, place: Place::Scroll { room: [0, 0], cell: [id as i64, 0], health: None },
                position: [0, 0], look: 0, held: vec![1], style: Vec::new(), state: Default::default(),
            };
            world.take(Id(id), Record::Save(record), Some(Memories { before: vec![0; 4], now: vec![0, 1, 0, 0] })).unwrap();
        };
        save(&mut world, 2);
        tried(&mut world, 0);
        [3, 4].into_iter().for_each(|id| save(&mut world, id));
        tried(&mut world, 1);
        let won = To::Won(1, 1);
        assert_eq!(world.roads.won_from(won).collect::<Vec<_>>(), [0], "the first save came with no try, the second try kept none");
        let tries = |world: &World| world.roads.tries_to(&BTreeSet::from([(0, Some(won))]), &Holding::default())[&0];
        assert_eq!(tries(&world), 1);
        tried(&mut world, 0);
        assert_eq!(tries(&world), 2, "two tries, of which one won, though two of its saves show it: (2 + 2) / (1 + 1)");
    }

    #[test]
    fn a_byte_that_creeps_up_in_play_is_no_boss_any_more_and_its_saves_stay() {
        const SLOT: usize = 2;
        let found = |byte| crate::dreams::Found { byte, marks: vec![(1, 1, 1)], wins: 9, tries: 9 };
        let dream = || Record::Dreamt(vec![Dream { room: [0, 0], found: vec![found(SLOT)], frames: 100, ..Dream::default() }]);
        let mut world = World::new(vec![0; 4], &[], 1000);
        world.take(Id(0), dream(), None).unwrap();
        assert_eq!(world.bosses.len(), 1);
        let save = |world: &mut World, id: u64, before: u8, left: u8| {
            let record = SaveRecord {
                parent: Id(id - 1), presses: Vec::new(), length: id, place: Place::Scroll { room: [0, 0], cell: [id as i64, 0], health: Some((SLOT, left)) },
                position: [0, 0], look: 0, held: Vec::new(), style: Vec::new(), state: Default::default(),
            };
            world.take(Id(id), Record::Save(record), Some(Memories { before: vec![0, 0, before, 0], now: vec![0, 0, left, 0] })).unwrap();
        };
        let levels = [90, 50, 60, 40, 55, 30, 35];
        for (k, &left) in levels.iter().enumerate() {
            assert!(!world.learn_now);
            save(&mut world, k as u64 + 1, if k == 0 { 0 } else { levels[k - 1] }, left);
        }
        assert!(world.learns_next());
        world.take(Id(8), Record::Hoard { hoard: Default::default(), held: None, evidence: Evidence::default() }, None).unwrap();
        assert!(world.bosses.is_empty() && !world.learn_now);
        assert_eq!(world.archive.saves().map(|(_, save)| save.place).filter(|place| *place == place.without_health()).count(), levels.len());
        world.take(Id(9), dream(), None).unwrap();
        assert!(world.bosses.is_empty(), "named again though play had shown it to be none");
    }
}
