//! Which save is played next: rarely tried ones, few at their place, with a rare look, on young ground.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;
use std::thread::JoinHandle;
use std::time::{Duration, Instant};

use rustc_hash::{FxHashMap, FxHashSet};

use crate::archive::{Archive, Save};
use crate::dice::Dice;
use crate::front::Front;
use crate::goals::{going, sure_ends, Aim, Dreamt, Goer, Party, Steps};
use crate::lend::Thing;
use crate::lines::Id;
use crate::place::Point;
use crate::world::World;

const NEWS: u64 = 50; // the saves are weighed anew once one in so many is new or gone: weighing takes 10 ms at 80,000 saves, and all wait

const TOWARD_GOALS: f64 = 0.5; // of the tries while there are goals: with run::DREAMS a third of the frames each for free play, goals and dreaming (Josh, Dec 25)

/// By end, how many knew no way
type Lost = BTreeMap<Point, usize>;

pub struct Choice {
    threads: usize,
    /// With each its tries when they were weighed
    crowd: Drawn<(Id, u64)>,
    /// The run's saves made when they were weighed, and how often one that is gone was drawn since; None: they are to be weighed
    weighed_at: Option<u64>,
    gone: u64,
    toward: Vec<Toward>,
    /// Found meanwhile: that can take a second and more, and the world stands still for whoever reads it
    finding: Option<JoinHandle<(Lost, Vec<Toward>)>>,
    /// The run's tries when that was asked, and which ends were sure
    toward_at: u64,
    sure: Vec<Point>,
    pub lost: Lost,
    /// All that everybody waited for who goes
    pub took: Duration,
}

/// Who goes toward an end. The dice are equal for each crowd, but one whose saves were tried since steps back more often
struct Toward {
    end: Point,
    crowds: Vec<Crowd>,
}

struct Crowd {
    lacks: Option<Arc<BTreeSet<Thing>>>,
    front: Front,
    /// Who joins the front is priced by her ways: by those of two who hold different things the same room is not as near
    cheapest: Option<Goer>,
    saves: Drawn<Goer>,
    steps: Steps,
}

impl Crowd {
    /// If the save is as near as the front.
    fn join(&mut self, world: &World, end: &Dreamt, id: Id) {
        if let Some(goer) = self.cheapest.as_ref().and_then(|cheapest| cheapest.leads(world, end, id, &self.steps)) {
            self.front.join(goer);
        }
    }
}

/// Toward what a save was drawn, and with whom.
pub struct Sent {
    pub aim: Aim,
    goer: Goer,
    crowd: Option<Arc<BTreeSet<Thing>>>,
}

impl Toward {
    fn of(end: Point, parties: Vec<Party>) -> Self {
        let crowd = |Party { lacks, turns, steps }| {
            let front = if lacks.is_some() { Front::of(turns.iter().map(|(goer, _)| goer)) } else { Front::default() };
            let cheapest = turns.iter().map(|(goer, _)| goer).min_by_key(|goer| goer.price).cloned();
            Crowd { lacks, front, cheapest, saves: Drawn::of(turns.into_iter()), steps }
        };
        Toward { end, crowds: parties.into_iter().map(crowd).collect() }
    }

    fn pick(&self, dice: &mut Dice) -> Sent {
        let crowd = one_of(&self.crowds, dice);
        let goer = if !crowd.front.is_empty() && dice.chance(0.5) { crowd.front.pick(dice) } else { crowd.saves.pick(dice) };
        let fetches = crowd.lacks.as_ref().is_some_and(|lacks| !lacks.is_empty());
        Sent { aim: Aim { end: self.end, lacks: goer.lacks.iter().copied().collect(), fetches, price: goer.price, beyond: goer.beyond }, goer, crowd: crowd.lacks.clone() }
    }

    /// The saves that joined a front since this was asked for go on in it.
    fn go_on_from(&mut self, world: &World, before: &Toward) {
        let Some(end) = world.ends.get(&self.end) else { return };
        for crowd in &mut self.crowds {
            let Some(before) = before.crowds.iter().find(|before| before.lacks.is_some() && before.lacks == crowd.lacks) else { continue };
            let known: FxHashSet<Id> = crowd.saves.those.iter().map(|goer| goer.id).collect();
            for id in before.front.ids().filter(|id| !known.contains(id)) {
                crowd.join(world, end, id);
            }
        }
    }

    /// A save that is gone.
    fn forget(&mut self, id: Id, archive: &Archive) {
        for crowd in self.crowds.iter_mut().filter(|crowd| !crowd.front.is_empty()) {
            crowd.front.leave(id);
            if crowd.front.is_empty() {
                crowd.front = Front::of(crowd.saves.those.iter().filter(|goer| archive.find(goer.id).is_some()));
            }
        }
    }
}

fn one_of<'a, T>(all: &'a [T], dice: &mut Dice) -> &'a T {
    &all[dice.below(all.len() as u64) as usize]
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
        Choice { threads, crowd: Drawn::default(), weighed_at: None, gone: 0, toward: Vec::new(), finding: None, toward_at: 0, sure: Vec::new(), lost: BTreeMap::new(), took: Duration::ZERO }
    }

    /// Saves may have gone, or hold something else. Call it from one thread always: malloc keeps the room of a freed copy for the thread that made it.
    pub fn new_round(&mut self, world: &World) {
        self.weighed_at = None;
        self.find_who_goes(world);
    }

    /// One hundredth more tries hardly change it. Many threads play on by the last answer; one alone waits, so that it plays the same by the same dice.
    fn find_who_goes(&mut self, world: &World) {
        let sure: Vec<Point> = sure_ends(world).map(|(end, _)| end).collect();
        self.toward.retain(|toward| sure.contains(&toward.end));
        let is_due = self.finding.is_none() && (world.tries * 100 >= self.toward_at * 101 || sure != self.sure);
        let began = Instant::now();
        if is_due {
            let world = world.for_who_goes();
            (self.toward_at, self.sure) = (world.tries, sure);
            self.finding = Some(std::thread::spawn(move || {
                let going = going(&world, &weights(&world.archive));
                let lost = going.iter().map(|going| (going.end, going.lost)).collect();
                (lost, going.into_iter().filter(|going| !going.parties.is_empty()).map(|going| Toward::of(going.end, going.parties)).collect())
            }));
        }
        if let Some(found) = self.finding.take_if(|finding| self.threads == 1 || finding.is_finished()) {
            let (lost, mut toward) = found.join().expect("finding who goes failed");
            for toward in &mut toward {
                if let Some(before) = self.toward.iter().find(|before| before.end == toward.end) {
                    toward.go_on_from(world, before);
                }
            }
            (self.lost, self.toward) = (lost, toward);
        }
        self.took += if is_due { began.elapsed() } else { Duration::ZERO };
    }

    /// And what for, if toward a goal.
    pub fn pick(&mut self, world: &World, dice: &mut Dice) -> (Id, Option<Sent>) {
        let archive = &world.archive;
        loop {
            if self.weighed_at.is_none_or(|at| (world.made - at + self.gone) * NEWS > self.crowd.those.len() as u64) {
                self.weigh(world);
            }
            let (id, tries, sent) = if !self.toward.is_empty() && dice.chance(TOWARD_GOALS) {
                let sent = one_of(&self.toward, dice).pick(dice);
                (sent.goer.id, sent.goer.tries, Some(sent))
            } else {
                let (id, tries) = self.crowd.pick(dice);
                (id, tries, None)
            };
            // Tries since the weights were found count at once: else one save that stands alone at its price is sent over and over.
            let save = if sent.is_some() { archive.find(id) } else { archive.get(id) };
            match save {
                Some(save) if dice.chance(rarely_tried(save.tries) as f64 / rarely_tried(tries) as f64) => return (id, sent),
                Some(_) => (),
                None => {
                    self.gone += 1;
                    if archive.find(id).is_none() {
                        self.toward.iter_mut().for_each(|toward| toward.forget(id, archive));
                    }
                }
            }
        }
    }

    /// A save that a try toward a goal made goes on at once if it is as near as the nearest.
    pub fn found(&mut self, world: &World, Sent { aim, crowd: lacks, .. }: &Sent, id: Id) {
        let Some(end) = world.ends.get(&aim.end) else { return };
        let crowds = self.toward.iter_mut().filter(|toward| toward.end == aim.end).flat_map(|toward| &mut toward.crowds);
        for crowd in crowds.filter(|crowd| lacks.is_some() && crowd.lacks == *lacks) {
            crowd.join(world, end, id);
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
        let aims: Vec<Aim> = (0..99).filter_map(|_| choice.pick(&world, &mut dice).1).map(|sent| sent.aim).collect();
        assert!(aims.iter().all(|aim| *aim == Aim { end: [2, 0], lacks: Vec::new(), fetches: false, price: 2, beyond: 0 }), "one try to come through, one to win");
    }

    /// A dream took the item from next door, where ten saves stand that haven't got it; the two who have it are a room further back.
    #[test]
    fn those_next_door_go_as_often_as_those_who_hold_all_it_took() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        for id in 3..13 {
            let place = Place::Scroll { room: [1, 0], cell: [id as i64, 0], health: None };
            world.archive.offer(Id(id), Save { place, visit: Visit { held: vec![0, 0, 0], length: 1 }, ..world.archive.get(Id(1)).unwrap().clone() });
        }
        let mut choice = choice(&world);
        let aims: Vec<(Id, Aim)> = (0..4000).map(|_| choice.pick(&world, &mut dice)).filter_map(|(id, sent)| Some((id, sent?.aim))).collect();
        let (strong, weak): (Vec<_>, Vec<_>) = aims.into_iter().partition(|(id, _)| id.0 < 3);
        assert!((0.9..1.1).contains(&(weak.len() as f64 / strong.len() as f64)), "{} and {}", weak.len(), strong.len());
        let item = Thing { byte: 0, bits: 1, least: 1 };
        assert!(weak.iter().all(|(_, aim)| *aim == Aim { end: [2, 0], lacks: vec![item], fetches: false, price: 1, beyond: 0 }));
        assert!(strong.iter().all(|(_, aim)| aim.lacks.is_empty()));
    }

    /// Who holds all stands two rooms from the end. A try of hers comes next door.
    #[test]
    fn who_came_nearer_goes_on_before_who_goes_is_found_anew() {
        let (mut world, mut dice) = (world(true), Dice::new(&[1]));
        let mut choice = choice(&world);
        let (parent, sent) = std::iter::repeat_with(|| choice.pick(&world, &mut dice)).find_map(|(id, sent)| Some((id, sent?))).unwrap();
        let stands = |held: Vec<u8>, cell| {
            let place = Place::Scroll { room: [1, 0], cell: [cell, 0], health: None };
            Save { place, visit: Visit { held, length: 1 }, parent, ..world.archive.get(Id(1)).unwrap().clone() }
        };
        let (near, weak) = (stands(vec![1, 2, 1], 16), stands(vec![0, 2, 1], 17));
        world.archive.offer(Id(3), near);
        world.archive.offer(Id(4), weak);
        world.rooms.insert([5, 0], 2);
        world.archive.offer(Id(7), Save { place: Place::Scroll { room: [5, 0], cell: [80, 0], health: None }, ..world.archive.get(Id(3)).unwrap().clone() });
        choice.found(&world, &sent, Id(7));
        assert!(!fronts(&choice).concat().contains(&7), "nor before anybody is nearer");
        [3, 4, 5].into_iter().for_each(|id| choice.found(&world, &sent, Id(id)));
        let mut turns = |world: &World, choice: &mut Choice| {
            let goers: Vec<(Id, Aim)> = (0..4000).filter_map(|_| { let (id, sent) = choice.pick(world, &mut dice); Some((id, sent?.aim)) }).collect();
            assert!(goers.iter().all(|(id, _)| id.0 < 4), "4 lacks what it takes, 5 wasn't kept, 7 knows no way");
            assert!(goers.iter().all(|(id, aim)| aim.price == if id.0 == 3 { 1 } else { 2 } && aim.beyond == 0));
            goers.iter().filter(|(id, _)| id.0 == 3).count() as f64 / goers.len() as f64
        };
        assert!((0.45..0.55).contains(&turns(&world, &mut choice)));
        let better = Save { visit: Visit { held: vec![1, 2, 9], length: 1 }, ..world.archive.get(Id(3)).unwrap().clone() };
        world.archive.offer(Id(6), better);
        assert!(world.archive.find(Id(3)).is_none());
        assert_eq!(turns(&world, &mut choice), 0.0, "she is gone, and who is next nearest goes");
        assert_eq!(fronts(&choice), [[1, 2]]);
    }

    /// As a save that a try toward the goal left next door, of like holdings as the first.
    fn next_door(world: &World, id: u64) -> Save {
        Save { place: Place::Scroll { room: [1, 0], cell: [id as i64, 0], health: None }, parent: Id(1), ..world.archive.get(Id(1)).unwrap().clone() }
    }

    fn fronts(choice: &Choice) -> Vec<Vec<u64>> {
        choice.toward[0].crowds.iter().map(|crowd| crowd.front.ids().map(|id| id.0).collect()).collect()
    }

    fn sent(world: &World, choice: &mut Choice, is_it: impl Fn(&Sent) -> bool) -> Sent {
        let mut dice = Dice::new(&[1]);
        std::iter::repeat_with(|| choice.pick(world, &mut dice)).find_map(|(_, sent)| sent.filter(&is_it)).unwrap()
    }

    #[test]
    fn who_joined_while_who_goes_was_found_goes_on_in_the_new_answer() {
        let (mut world, mut choice) = (world(true), Choice::new(2));
        let answered = |world: &World, choice: &mut Choice| while { choice.new_round(world); choice.finding.is_some() } { std::thread::yield_now() };
        answered(&world, &mut choice);
        let sent = sent(&world, &mut choice, |_| true);
        world.tries = 1000;
        choice.new_round(&world);
        world.archive.offer(Id(3), next_door(&world, 3));
        choice.found(&world, &sent, Id(3));
        answered(&world, &mut choice);
        assert_eq!(fronts(&choice), [[3]]);
        assert_eq!(choice.toward[0].crowds[0].front.pick(&mut Dice::new(&[1])).price, 1);
    }

    /// Who stands on the better spot holds something else, and by her ways even next door is further than the front's room is by the other's.
    #[test]
    fn who_joins_is_priced_by_the_ways_of_the_cheapest() {
        let mut world = world(true);
        world.archive.offer(Id(3), next_door(&world, 3));
        world.archive.tried(Id(3), None, 1);
        let near = world.archive.get(Id(3)).unwrap().place;
        let at = world.archive.get(Id(1)).unwrap().place;
        let dear = Goer::at(1, at, 12, 2, 0).with_ways(&[(0, 12), (1, 10)]);
        let cheap = Goer::at(2, at, 5, 3, 0).with_ways(&[(0, 5), (1, 4)]);
        let party = Party { lacks: Some(Arc::default()), turns: vec![(dear, 1), (cheap, 1)], steps: [(near, 7)].into_iter().collect() };
        let mut crowd = Toward::of([2, 0], vec![party]).crowds.remove(0);
        assert_eq!(crowd.front.ids().collect::<Vec<_>>(), [Id(1)]);
        crowd.join(&world, &world.ends[&[2, 0]], Id(3));
        assert_eq!(crowd.front.ids().collect::<Vec<_>>(), [Id(3)]);
        let joined = crowd.front.pick(&mut Dice::new(&[1]));
        assert_eq!((joined.price, joined.beyond, joined.steps, joined.tries), (4, 0, 7, 1), "her own, not the cheapest's");
    }

    /// Nobody has the item, and it is known where it is won.
    #[test]
    fn who_went_from_next_door_joins_nobody_who_goes_to_win_it() {
        let mut world = world(true);
        let weak = |save: Save| Save { visit: Visit { held: vec![0, 2, 1], length: 1 }, ..save };
        let far = weak(world.archive.get(Id(1)).unwrap().clone());
        let [near, follower] = [4, 5].map(|id| weak(next_door(&world, id)));
        let hoard = world.archive.hoard.clone();
        world.archive = Archive::new(100);
        world.archive.rehoard(hoard, Vec::new());
        world.archive.offer(Id(3), far);
        world.archive.offer(Id(4), near);
        world.roads.came(0, &Holding::default(), To::Won(0, 1));
        let mut choice = choice(&world);
        let before = fronts(&choice);
        let sent = sent(&world, &mut choice, |sent| !sent.aim.fetches);
        assert_eq!((sent.goer.id, before.iter().filter(|front| !front.is_empty()).count()), (Id(4), 1));
        world.archive.offer(Id(5), follower);
        choice.found(&world, &sent, Id(5));
        assert_eq!(fronts(&choice), before);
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
