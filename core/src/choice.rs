//! Which save is played next: rarely tried ones, few at their place, with a rare look, on young ground.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use rustc_hash::FxHashMap;

use crate::archive::{Archive, Save};
use crate::dice::Dice;
use crate::front::{Front, Turn};
use crate::goals::{going, sure_ends, Aim, Goer, Going, Means, Party};
use crate::lend::Thing;
use crate::lines::Id;
use crate::place::Point;
use crate::roads::{Compared, Far, Holding, Price};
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

/// Who goes toward an end
struct Toward {
    end: Point,
    takes: Vec<Thing>,
    things: BTreeSet<(usize, u8)>,
    /// The rooms next door
    doors: BTreeSet<Point>,
    crowds: BTreeMap<Means, Crowds>,
}

/// Those who have the same to go with
#[derive(Default)]
struct Crowds {
    going_on: Crowd,
    /// To win what they lack first, or more of an amount
    fetching: Crowd,
}

#[derive(Default)]
struct Crowd {
    front: Front,
    /// The price from every room
    far: Arc<Far>,
    saves: Drawn<Goer>,
    /// Turns to go on since who goes was found, by the room they began in: vain, for whoever comes through goes on from the next. Many thousands may be, before it is
    /// found anew
    vain: BTreeMap<Option<Point>, u64>,
}

impl Crowd {
    /// From the nearest. None: nobody goes.
    fn price(&self) -> Option<u64> {
        (!self.front.is_empty()).then(|| self.front.price() + self.failed())
    }

    fn failed(&self) -> u64 {
        self.vain.get(&self.front.room()).copied().unwrap_or(0)
    }

    /// None: one who is gone was drawn, or all who go have joined since.
    fn any(&self, archive: &Archive, dice: &mut Dice) -> Option<Turn> {
        while !self.saves.those.is_empty() {
            let goer = self.saves.pick(dice);
            if keeps_her_turn(archive.find(goer.id)?, goer.tries, dice) {
                return Some(Turn::of(goer, archive, dice));
            }
        }
        None
    }

    fn nearest(&mut self, archive: &Archive, dice: &mut Dice) -> Option<Turn> {
        self.front.pick(archive, dice).or_else(|| {
            self.front = Front::of(self.saves.those.iter().filter(|goer| archive.find(goer.id).is_some()));
            self.front.pick(archive, dice)
        })
    }

    /// None: all are gone.
    fn pick(&mut self, archive: &Archive, dice: &mut Dice) -> Option<Turn> {
        let any = if dice.chance(0.5) { None } else { self.any(archive, dice) };
        any.or_else(|| self.nearest(archive, dice))
    }
}

impl Toward {
    fn of(Going { end, takes, things, doors, parties, .. }: Going) -> Self {
        let mut crowds: BTreeMap<Means, Crowds> = BTreeMap::new();
        for Party { means, fetches, far, turns } in parties {
            let saves = Drawn::of(turns.into_iter());
            let crowd = Crowd { front: Front::of(saves.those.iter()), far, saves, vain: BTreeMap::new() };
            let crowds = crowds.entry(means).or_default();
            *if fetches { &mut crowds.fetching } else { &mut crowds.going_on } = crowd;
        }
        Toward { end, takes, things, doors, crowds }
    }

    /// A save made since goes at once with those who have the same. If nobody has, as when she begins to use up what she held, she is the first of a new crowd that
    /// goes on; whether she would fetch too is known when who goes is found anew.
    fn join(&mut self, world: &World, id: Id) {
        let Some(save) = world.archive.find(id) else { return };
        let Some(stands @ (room, _)) = world.where_in(&save.place) else { return };
        let means = Means::of(&self.takes, &self.things, &world.archive.hoard, &save.visit.held);
        let goer = |price: Price| Goer::of(id, save, price);
        if let Some(goer) = self.crowds.get(&means).and_then(|crowds| world.price(&crowds.fetching.far, stands, &mut Compared::new(&means.holding))).map(goer) {
            self.crowds.get_mut(&means).expect("just seen").fetching.front.add(goer);
        }
        if means.goes_on(save.place.room().is_some_and(|at| self.doors.contains(&at))) {
            let known = self.crowds.get(&means).map(|crowds| &crowds.going_on.far).filter(|far| !far.is_empty());
            let far = known.cloned().unwrap_or_else(|| self.way_of_the_weaker(&means.holding, room));
            if let Some(goer) = world.price(&far, stands, &mut Compared::new(&means.holding)).map(goer) {
                let crowd = &mut self.crowds.entry(means).or_default().going_on;
                crowd.far = far;
                crowd.front.add(goer);
            }
        }
    }

    /// The nearest from where she is first seen, of those who go on and hold no more: by the ways of others she may seem near and never come through.
    fn way_of_the_weaker(&self, holding: &Holding, room: u32) -> Arc<Far> {
        let weaker = self.crowds.iter().filter(|(its, _)| its.holding.is_within(holding)).map(|(_, crowds)| &crowds.going_on.far);
        weaker.filter_map(|far| Some((far.get(&room)?.price(), far))).min_by_key(|(price, _)| *price).map(|(_, far)| far.clone()).unwrap_or_default()
    }

    /// Of each two crowds, those who go on first.
    fn turns(&self) -> impl Iterator<Item = u64> + '_ {
        self.crowds.iter().flat_map(|(means, Crowds { going_on, fetching })| {
            // Once filled up she goes on, and that has failed as often.
            let failed_after = if means.lacks_no_item() { going_on.failed() } else { 0 };
            [going_on.price(), fetching.price().map(|price| price + failed_after)]
        }).map(|price| price.map_or(0, turns_at))
    }

    /// None: all are gone.
    fn pick(&mut self, archive: &Archive, dice: &mut Dice) -> Option<(Aim, Turn)> {
        loop {
            let turns: Vec<u64> = cumulative(self.turns().collect()).collect();
            if turns.last().is_none_or(|sum| *sum == 0) {
                return None;
            }
            let turn = dice.drawn(&turns);
            let fetches = turn % 2 == 1;
            let (Means { lacks, .. }, crowds) = self.crowds.iter_mut().nth(turn / 2).expect("as many as were priced");
            let crowd = if fetches { &mut crowds.fetching } else { &mut crowds.going_on };
            if let Some(turn) = crowd.pick(archive, dice) {
                let goer = turn.goer;
                // What is won is held by others, so who fetches would only ever seem to fail.
                if !fetches && turn.is_taken {
                    *crowd.vain.entry(goer.place.room()).or_default() += 1;
                }
                return Some((Aim { end: self.end, lacks: lacks.iter().copied().collect(), fetches, price: goer.price.tries(), beyond: goer.price.tries().saturating_sub(crowd.front.price()) }, turn));
            }
        }
    }
}

/// Tries since the weights were found count at once. Who isn't to go is replaced from her own list: a list that stands at a hard spot would lose its turns to the others.
fn keeps_her_turn(save: &Save, tries: u64, dice: &mut Dice) -> bool {
    dice.chance(rarely_tried(save.tries) as f64 / rarely_tried(tries) as f64)
}

/// Of who is so many tries away: twice as dear, half as often.
pub fn turns_at(price: u64) -> u64 {
    ((1 << 40) / price.max(1)).max(1)
}

struct Drawn<T> {
    those: Vec<T>,
    /// Running sums of their weights
    cumulative: Vec<u64>,
}

impl<T> Default for Drawn<T> {
    fn default() -> Self {
        Drawn { those: Vec::new(), cumulative: Vec::new() }
    }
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
            (self.toward_at, self.sure) = (world.tries, sure.clone());
            self.finding = (!sure.is_empty()).then(|| {
                let world = world.for_who_goes();
                std::thread::spawn(move || {
                    let going = going(&world, &weights(&world.archive));
                    let lost = going.iter().map(|going| (going.end, going.lost)).collect();
                    (world.archive.newest(), lost, going.into_iter().map(Toward::of).filter(|toward| !toward.crowds.is_empty()).collect())
                })
            });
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
        self.lost.retain(|end, _| sure.contains(end));
        self.took += if has_waited { began.elapsed() } else { Duration::ZERO };
    }

    /// And what for, if toward a goal. Who lets her turn pass leaves it to everybody, free or toward a goal: she may be all there is where it fell.
    pub fn pick(&mut self, world: &World, dice: &mut Dice) -> (Id, Option<Aim>) {
        loop {
            if let Some(taken) = self.draw(world, dice) {
                return taken;
            }
        }
    }

    /// None: she lets her turn pass.
    fn draw(&mut self, world: &World, dice: &mut Dice) -> Option<(Id, Option<Aim>)> {
        self.let_join(world);
        let is_for_a_goal = !self.toward.is_empty() && dice.chance(TOWARD_GOALS);
        while is_for_a_goal && !self.toward.is_empty() {
            let turn = dice.below(self.toward.len() as u64) as usize;
            if let Some((aim, Turn { goer, is_taken })) = self.toward[turn].pick(&world.archive, dice) {
                return is_taken.then_some((goer.id, Some(aim)));
            }
            self.toward.remove(turn);
        }
        loop {
            if self.weighed_at.is_none_or(|at| (world.made - at + self.gone) * NEWS > self.crowd.those.len() as u64) {
                self.weigh(world);
            }
            let (id, tries) = self.crowd.pick(dice);
            match world.archive.get(id) {
                Some(save) if keeps_her_turn(save, tries, dice) => return dice.chance(save.takes()).then_some((id, None)),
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
    use super::*;
    use crate::counts::{Entry, Hoard, Kind};
    use crate::keep::Visit;
    use crate::dreams::Dream;
    use crate::goals;
    use crate::lend::{End, Thing};
    use crate::place::Place;
    use crate::roads::To;
    use crate::world::Tried;

    fn holds(item: u8, amount: u8) -> Holding {
        Holding::new([((0, 1), item), ((2, 255), amount)])
    }

    /// Three dreams that came from next door to the end, each taking this.
    fn came(took: &[Thing]) -> Vec<Dream> {
        vec![Dream { room: [1, 0], ends: vec![End { room: [2, 0], took: took.to_vec(), at: 1 }], ..Dream::default() }; 3]
    }

    /// One place's saves: more room for missiles but weak, awake; and strong with less room, asleep. Both can do what dreams did next door.
    fn world(has_goal: bool) -> World {
        let mut world = World::new(vec![0; 3], &[], 100);
        let entry = |byte, mask, kind| Entry { byte, mask, kind };
        world.archive.rehoard(Hoard(vec![entry(0, 1, Kind::Item), entry(1, 255, Kind::Item), entry(2, 255, Kind::Proven)]), Vec::new());
        for (id, held) in (1..).zip([vec![1, 2, 1], vec![1, 1, 9]]) {
            let place = Place::Scroll { room: [0, 0], cell: [0, 0], health: None };
            let save = Save { place, visit: Visit { held, length: 1 }, parent: Id(0), position: [0, 0], look: id as i64, style: Vec::new(), at: 0, tries: 0, stayed: 0, found: 0, ground: Id(id), before: None, came_in: None, state: Default::default() };
            world.archive.offer(Id(id), save);
        }
        if has_goal {
            world.rooms = [([0, 0], 0), ([1, 0], 1)].into_iter().collect();
            world.roads.tried(0, &holds(0, 0));
            world.roads.came(0, &holds(0, 0), To::Room(1));
            world.dreams = came(&[ITEM]);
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
        world.dreams = came(&[ITEM, FIVE]);
        world
    }

    /// Toward the goal, by the prices as they were found: each as if it were the first.
    fn first_turns(world: &World, choice: &mut Choice) -> Vec<(Id, Aim)> {
        let mut dice = Dice::new(&[1]);
        let mut first = || {
            choice.toward.iter_mut().flat_map(|toward| toward.crowds.values_mut()).for_each(|crowds| crowds.going_on.vain.clear());
            choice.pick(world, &mut dice)
        };
        (0..20_000).filter_map(|_| { let (id, aim) = first(); Some((id, aim?)) }).collect()
    }

    /// Of all turns toward the goal each save's part, and what it was sent for.
    fn parts(world: &World, choice: &mut Choice) -> BTreeMap<u64, (f64, Aim)> {
        let aims = first_turns(world, choice);
        let mut parts: BTreeMap<u64, (f64, Aim)> = BTreeMap::new();
        aims.iter().for_each(|(id, aim)| parts.entry(id.0).or_insert((0.0, aim.clone())).0 += 1.0 / aims.len() as f64);
        parts
    }

    fn is_near(part: f64, right: f64) -> bool {
        (part - right).abs() < 0.02
    }

    #[test]
    fn who_begins_to_use_up_what_she_held_goes_beside_the_others() {
        let mut world = world_of_a_door();
        (3..13).for_each(|id| { world.archive.offer(Id(id), next_door(&world, id, [0, 0, 0])); });
        let mut choice = choice(&world);
        let part = |parts: &BTreeMap<u64, (f64, Aim)>, ids: std::ops::Range<u64>| parts.range(ids).map(|(_, (part, _))| part).sum::<f64>();
        let before = parts(&world, &mut choice);
        assert!([1..2, 2..3].into_iter().all(|ids| is_near(part(&before, ids), 0.25)) && is_near(part(&before, 3..13), 0.5), "who holds all is a room further back, and so is who lacks but the supply");
        // One comes next door with all, and one try after another shoots.
        [(13, 9), (14, 4), (15, 3)].into_iter().for_each(|(id, supply)| { let save = next_door(&world, id, [1, 1, supply]); found(&mut world, &mut choice, id, save) });
        let after = parts(&world, &mut choice);
        let turns = 1.0 + 1.0 + 1.0 + 1.0 / 2.0 + 1.0; // of 2 and 13, of 14, of 15, of 1 a room further back, of those without the item
        assert!([14, 15].iter().all(|id| is_near(after[id].0, 1.0 / turns)) && is_near(part(&after, 3..13), 1.0 / turns), "{after:?}");
        let aim = |lacks: Vec<Thing>| Aim { end: [2, 0], lacks, fetches: false, price: 1, beyond: 0 };
        assert_eq!([13, 14, 3].map(|id| after[&id].1.clone()), [aim(vec![]), aim(vec![FIVE]), aim(vec![ITEM, FIVE])]);
        world.tries = 1000;
        choice.new_round(&world);
        let anew = parts(&world, &mut choice);
        assert!(anew.iter().all(|(id, (part, _))| is_near(*part, after[id].0) || [2, 13].contains(id)), "found anew it is the same: {anew:?}");
    }

    #[test]
    fn twice_as_dear_has_half_the_turns() {
        let mut world = world(true);
        (world.dreams[0].tries, world.dreams[0].ends[0].at) = (Some(0), 0);
        (0..3).for_each(|_| world.roads.tried(1, &holds(0, 0)));
        world.archive.offer(Id(3), next_door(&world, 3, [0, 0, 0]));
        let parts = parts(&world, &mut choice(&world));
        assert_eq!([1, 3].map(|id| parts[&id].1.price), [2, 4], "vain tries without the item say nothing about who holds it");
        assert!(is_near(parts[&3].0, 1.0 / 3.0), "{parts:?}");
    }

    /// 43,000 tries in one room went at one price: that is found anew after one hundredth more tries only.
    #[test]
    fn failing_costs_a_crowd_its_turns_before_who_goes_is_found_anew() {
        let mut world = world(true);
        (world.dreams[0].tries, world.dreams[0].ends[0].at) = (Some(0), 0);
        (0..999).for_each(|_| world.roads.tried(1, &holds(0, 0)));
        world.archive.offer(Id(3), next_door(&world, 3, [0, 0, 0]));
        let (mut choice, mut dice) = (choice(&world), Dice::new(&[1]));
        let mut hers = |world: &World, choice: &mut Choice, turns: usize| (0..turns).filter_map(|_| { let (id, aim) = choice.pick(world, &mut dice); Some((id, aim?)) }).filter(|(id, _)| *id != Id(3)).collect::<Vec<_>>();
        assert!(hers(&world, &mut choice, 100).len() > 40, "of about 50 toward the goal");
        let many = hers(&world, &mut choice, 4000);
        assert!((1200..1500).contains(&many.len()), "{}: not 1996 of 2000, for once she has failed a thousand times both are as dear", many.len());
        assert!(many.iter().all(|(_, aim)| (aim.price, aim.beyond) == (2, 0)), "what her way was reckoned to cost");
        let near = next_door(&world, 4, [1, 2, 1]);
        found(&mut world, &mut choice, 4, near);
        assert!(hers(&world, &mut choice, 100).len() > 40, "one came nearer");
        hers(&world, &mut choice, 4000);
        choice.toward[0].crowds.values_mut().filter(|crowds| crowds.going_on.front.ids().any(|id| id == Id(4))).for_each(|crowds| crowds.going_on.front = Front::default());
        let as_near = next_door(&world, 5, [1, 2, 1]);
        found(&mut world, &mut choice, 5, as_near);
        assert!(hers(&world, &mut choice, 1000).len() < 440, "of about 500: one came as near again, once the nearest were gone");
    }

    /// The dreams took ten of the supply, which can be won where the saves stand; so many vain tries next door, and so many to come there.
    fn world_to_fill_up_in(vain: usize, on_the_way: usize) -> World {
        let mut world = world(true);
        world.dreams = came(&[Thing { least: 10, ..FIVE }]);
        world.gained.entry((2, 255)).or_default().insert([0, 0], 1);
        let full = Holding::new([((2, 255), 255)]);
        (0..on_the_way).for_each(|_| { world.roads.tried(0, &full); world.roads.came(0, &holds(0, 0), To::Won(2, 255)); });
        world.roads.came(0, &holds(0, 0), To::Won(2, 255));
        (0..vain).for_each(|_| world.roads.tried(1, &full));
        world
    }

    /// Of all turns toward the goal.
    fn part_of_fetching(world: &World, choice: &mut Choice) -> f64 {
        let aims = first_turns(world, choice);
        aims.iter().filter(|(_, aim)| aim.fetches).count() as f64 / aims.len() as f64
    }

    #[test]
    fn filling_up_takes_no_more_turns_than_going_on() {
        let mut world = world_to_fill_up_in(200, 0);
        world.archive.offer(Id(3), next_door(&world, 3, [0, 0, 0]));
        let aims: Vec<Aim> = parts(&world, &mut choice(&world)).into_values().map(|(_, aim)| aim).collect();
        assert!(aims.iter().all(|aim| aim.price > 200), "she has to go on from there: {aims:?}");
        assert!(is_near(part_of_fetching(&world, &mut choice(&world)), 2.0 / 5.0), "three go on, each with another amount, and two of them know where to fill up");
        let (mut choice_, mut dice) = (choice(&world), Dice::new(&[1]));
        let aims: Vec<Aim> = (0..20_000).filter_map(|_| choice_.pick(&world, &mut dice).1).collect();
        assert!(is_near(aims.iter().filter(|aim| aim.fetches).count() as f64 / aims.len() as f64, 2.0 / 5.0), "nor once going on has failed thousands of times");
        world.rooms.insert([5, 5], 2);
        world.gained.get_mut(&(2, 255)).unwrap().insert([5, 5], 1);
        world.archive.offer(Id(4), Save { place: Place::Scroll { room: [5, 5], cell: [0, 0], health: None }, ..next_door(&world, 4, [0, 0, 3]) });
        assert!(!parts(&world, &mut choice(&world)).contains_key(&4), "she can fill up, but nobody knows a way on from there");
    }

    #[test]
    fn once_the_nearest_who_goes_on_is_gone_the_turns_are_as_if_found_anew() {
        let mut world = world_to_fill_up_in(0, 300);
        world.archive.offer(Id(3), next_door(&world, 3, [0, 0, 9]));
        let mut choice_before = choice(&world);
        world.archive.lose(&[Id(3)]);
        let [after, anew] = [&mut choice_before, &mut choice(&world)].map(|choice| part_of_fetching(&world, choice));
        assert!(is_near(after, 0.5) && is_near(anew, 0.5), "by what filling up alone costs it would have nearly all: {after} {anew}");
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
        assert_eq!((choice.toward[0].crowds.len(), parts(&world, &mut choice).len()), (1, 2));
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
        assert_eq!(fronts(&choice), [[3]], "what it costs who lacks what it takes, as 4, nobody has asked yet, and 5 wasn't kept");
        let parts = parts(&world, &mut choice);
        assert!(is_near(parts[&3].0, 0.5), "{parts:?}");
        assert!(parts.iter().all(|(id, (_, aim))| (aim.price, aim.beyond) == if *id < 3 { (2, 1) } else { (1, 0) }));
        let vain = |choice: &Choice| choice.toward[0].crowds.values().map(|crowds| crowds.going_on.failed()).sum::<u64>();
        let (before, mut dice) = (vain(&choice), Dice::new(&[2]));
        let from_nearest = (0..100).filter(|_| choice.pick(&world, &mut dice).1.is_some_and(|aim| aim.beyond == 0)).count() as u64;
        assert_eq!(vain(&choice) - before, from_nearest, "who begins a room further back says nothing about the nearest");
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
        assert_eq!(fronts(&choice)[0].len(), 100, "undrawn");
        assert!(world.archive.find(Id(101)).is_none() && is_near(parts(&world, &mut choice)[&102].0, 0.5), "half is the front's");
        assert_eq!(fronts(&choice), [[102]]);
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
        choice.toward[0].crowds.values().map(|crowds| crowds.going_on.front.ids().map(|id| id.0).collect()).collect()
    }

    #[test]
    fn who_was_found_while_who_goes_was_asked_goes_on_in_the_new_answer() {
        let (mut world, mut choice) = (world(true), Choice::new(2));
        let answered = |world: &World, choice: &mut Choice| while { choice.new_round(world); choice.finding.is_some() } { std::thread::yield_now() };
        choice.new_round(&world);
        world.archive.offer(Id(3), next_door(&world, 3, [1, 2, 1]));
        answered(&world, &mut choice);
        assert_eq!(fronts(&choice), [[3]]);
        world.tries = 1000;
        answered(&world, &mut choice);
        assert_eq!(fronts(&choice), [[3]], "who was in the answer doesn't join again");
    }

    #[test]
    fn who_joins_is_priced_by_what_she_holds() {
        let mut world = world(true);
        let things = BTreeSet::from([(2, 255)]);
        let mut toward = Toward { end: [2, 0], takes: Vec::new(), things: things.clone(), doors: BTreeSet::new(), crowds: BTreeMap::new() };
        for (much, price) in [(2, 4), (1, 90)] {
            let goer = Goer { id: Id(much as u64), place: world.archive.get(Id(1)).unwrap().place, price: (price + 1).into(), tries: 0 };
            let crowd = Crowd { front: Front::of([goer].iter()), far: Arc::new([(1, price.into())].into_iter().collect()), ..Crowd::default() };
            toward.crowds.insert(Means::of(&[], &things, &world.archive.hoard, &[1, 2, much]), Crowds { going_on: crowd, fetching: Crowd::default() });
        }
        for (id, much) in [(3, 1), (4, 0), (5, 9)] {
            world.archive.offer(Id(id), next_door(&world, id, [1, 2, much]));
            world.archive.tried(Id(id), None, 1, false);
            toward.join(&world, Id(id));
        }
        let fronts: Vec<(u64, Vec<Id>)> = toward.crowds.values().map(|crowds| (crowds.going_on.front.price(), crowds.going_on.front.ids().collect())).collect();
        assert_eq!(fronts, [(90, vec![Id(3)]), (5, vec![Id(2)]), (4, vec![Id(5)])], "who holds more than any goes as the nearest who hold less, and nobody knows a way for who holds nothing");
        let joined = toward.crowds.values_mut().last().unwrap().going_on.pick(&world.archive, &mut Dice::new(&[1])).unwrap().goer;
        assert_eq!((joined.price.tries(), joined.tries), (4, 1), "her own tries");
    }

    #[test]
    fn who_joins_on_a_spot_begins_with_all_that_was_tried_there() {
        let mut world = world(true);
        let mut choice = choice(&world);
        let price = |world: &mut World, choice: &mut Choice, id: u64| {
            found(world, choice, id, next_door(world, id, [1, 2, 1]));
            choice.let_join(world);
            choice.toward[0].crowds.values().find_map(|crowds| crowds.going_on.front.goer(Id(id))).map(|goer| goer.price.tries())
        };
        world.roads.things = goals::taken(&world.dreams);
        let fresh = price(&mut world, &mut choice, 3).unwrap();
        for id in [4, 5] {
            let held = world.archive.hoard.held(&[1, 2, 1]);
            (0..7).for_each(|_| world.tried(Tried { spot: Some([id, 0]), held: held.clone(), came: vec![[1, 0]], ..Tried::default() }));
        }
        assert_eq!([4, 6].map(|id| price(&mut world, &mut choice, id).unwrap()), [fresh + 7, fresh]);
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
        (0..99).for_each(|_| world.archive.tried(Id(2), None, 1, false));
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

    #[test]
    fn who_is_nearest_keeps_the_turns_of_the_nearest_however_often_she_was_tried_since() {
        let mut world = world(true);
        world.archive.offer(Id(3), next_door(&world, 3, [1, 2, 1]));
        let mut choice = choice(&world);
        (0..9999).for_each(|_| world.archive.tried(Id(3), None, 1, false));
        let parts = parts(&world, &mut choice);
        assert!(is_near(parts[&3].0, 0.5), "{parts:?}");
    }

    #[test]
    fn goals_have_their_half_however_often_the_few_who_go_were_tried() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        (3..203).for_each(|id| { world.archive.offer(Id(id), Save { place: Place::Scroll { room: [0, 0], cell: [id as i64, 0], health: None }, ..next_door(&world, id, [0, 0, 0]) }); });
        let mut choice = choice(&world);
        let toward = (0..4000).filter(|_| { let (id, aim) = choice.pick(&world, &mut dice); world.archive.tried(id, None, 1, false); aim.is_some() }).count();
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
        (0..99).for_each(|_| world.archive.tried(Id(201), None, 1, false));
        assert!((0.03..0.25).contains(&(turns(&world) / before)), "a tenth as often, by the root of a hundred");
    }

    #[test]
    fn whose_tries_never_leave_her_spot_lets_turns_pass_free_or_toward_a_goal() {
        let mut nearest = world(true);
        nearest.archive.offer(Id(3), next_door(&nearest, 3, [1, 2, 1]));
        for (mut world, id) in [(nearest, Id(3)), (many(), Id(201))] {
            let mut dice = Dice::new(&[1]);
            let mut turns = |world: &World| {
                let mut choice = choice(world);
                (0..100_000).filter(|_| choice.pick(world, &mut dice).0 == id).count() as f64
            };
            let tried = |world: &mut World, times, stayed| (0..times).for_each(|_| world.archive.tried(id, None, 1, stayed));
            tried(&mut world, 9, false);
            let before = turns(&world);
            tried(&mut world, 9, true);
            assert!((0.04..0.2).contains(&(turns(&world) / before)), "a tenth, and what others leave her more");
            tried(&mut world, 1, false);
            assert!(turns(&world) / before > 0.6, "less by nothing but the tries she had");
        }
    }

    #[test]
    fn a_goal_that_only_lost_saves_go_to_leaves_its_turns_to_others() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        let elsewhere = Save { place: Place::Scroll { room: [5, 0], cell: [0, 0], health: None }, ..world.archive.get(Id(1)).unwrap().clone() };
        world.archive.offer(Id(5), elsewhere);
        [1, 2].iter().for_each(|&id| (0..999).for_each(|_| world.archive.tried(Id(id), None, 1, true)));
        let mut choice = choice(&world);
        let toward = (0..1000).filter(|_| choice.pick(&world, &mut dice).1.is_some()).count() as u64;
        assert!(toward < 20);
        let crowds = choice.toward.iter().flat_map(|toward| toward.crowds.values());
        assert!(crowds.flat_map(|crowds| crowds.going_on.vain.values()).sum::<u64>() <= toward, "a turn she let pass is no try");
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
    fn nobody_is_looked_for_while_there_is_nowhere_to_go_and_at_once_when_there_is() {
        let (mut world, mut choice) = (world(true), Choice::new(2));
        let dreams = std::mem::take(&mut world.dreams);
        for tries in [0, 1000] {
            world.tries = tries;
            choice.new_round(&world);
            assert!(choice.finding.is_none());
        }
        for _ in 0..2 {
            world.dreams = dreams.clone();
            choice.new_round(&world);
            assert!(choice.finding.is_some(), "nobody tried since");
            while choice.finding.is_some() { choice.new_round(&world); }
            assert_eq!(choice.toward.len(), 1);
            world.dreams.clear();
            choice.new_round(&world);
            assert!(choice.finding.is_none() && choice.toward.is_empty() && choice.lost.is_empty());
        }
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
