//! Which save is played next: rarely tried ones, few at their place, with a rare look, on young ground.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use rustc_hash::FxHashMap;

use crate::archive::{Archive, Save};
use crate::dice::Dice;
use crate::front::Front;
use crate::goals::{going, holding, holds, lacks, sure_ends, Aim, Errand, Goer, Going, Party, WaysOf};
use crate::lend::Thing;
use crate::lines::Id;
use crate::place::Point;
use crate::roads::{Far, Holding};
use crate::world::World;

const NEWS: u64 = 50; // the saves are weighed anew once one in so many is new or gone: weighing takes 10 ms at 80,000 saves, and all wait

const TOWARD_GOALS: f64 = 0.5; // of the tries while there are goals: with run::DREAMS a third of the frames each for free play, goals and dreaming (Josh, Dec 25)

/// By end, how many knew no way
type Lost = BTreeMap<Point, usize>;

/// Who goes, and the newest save that was asked about
type Found = (Id, Lost, Vec<Toward>);

pub struct Choice {
    threads: usize,
    /// With each its tries when they were weighed
    crowd: Drawn<(Id, u64)>,
    /// The run's saves made when they were weighed, and how often one that is gone was drawn since; None: they are to be weighed
    weighed_at: Option<u64>,
    gone: u64,
    toward: Vec<Toward>,
    /// Saves made since who goes was asked that haven't joined yet
    newcomers: Vec<Id>,
    /// Found meanwhile: that can take a second and more, and the world stands still for whoever reads it
    finding: Option<JoinHandle<Found>>,
    /// The run's tries when that was asked, and which ends were sure
    toward_at: u64,
    sure: Vec<Point>,
    pub lost: Lost,
    /// All that everybody waited for who goes
    pub took: Duration,
}

/// Who goes toward an end. Those next door are one more crowd
struct Toward {
    end: Point,
    takes: Vec<Thing>,
    things: BTreeSet<(usize, u8)>,
    crowds: Vec<Crowd>,
    /// The rooms next door, and the price from there
    doors: BTreeMap<Point, u64>,
    /// Whoever stands there, by the room and by how much she holds of what the end takes. Equal turns for each amount: what dreams took changes the chance, nobody
    /// knows how much, and who begins to use it up holds less than all
    next_door: BTreeMap<(Point, Vec<u8>), Front>,
}

struct Crowd {
    errand: Errand,
    front: Front,
    ways: WaysOf,
    /// The price from the nearest
    least: u64,
    saves: Drawn<Goer>,
}

impl Crowd {
    fn of(Party { errand, ways, turns }: Party) -> Self {
        let least = turns.iter().map(|(goer, _)| goer.price).min().expect("nobody goes");
        Crowd { errand, front: Front::of(turns.iter().map(|(goer, _)| goer)), ways, least, saves: Drawn::of(turns.into_iter()) }
    }

    /// If the save is as near as the front.
    fn join(&mut self, world: &World, id: Id, save: &Save, holding: &Holding) {
        let room = save.place.room().and_then(|room| world.rooms.get(&room));
        if let Some(&price) = room.and_then(|room| self.ways_of(holding, *room).get(room)) {
            self.front.add(Goer::of(id, save, price));
        }
    }

    /// Whose holding is a new one goes by the ways of somebody who holds no more, the nearest from where she is first seen: by those of others she may seem near and
    /// never come through.
    fn ways_of(&mut self, holding: &Holding, room: u32) -> &Far {
        if !self.ways.contains_key(holding) {
            let weaker = self.ways.iter().filter(|(its, _)| its.is_within(holding)).map(|(_, far)| far);
            let nearest = weaker.min_by_key(|far| far.get(&room).copied().unwrap_or(u64::MAX)).cloned().unwrap_or_default();
            self.ways.insert(holding.clone(), nearest);
        }
        &self.ways[holding]
    }

    /// None: all are gone.
    fn pick(&mut self, end: Point, archive: &Archive, dice: &mut Dice) -> Option<(Aim, Goer)> {
        let any = if dice.chance(0.5) { None } else { self.any(archive, dice) };
        let goer = any.or_else(|| self.nearest(archive, dice))?;
        Some((Aim { end, lacks: self.errand.lacks.iter().copied().collect(), fetches: self.errand.fetches, price: goer.price, beyond: goer.price.saturating_sub(self.least) }, goer))
    }

    /// None: one who is gone was drawn.
    fn any(&self, archive: &Archive, dice: &mut Dice) -> Option<Goer> {
        loop {
            let goer = self.saves.pick(dice);
            if keeps_her_turn(archive.find(goer.id)?, goer.tries, dice) {
                return Some(goer);
            }
        }
    }

    fn nearest(&mut self, archive: &Archive, dice: &mut Dice) -> Option<Goer> {
        self.front.pick(archive, dice).or_else(|| {
            self.front = Front::of(self.saves.those.iter().filter(|goer| archive.find(goer.id).is_some()));
            self.front.pick(archive, dice)
        })
    }
}

impl Toward {
    /// world: as it was when who goes was asked.
    fn of(world: &World, Going { end, takes, things, doors, parties, .. }: Going) -> Self {
        let mut toward = Toward { end, takes, things, crowds: parties.into_iter().map(Crowd::of).collect(), doors, next_door: BTreeMap::new() };
        world.archive.with_sleepers().for_each(|(id, save)| toward.join_next_door(world, id, save));
        toward
    }

    fn is_empty(&self) -> bool {
        self.crowds.is_empty() && self.next_door.is_empty()
    }

    /// A save made since goes on at once with those who lack the same and hold as much, if any do, and with those next door if she stands there, whoever's try left her.
    fn join(&mut self, world: &World, id: Id) {
        let Some(save) = world.archive.find(id) else { return };
        let lacks = lacks(&self.takes, &holds(&self.takes, &world.archive.hoard, &save.visit.held));
        let holding = holding(&world.archive.hoard, &self.things, &save.visit.held).only(&self.things);
        let errands = [false, true].map(|fetches| Errand::of(&self.takes, &lacks, &holding, fetches));
        self.crowds.iter_mut().filter(|crowd| errands.contains(&crowd.errand)).for_each(|crowd| crowd.join(world, id, save, &holding));
        self.join_next_door(world, id, save);
    }

    fn join_next_door(&mut self, world: &World, id: Id, save: &Save) {
        if let Some((room, price)) = save.place.room().and_then(|room| Some((room, *self.doors.get(&room)?))) {
            let holds = holds(&self.takes, &world.archive.hoard, &save.visit.held);
            self.next_door.entry((room, holds)).or_default().add(Goer::of(id, save, price));
        }
    }

    /// None: all are gone.
    fn pick(&mut self, archive: &Archive, dice: &mut Dice) -> Option<(Aim, Goer)> {
        while !self.is_empty() {
            let picked = self.pick_of_one(archive, dice);
            if picked.is_some() {
                return picked;
            }
            self.crowds.retain(|crowd| !crowd.front.is_empty());
            self.next_door.retain(|_, front| !front.is_empty());
        }
        None
    }

    /// None: of the crowd that was drawn all are gone.
    fn pick_of_one(&mut self, archive: &Archive, dice: &mut Dice) -> Option<(Aim, Goer)> {
        let next_door = self.next_door.keys().map(|(room, _)| self.doors[room]).min();
        // What is filled up is used up again, and some can't hold that much: filling up, however cheap, takes no more turns than going on.
        let goes_on = self.crowds.iter().filter(|crowd| !crowd.errand.fetches).map(|crowd| crowd.least).chain(next_door).min();
        let fills_up = |crowd: &Crowd| crowd.errand.fetches && crowd.errand.lacks.iter().all(Thing::is_amount);
        let price = |crowd: &Crowd| if fills_up(crowd) { crowd.least.max(goes_on.unwrap_or(0)) } else { crowd.least };
        let turn = by_price(self.crowds.iter().map(price).chain(next_door), dice);
        if let Some(crowd) = self.crowds.get_mut(turn) {
            return crowd.pick(self.end, archive, dice);
        }
        let turn = by_price(self.next_door.keys().map(|(room, _)| self.doors[room]), dice);
        let ((_, holds), front) = self.next_door.iter_mut().nth(turn).expect("as many as were priced");
        let goer = front.pick(archive, dice)?;
        Some((Aim { end: self.end, lacks: lacks(&self.takes, holds).into_iter().collect(), fetches: false, price: goer.price, beyond: 0 }, goer))
    }
}

/// Tries since the weights were found count at once. Who isn't to go is replaced from her own list: a list that stands at a hard spot would lose its turns to the others.
fn keeps_her_turn(save: &Save, tries: u64, dice: &mut Dice) -> bool {
    dice.chance(rarely_tried(save.tries) as f64 / rarely_tried(tries) as f64)
}

/// One of these, by how many tries each costs: twice as dear, half as often.
fn by_price(prices: impl Iterator<Item = u64>, dice: &mut Dice) -> usize {
    dice.drawn(&cumulative(prices.map(|price| ((1 << 40) / price.max(1)).max(1)).collect()).collect::<Vec<_>>())
}

#[derive(Default)]
struct Drawn<T> {
    those: Vec<T>,
    /// Running sums of their weights
    cumulative: Vec<u64>,
}

impl<T: Clone> Drawn<T> {
    fn of(weighed: impl Iterator<Item = (T, u64)>) -> Self {
        let (those, weights) = weighed.unzip();
        Drawn { those, cumulative: cumulative(weights).collect() }
    }

    fn pick(&self, dice: &mut Dice) -> T {
        self.those[dice.drawn(&self.cumulative)].clone()
    }
}

impl Choice {
    pub fn new(threads: usize) -> Self {
        Choice { threads, crowd: Drawn::default(), weighed_at: None, gone: 0, toward: Vec::new(), newcomers: Vec::new(), finding: None, toward_at: 0, sure: Vec::new(), lost: BTreeMap::new(), took: Duration::ZERO }
    }

    /// Saves may have gone, or hold something else. Call it from one thread always: malloc keeps the room of a freed copy for the thread that made it.
    pub fn new_round(&mut self, world: &World) {
        self.weighed_at = None;
        self.find_who_goes(world);
    }

    /// From here on as who begins with this world does: who goes is due, whenever it was asked last. Until that is found the last answer goes on.
    pub fn begin_anew(&mut self) {
        self.toward_at = 0;
    }

    /// One hundredth more tries hardly change it. Many threads play on by the last answer; one alone waits, so that it plays the same by the same dice.
    fn find_who_goes(&mut self, world: &World) {
        let sure: Vec<Point> = sure_ends(world).map(|(end, _)| end).collect();
        let is_due = self.finding.is_none() && (world.tries * 100 >= self.toward_at * 101 || sure != self.sure);
        let began = Instant::now();
        if is_due {
            let world = world.for_who_goes();
            (self.toward_at, self.sure) = (world.tries, sure.clone());
            self.finding = Some(std::thread::spawn(move || {
                let going = going(&world, &weights(&world.archive));
                let lost = going.iter().map(|going| (going.end, going.lost)).collect();
                (world.archive.newest(), lost, going.into_iter().map(|going| Toward::of(&world, going)).filter(|toward| !toward.is_empty()).collect())
            }));
        }
        let answer = self.finding.take_if(|finding| self.threads == 1 || finding.is_finished());
        let has_waited = is_due || answer.is_some();
        if let Some(found) = answer {
            let newest;
            (newest, self.lost, self.toward) = found.join().expect("finding who goes failed");
            self.newcomers = world.archive.since(newest).collect();
            self.let_join(world);
        }
        self.toward.retain(|toward| sure.contains(&toward.end));
        self.took += if has_waited { began.elapsed() } else { Duration::ZERO };
    }

    /// And what for, if toward a goal.
    pub fn pick(&mut self, world: &World, dice: &mut Dice) -> (Id, Option<Aim>) {
        self.let_join(world);
        let is_for_a_goal = !self.toward.is_empty() && dice.chance(TOWARD_GOALS);
        while is_for_a_goal && !self.toward.is_empty() {
            let turn = dice.below(self.toward.len() as u64) as usize;
            if let Some((aim, goer)) = self.toward[turn].pick(&world.archive, dice) {
                return (goer.id, Some(aim));
            }
            self.toward.remove(turn);
        }
        loop {
            if self.weighed_at.is_none_or(|at| (world.made - at + self.gone) * NEWS > self.crowd.those.len() as u64) {
                self.weigh(world);
            }
            let (id, tries) = self.crowd.pick(dice);
            match world.archive.get(id) {
                Some(save) if keeps_her_turn(save, tries, dice) => return (id, None),
                Some(_) => (),
                None => self.gone += 1,
            }
        }
    }

    /// Who was made joins those who go before the next is picked, not here: whoever writes a try keeps everybody waiting.
    pub fn found(&mut self, id: Id) {
        self.newcomers.push(id);
    }

    fn let_join(&mut self, world: &World) {
        for id in std::mem::take(&mut self.newcomers) {
            self.toward.iter_mut().for_each(|toward| toward.join(world, id));
        }
    }

    fn weigh(&mut self, world: &World) {
        let weight = weights(&world.archive);
        self.crowd = Drawn::of(world.archive.saves().map(|(id, save)| ((id, save.tries), weight(save))));
        (self.weighed_at, self.gone) = (Some(world.made), 0);
    }
}

pub fn cumulative(weights: Vec<u64>) -> impl Iterator<Item = u64> {
    weights.into_iter().scan(0, |sum, weight| { *sum += weight; Some(*sum) })
}

/// What a save's turns are by, awake or asleep: how the awake look and how old their ground is.
pub fn weights(archive: &Archive) -> impl Fn(&Save) -> u64 + '_ {
    let mut looks: FxHashMap<i64, u64> = FxHashMap::default();
    archive.saves().for_each(|(_, save)| *looks.entry(save.look).or_default() += 1);
    let mut ages: Vec<Id> = archive.saves().map(|(_, save)| save.ground).collect();
    ages.sort_unstable();
    let at_least_as_old = move |save: &Save| ages.partition_point(|&ground| ground <= save.ground) as u64;
    move |save| {
        let alike = archive.crowd(&save.place).max(1) as u64 * looks.get(&save.look).unwrap_or(&1);
        (rarely_tried(save.tries) * at_least_as_old(save) / alike).max(1)
    }
}

/// 2^20 / sqrt(1 + tries), rounded down.
pub fn rarely_tried(tries: u64) -> u64 {
    ((1u64 << 40) / (1 + tries)).isqrt()
}

#[cfg(test)]
mod tests {
    use std::sync::Arc;

    use super::*;
    use crate::counts::{Entry, Hoard, Kind};
    use crate::goals::dreamt;
    use crate::keep::Visit;
    use crate::lend::{End, Thing};
    use crate::place::Place;
    use crate::roads::{Holding, To};

    /// One place's saves: more room for missiles but weak, awake; and strong with less room, asleep. Both can do what dreams did next door.
    fn world(has_goal: bool) -> World {
        let mut world = World::new(vec![0; 3], &[], 100);
        let entry = |byte, mask, kind| Entry { byte, mask, kind };
        world.archive.rehoard(Hoard(vec![entry(0, 1, Kind::Item), entry(1, 255, Kind::Item), entry(2, 255, Kind::Proven)]), Vec::new());
        for (id, held) in (1..).zip([vec![1, 2, 1], vec![1, 1, 9]]) {
            let place = Place::Scroll { room: [0, 0], cell: [0, 0], health: None };
            let save = Save { place, visit: Visit { held, length: 1 }, parent: Id(0), position: [0, 0], look: id as i64, style: Vec::new(), at: 0, tries: 0, found: 0, ground: Id(id), came_in: None, state: Default::default() };
            world.archive.offer(Id(id), save);
        }
        if has_goal {
            world.rooms = [([0, 0], 0), ([1, 0], 1)].into_iter().collect();
            world.roads.tried(0, &Holding::default());
            world.roads.came(0, &Holding::default(), To::Room(1));
            let ends = vec![End { room: [2, 0], took: vec![Thing { byte: 0, bits: 1, least: 1 }], without: None }];
            (0..3).for_each(|_| dreamt(&mut world.ends, [1, 0], &ends, false));
        }
        world
    }

    /// Of a run of one thread, as a round begins.
    fn choice(world: &World) -> Choice {
        let mut choice = Choice::new(1);
        choice.new_round(world);
        choice
    }

    #[test]
    fn only_a_goal_wakes_a_sleeper() {
        let picked = |has_goal| {
            let (world, mut dice) = (world(has_goal), Dice::new(&[1]));
            let mut choice = choice(&world);
            (0..99).map(|_| choice.pick(&world, &mut dice)).map(|(id, aim)| (id.0, aim.is_some())).collect::<BTreeSet<_>>()
        };
        assert_eq!(picked(false), BTreeSet::from([(1, false)]));
        assert_eq!(picked(true), BTreeSet::from([(1, false), (1, true), (2, true)]));
    }

    #[test]
    fn who_goes_toward_a_goal_knows_its_end_and_the_price() {
        let (world, mut dice) = (world(true), Dice::new(&[1]));
        let mut choice = choice(&world);
        let aims: Vec<Aim> = (0..99).filter_map(|_| choice.pick(&world, &mut dice).1).collect();
        assert!(aims.iter().all(|aim| *aim == Aim { end: [2, 0], lacks: Vec::new(), fetches: false, price: 2, beyond: 0 }), "one try to come through, one to win");
    }

    /// Of who holds so much and stands next door.
    fn next_door(world: &World, id: u64, held: [u8; 3]) -> Save {
        Save { place: Place::Scroll { room: [1, 0], cell: [id as i64, 0], health: None }, parent: Id(1), visit: Visit { held: held.to_vec(), length: 1 }, ..world.archive.get(Id(1)).unwrap().clone() }
    }

    /// As a run does, whoever's try left it: the next pick lets it join.
    fn found(world: &mut World, choice: &mut Choice, id: u64, save: Save) {
        world.archive.offer(Id(id), save);
        choice.found(Id(id));
        choice.pick(world, &mut Dice::new(&[1]));
    }

    const ITEM: Thing = Thing { byte: 0, bits: 1, least: 1 };
    const FIVE: Thing = Thing { byte: 2, bits: 255, least: 5 };

    /// The dreams took the item and five of the supply.
    fn world_of_a_door() -> World {
        let mut world = world(true);
        world.ends.clear();
        (0..3).for_each(|_| dreamt(&mut world.ends, [1, 0], &[End { room: [2, 0], took: vec![ITEM, FIVE], without: None }], false));
        world
    }

    /// Of all turns toward the goal each save's part, and what it was sent for.
    fn parts(world: &World, choice: &mut Choice) -> BTreeMap<u64, (f64, Aim)> {
        let mut dice = Dice::new(&[1]);
        let aims: Vec<(Id, Aim)> = (0..20_000).filter_map(|_| { let (id, aim) = choice.pick(world, &mut dice); Some((id, aim?)) }).collect();
        let mut parts: BTreeMap<u64, (f64, Aim)> = BTreeMap::new();
        aims.iter().for_each(|(id, aim)| parts.entry(id.0).or_insert((0.0, aim.clone())).0 += 1.0 / aims.len() as f64);
        parts
    }

    fn is_near(part: f64, right: f64) -> bool {
        (part - right).abs() < 0.02
    }

    #[test]
    fn next_door_every_amount_still_held_has_equal_turns() {
        let mut world = world_of_a_door();
        (3..13).for_each(|id| { world.archive.offer(Id(id), next_door(&world, id, [0, 0, 0])); });
        let mut choice = choice(&world);
        let part = |parts: &BTreeMap<u64, (f64, Aim)>, ids: std::ops::Range<u64>| parts.range(ids).map(|(_, (part, _))| part).sum::<f64>();
        let before = parts(&world, &mut choice);
        assert!([1..2, 2..3].into_iter().all(|ids| is_near(part(&before, ids), 0.25)) && is_near(part(&before, 3..13), 0.5), "who holds all is a room further back, and so is who lacks but the supply");
        // One comes next door with all, and one try after another shoots.
        [(13, 9), (14, 4), (15, 3)].into_iter().for_each(|(id, supply)| { let save = next_door(&world, id, [1, 1, supply]); found(&mut world, &mut choice, id, save) });
        let after = parts(&world, &mut choice);
        assert!([14, 15].iter().all(|id| is_near(after[id].0, 0.125)) && is_near(part(&after, 3..13), 0.125), "{after:?}");
        assert!(is_near(after[&13].0, 0.125 + 0.125), "half of those who hold all, and what they have next door as anybody");
        let aim = |lacks: Vec<Thing>| Aim { end: [2, 0], lacks, fetches: false, price: 1, beyond: 0 };
        assert_eq!([13, 14, 3].map(|id| after[&id].1.clone()), [aim(vec![]), aim(vec![FIVE]), aim(vec![ITEM, FIVE])]);
        world.tries = 1000;
        choice.new_round(&world);
        let anew = parts(&world, &mut choice);
        assert!(is_near(part(&anew, 3..13), 0.25 / 4.5), "{anew:?}");
        assert!([14, 15].iter().all(|id| is_near(anew[id].0, 1.25 / 4.5)), "found anew, who holds a level that nobody held goes beside the others: {anew:?}");
    }

    #[test]
    fn twice_as_dear_has_half_the_turns() {
        let mut world = world(true);
        world.rooms.insert([5, 0], 2);
        dreamt(&mut world.ends, [5, 0], &[End { room: [2, 0], took: vec![ITEM], without: None }], false);
        (0..5).for_each(|_| world.roads.tried(1, &Holding::default()));
        (0..2).for_each(|_| world.roads.tried(2, &Holding::default()));
        world.archive.offer(Id(3), next_door(&world, 3, [0, 0, 0]));
        world.archive.offer(Id(4), Save { place: Place::Scroll { room: [5, 0], cell: [80, 0], health: None }, ..next_door(&world, 4, [0, 0, 0]) });
        let mut parts = parts(&world, &mut choice(&world));
        let back = parts[&1].0 + parts[&2].0;
        let [(dear, dears), (cheap, cheaps)] = [3, 4].map(|id| parts.remove(&id).unwrap());
        assert_eq!([parts[&1].1.price, dears.price, cheaps.price], [6, 10, 4], "a room further back they hold all, and vain tries without it count but once");
        let of = |price: f64, others: &[f64]| 1.0 / price / others.iter().map(|other| 1.0 / other).sum::<f64>();
        let next_door = of(4.0, &[4.0, 6.0]);
        assert!(is_near(back, of(6.0, &[4.0, 6.0])) && is_near(dear, next_door * of(10.0, &[10.0, 4.0])) && is_near(cheap, next_door * of(4.0, &[10.0, 4.0])), "{back} {dear} {cheap}");
    }

    #[test]
    fn filling_up_takes_no_more_turns_than_going_on() {
        let mut world = world(true);
        world.ends.clear();
        (0..3).for_each(|_| dreamt(&mut world.ends, [1, 0], &[End { room: [2, 0], took: vec![Thing { least: 10, ..FIVE }], without: None }], false));
        world.gained.entry((2, 255)).or_default().insert([0, 0], 1);
        world.roads.came(0, &Holding::default(), To::Won(2, 255));
        (0..200).for_each(|_| world.roads.tried(1, &Holding::default()));
        world.archive.offer(Id(3), next_door(&world, 3, [0, 0, 0]));
        let (mut choice, mut dice) = (choice(&world), Dice::new(&[1]));
        let aims: Vec<Aim> = (0..20_000).filter_map(|_| choice.pick(&world, &mut dice).1).collect();
        let fetches: Vec<&Aim> = aims.iter().filter(|aim| aim.fetches).collect();
        assert!(fetches.iter().all(|aim| aim.price < 5) && aims.iter().all(|aim| aim.fetches || aim.price > 200));
        // By level: two walk, and who holds nothing goes from next door, as one of those there and by her own price.
        let [filling, walking, next_door] = [201.0, 201.0, 400.0].map(|price: f64| 1.0 / price);
        assert!(is_near(fetches.len() as f64 / aims.len() as f64, filling / (filling + 2.0 * walking + 2.0 * next_door)), "{} of {}", fetches.len(), aims.len());
    }

    /// Nobody can win the item, so nobody but those next door goes.
    #[test]
    fn nobody_goes_once_the_last_next_door_is_gone() {
        let mut world = world(true);
        let weak = [3, 4].map(|id| next_door(&world, id, [0, 0, 0]));
        let hoard = world.archive.hoard.clone();
        world.archive = Archive::new(100);
        world.archive.rehoard(hoard, Vec::new());
        for (id, save) in (3..).zip(weak) {
            world.archive.offer(Id(id), save);
        }
        let (mut choice, mut dice) = (choice(&world), Dice::new(&[1]));
        assert_eq!((choice.toward[0].crowds.len(), parts(&world, &mut choice).len()), (0, 2));
        let other = world.archive.get(Id(3)).unwrap().clone();
        world.made = 9;
        world.archive = Archive::new(100);
        world.archive.offer(Id(5), other);
        assert!((0..99).map(|_| choice.pick(&world, &mut dice)).all(|(id, aim)| id == Id(5) && aim.is_none()));
    }

    /// Who holds all stands two rooms from the end. A try comes next door.
    #[test]
    fn who_came_nearer_goes_on_before_who_goes_is_found_anew() {
        let mut world = world(true);
        let mut choice = choice(&world);
        world.rooms.insert([5, 0], 2);
        let astray = Save { place: Place::Scroll { room: [5, 0], cell: [80, 0], health: None }, ..next_door(&world, 7, [1, 2, 1]) };
        found(&mut world, &mut choice, 7, astray);
        assert_eq!(fronts(&choice), [[1, 2]], "she knows no way");
        let [near, weak] = [(3, [1, 2, 1]), (4, [0, 2, 1])].map(|(id, held)| next_door(&world, id, held));
        found(&mut world, &mut choice, 3, near.clone());
        found(&mut world, &mut choice, 4, weak);
        choice.found(Id(5));
        choice.pick(&world, &mut Dice::new(&[1]));
        assert_eq!(fronts(&choice), [[3]], "4 lacks what it takes, 5 wasn't kept");
        let parts = parts(&world, &mut choice);
        assert!(is_near(parts[&3].0, 0.5) && is_near(parts[&4].0, 1.0 / 3.0), "{parts:?}");
        assert!(parts.iter().all(|(id, (_, aim))| aim.price == if *id < 3 { 2 } else { 1 } && aim.beyond == 0));
        found(&mut world, &mut choice, 6, Save { visit: Visit { held: vec![1, 2, 9], length: 1 }, ..near });
        assert!(world.archive.find(Id(3)).is_none());
        let mut dice = Dice::new(&[1]);
        (0..99).for_each(|_| { choice.pick(&world, &mut dice); });
        assert_eq!(fronts(&choice), [[6]], "a better save has her place in front");
    }

    /// Undrawn betweentimes, as many are in a long run between two findings of who goes.
    #[test]
    fn a_spot_bettered_again_and_again_keeps_its_turns() {
        let mut world = world(true);
        let mut choice = choice(&world);
        for id in 3..103 {
            let better = next_door(&world, id, [1, 2, id as u8]);
            found(&mut world, &mut choice, id, Save { place: Place::Scroll { room: [1, 0], cell: [0, 0], health: None }, ..better });
        }
        assert_eq!(choice.toward[0].next_door.values().flat_map(Front::ids).count(), 100, "undrawn");
        assert!(world.archive.find(Id(101)).is_none() && is_near(parts(&world, &mut choice)[&102].0, 5.0 / 6.0), "next door has two thirds, and half of the rest is the front's");
        assert_eq!(fronts(&choice), [[102]]);
        assert_eq!(choice.toward[0].next_door.values().flat_map(Front::ids).collect::<Vec<_>>(), [Id(102)]);
    }

    #[test]
    fn if_who_is_in_front_is_gone_who_is_next_nearest_goes() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        let mut choice = choice(&world);
        let near = next_door(&world, 3, [1, 2, 1]);
        found(&mut world, &mut choice, 3, near.clone());
        world.archive.offer(Id(6), Save { visit: Visit { held: vec![1, 2, 9], length: 1 }, ..near });
        assert!((0..99).all(|_| choice.pick(&world, &mut dice).0 != Id(3)));
        assert_eq!(fronts(&choice), [[1, 2]]);
    }

    fn fronts(choice: &Choice) -> Vec<Vec<u64>> {
        choice.toward[0].crowds.iter().map(|crowd| crowd.front.ids().map(|id| id.0).collect()).collect()
    }

    #[test]
    fn who_was_found_while_who_goes_was_asked_goes_on_in_the_new_answer() {
        let (mut world, mut choice) = (world(true), Choice::new(2));
        let answered = |world: &World, choice: &mut Choice| while { choice.new_round(world); choice.finding.is_some() } { std::thread::yield_now() };
        choice.new_round(&world);
        world.archive.offer(Id(3), next_door(&world, 3, [1, 2, 1]));
        answered(&world, &mut choice);
        assert_eq!(fronts(&choice), [[3]]);
        assert_eq!(choice.toward[0].next_door.values().flat_map(Front::ids).collect::<Vec<_>>(), [Id(3)], "once");
        world.tries = 1000;
        answered(&world, &mut choice);
        assert_eq!((fronts(&choice), choice.toward[0].next_door.values().flat_map(Front::ids).count()), (vec![vec![3]], 1), "who was in the answer doesn't join again");
    }

    #[test]
    fn who_joins_is_priced_by_what_she_holds() {
        let mut world = world(true);
        world.archive.offer(Id(3), next_door(&world, 3, [1, 2, 1]));
        world.archive.tried(Id(3), None, 1);
        let (near, at) = (world.archive.get(Id(3)).unwrap(), world.archive.get(Id(1)).unwrap().place);
        let goer = |id, price| (Goer { id: Id(id), place: at, price, tries: 0 }, 1);
        let [strong, weak, none, more] = [2, 1, 0, 9].map(|much| Holding::new([((2, 255), much)]));
        let ways = [(&strong, 4), (&weak, 90)].into_iter().map(|(holding, price)| (holding.clone(), Arc::new([(1, price)].into_iter().collect()))).collect();
        let mut crowd = Crowd::of(Party { errand: Errand::of(&[], &BTreeSet::new(), &strong, false), ways, turns: vec![goer(1, 12), goer(2, 5)] });
        assert_eq!(crowd.front.ids().collect::<Vec<_>>(), [Id(2), Id(1)]);
        [&weak, &none].into_iter().for_each(|holding| crowd.join(&world, Id(3), near, holding));
        assert_eq!(crowd.front.ids().collect::<Vec<_>>(), [Id(2), Id(1)], "to the weak it is far from there, and nobody knows it of who holds less");
        crowd.join(&world, Id(3), near, &more);
        assert_eq!(crowd.front.ids().collect::<Vec<_>>(), [Id(3)]);
        let joined = crowd.front.pick(&world.archive, &mut Dice::new(&[1])).unwrap();
        assert_eq!((joined.price, joined.tries), (4, 1), "her own tries");
        let price = |goer: u64| (0..99).map(|seed| crowd.pick([2, 0], &world.archive, &mut Dice::new(&[seed])).unwrap()).find(|(_, picked)| picked.id == Id(goer)).unwrap().0;
        assert_eq!([1, 2, 3].map(price).map(|aim| (aim.price, aim.beyond)), [(12, 7), (5, 0), (4, 0)]);
    }

    #[test]
    fn a_free_draw_of_who_fell_asleep_leaves_her_in_front() {
        let (world, mut dice) = (world(true), Dice::new(&[1]));
        let mut choice = choice(&world);
        (choice.crowd, choice.weighed_at) = (Drawn::of([((Id(2), 0), 1)].into_iter()), Some(world.made));
        let mut before = fronts(&choice);
        (0..99).for_each(|_| { choice.pick(&world, &mut dice); });
        assert!(before.iter_mut().zip(fronts(&choice)).all(|(before, front)| before.contains(&2) && *before == front));
    }

    #[test]
    fn who_was_tried_since_goes_less_often_at_once() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        let mut choice = choice(&world);
        let mut turns = |world: &World| (0..4000).map(|_| choice.pick(world, &mut dice)).filter(|(id, aim)| aim.is_some() && *id == Id(2)).count() as f64;
        let before = turns(&world);
        (0..99).for_each(|_| world.archive.tried(Id(2), None, 1));
        assert!((0.05..0.2).contains(&(turns(&world) / before)), "a tenth as often, by the root of a hundred");
    }

    /// Ten of the twelve who go to the first of two ends are gone, nobody of those who go to the other.
    #[test]
    fn an_end_keeps_its_turns_when_most_who_go_there_are_gone() {
        let mut world = world(true);
        let mut other = choice(&world).toward.remove(0);
        other.end = [9, 9];
        let one = world.archive.get(Id(1)).unwrap().clone();
        let offer = |world: &mut World, id: u64, supply| world.archive.offer(Id(id), Save { place: Place::Scroll { room: [0, 0], cell: [id as i64 % 10, 1], health: None }, visit: Visit { held: vec![1, 2, supply], length: 1 }, ..one.clone() });
        (10..20).for_each(|id| assert!(offer(&mut world, id, 1)));
        let mut choice = choice(&world);
        choice.toward.push(other);
        (20..30).for_each(|id| assert!(offer(&mut world, id, 9)));
        let mut dice = Dice::new(&[1]);
        let ends: Vec<Point> = (0..20_000).filter_map(|_| Some(choice.pick(&world, &mut dice).1?.end)).collect();
        assert!(is_near(ends.iter().filter(|end| **end == [2, 0]).count() as f64 / ends.len() as f64, 0.5));
        assert!((9000..11_000).contains(&ends.len()));
    }

    /// All that are next door, and half of the other group's.
    #[test]
    fn who_is_nearest_keeps_the_turns_of_the_nearest_however_often_she_was_tried_since() {
        let mut world = world(true);
        world.archive.offer(Id(3), next_door(&world, 3, [1, 2, 1]));
        let mut choice = choice(&world);
        (0..9999).for_each(|_| world.archive.tried(Id(3), None, 1));
        let parts = parts(&world, &mut choice);
        assert!(is_near(parts[&3].0, 0.75), "{parts:?}");
    }

    #[test]
    fn goals_have_their_half_however_often_the_few_who_go_were_tried() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        (3..203).for_each(|id| { world.archive.offer(Id(id), Save { place: Place::Scroll { room: [0, 0], cell: [id as i64, 0], health: None }, ..next_door(&world, id, [0, 0, 0]) }); });
        let mut choice = choice(&world);
        let toward = (0..4000).filter(|_| { let (id, aim) = choice.pick(&world, &mut dice); world.archive.tried(id, None, 1); aim.is_some() }).count();
        assert!((1900..2100).contains(&toward), "{toward}");
    }

    #[test]
    fn free_play_has_every_turn_once_all_who_go_are_gone() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        let mut choice = choice(&world);
        let other = Save { place: Place::Scroll { room: [5, 0], cell: [0, 0], health: None }, ..world.archive.get(Id(1)).unwrap().clone() };
        world.archive = Archive::new(100);
        world.archive.offer(Id(5), other);
        world.made = 9;
        assert!((0..99).map(|_| choice.pick(&world, &mut dice)).all(|(id, aim)| id == Id(5) && aim.is_none()));
        assert!(choice.toward.is_empty());
    }

    /// 200 saves of like weight, each at a place of its own.
    fn many() -> World {
        let mut world = world(false);
        let one = world.archive.get(Id(1)).unwrap().clone();
        for id in 3..202 {
            world.archive.offer(Id(id), Save { place: Place::Scroll { room: [0, 0], cell: [id as i64, 0], health: None }, look: id as i64, ..one.clone() });
        }
        world
    }

    #[test]
    fn tries_since_the_saves_were_weighed_count_at_once() {
        let (mut world, mut choice, mut dice) = (many(), Choice::new(1), Dice::new(&[1]));
        let mut turns = |world: &World| (0..20_000).filter(|_| choice.pick(world, &mut dice).0 == Id(201)).count() as f64;
        let before = turns(&world);
        (0..99).for_each(|_| world.archive.tried(Id(201), None, 1));
        assert!((0.03..0.25).contains(&(turns(&world) / before)), "a tenth as often, by the root of a hundred");
    }

    #[test]
    fn the_saves_are_weighed_anew_once_one_in_fifty_is_new_or_gone() {
        let (mut world, mut choice, mut dice) = (many(), Choice::new(1), Dice::new(&[1]));
        choice.pick(&world, &mut dice);
        for (id, is_weighed) in (301..).zip([false, false, false, false, true]) {
            let better = Save { visit: Visit { held: vec![1, 9, 0], length: 1 }, ..world.archive.get(Id(id - 201)).unwrap().clone() };
            assert!(world.archive.offer(Id(id), better));
            world.made += 1;
            choice.gone = 0;
            choice.pick(&world, &mut dice);
            assert_eq!(choice.weighed_at == Some(world.made), is_weighed);
        }
        choice.gone = 5;
        choice.pick(&world, &mut dice);
        assert_eq!(choice.gone, 0);
    }

    #[test]
    fn who_goes_is_found_anew_once_a_hundredth_more_was_tried() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        let mut choice = choice(&world);
        let mut goers = |world: &World| {
            choice.new_round(world);
            (0..99).map(|_| choice.pick(world, &mut dice)).filter(|(_, aim)| aim.is_some()).map(|(id, _)| id.0).collect::<BTreeSet<_>>()
        };
        world.tries = 1000;
        assert_eq!(goers(&world), BTreeSet::from([1, 2]));
        let place = Place::Scroll { room: [0, 0], cell: [1, 0], health: None };
        let other = Save { place, ..world.archive.get(Id(1)).unwrap().clone() };
        world.archive.offer(Id(3), other);
        world.tries = 1009;
        assert_eq!(goers(&world), BTreeSet::from([1, 2]));
        world.tries = 1010;
        assert_eq!(goers(&world), BTreeSet::from([1, 2, 3]));
    }

    #[test]
    fn who_goes_is_kept_from_round_to_round_until_an_end_is_reached() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        let mut choice = choice(&world);
        let mut round = |world: &World| {
            choice.new_round(world);
            let goals = (0..99).filter(|_| choice.pick(world, &mut dice).1.is_some()).count();
            (goals > 0, choice.took)
        };
        world.tries = 1000;
        let first = round(&world);
        assert!(first.0 && !first.1.is_zero());
        assert_eq!(round(&world), first);
        world.rooms.insert([2, 0], 2);
        let reached = round(&world);
        assert!(!reached.0 && reached.1 > first.1);
    }

    #[test]
    fn many_threads_play_on_until_who_goes_is_found() {
        let (mut world, mut choice, mut dice) = (world(true), Choice::new(2), Dice::new(&[1]));
        let mut goals = |world: &World, choice: &mut Choice| {
            choice.new_round(world);
            (0..99).filter(|_| choice.pick(world, &mut dice).1.is_some()).count()
        };
        choice.finding = Some(std::thread::spawn(|| loop { std::thread::park() }));
        assert_eq!(goals(&world, &mut choice), 0);
        choice.finding = None;
        let found = |choice: &Choice| while !choice.finding.as_ref().is_none_or(JoinHandle::is_finished) { std::thread::yield_now() };
        goals(&world, &mut choice);
        found(&choice);
        assert!(goals(&world, &mut choice) > 0);
        world.rooms.insert([2, 0], 2);
        goals(&world, &mut choice);
        found(&choice);
        assert_eq!(goals(&world, &mut choice), 0);
    }

    #[test]
    fn a_choice_begun_anew_keeps_who_goes_until_that_is_found_again() {
        for threads in [1, 2] {
            let (mut world, mut choice, mut dice) = (world(true), choice(&world(true)), Dice::new(&[1]));
            choice.threads = threads;
            world.tries = 1000;
            choice.new_round(&world);
            while choice.finding.is_some() { choice.new_round(&world); }
            choice.begin_anew();
            choice.new_round(&world);
            assert_eq!(choice.toward_at, 1000, "asked again, though nobody tried since");
            assert!(threads == 2 || choice.finding.is_none(), "one alone has waited");
            world.archive.lose(&[Id(1)]);
            let goers: Vec<(Id, bool)> = (0..99).map(|_| choice.pick(&world, &mut dice)).map(|(id, aim)| (id, aim.is_some())).collect();
            assert!(goers.contains(&(Id(2), true)) && !goers.iter().any(|(id, _)| *id == Id(1)), "who is gone since goes no more");
        }
    }

    #[test]
    fn who_fell_asleep_since_the_last_look_is_no_more_for_the_crowd() {
        let (mut world, mut dice) = (world(false), Dice::new(&[1]));
        let mut choice = choice(&world);
        choice.pick(&world, &mut dice);
        let better = Save { visit: Visit { held: vec![1, 3, 0], length: 1 }, ..world.archive.get(Id(1)).unwrap().clone() };
        world.archive.offer(Id(3), better);
        assert!(world.archive.get(Id(1)).is_none() && world.archive.find(Id(1)).is_some());
        assert_eq!(choice.pick(&world, &mut dice).0, Id(3));
    }
}
