//! Which save is played next: rarely tried ones, few at their place, with a rare look, on young ground.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::time::{Duration, Instant};

use rustc_hash::FxHashMap;

use crate::archive::{Archive, Save};
use crate::dice::Dice;
use crate::goals::{going, sure_ends, Aim, Equal, Goer, Party};
use crate::lines::Id;
use crate::place::Point;
use crate::world::World;

const REUSE: usize = 200; // choices by the same weights: at least this many, or a thousandth of the archive

const TOWARD_GOALS: f64 = 0.5; // of the tries while there are goals: with run::DREAMS a third of the frames each for free play, goals and dreaming (Josh, Dec 25)

#[derive(Default)]
pub struct Choice {
    crowd: Drawn<Id>,
    left: usize,
    toward: Vec<Toward>,
    /// The run's tries when that was found, and which ends were sure
    toward_at: u64,
    sure: Vec<Point>,
    /// Of each of them, how many knew no way
    pub lost: BTreeMap<Point, usize>,
    /// All that finding who goes has taken; the other threads wait for it
    pub took: Duration,
}

/// Who goes toward an end; each crowd is drawn as often as another, for nobody knows which gets there first
struct Toward {
    end: Point,
    crowds: Vec<Crowd>,
}

struct Crowd {
    fetches: bool,
    turns: [(Equal, Drawn<Goer>); 2],
}

impl Toward {
    fn of(end: Point, parties: Vec<Party>) -> Self {
        Toward { end, crowds: parties.into_iter().map(|party| Crowd { fetches: party.fetches, turns: party.turns.map(|(equal, saves)| (equal, Drawn::of(saves.into_iter()))) }).collect() }
    }

    fn pick(&self, dice: &mut Dice) -> (Goer, Aim) {
        let crowd = one_of(&self.crowds, dice);
        let (equal, saves) = one_of(&crowd.turns, dice);
        let goer = saves.pick(dice);
        let aim = Aim { end: self.end, lacks: goer.lacks.iter().copied().collect(), fetches: crowd.fetches, price: goer.price, beyond: goer.beyond, equal: *equal };
        (goer, aim)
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
    /// Saves may have gone, or hold something else. Who goes toward goals stays: to find that can take longer than a round.
    pub fn new_round(&mut self) {
        self.left = 0;
    }

    /// And what for, if toward a goal.
    pub fn pick(&mut self, world: &World, dice: &mut Dice) -> (Id, Option<Aim>) {
        let archive = &world.archive;
        loop {
            if self.left == 0 || archive.len() * 100 > self.crowd.those.len() * 101 {
                self.weigh(world);
            }
            self.left -= 1;
            if !self.toward.is_empty() && dice.chance(TOWARD_GOALS) {
                let (goer, aim) = one_of(&self.toward, dice).pick(dice);
                // Tries since who goes was found count at once: else one save that stands alone at its price is sent over and over.
                if archive.find(goer.id).is_some_and(|save| dice.chance(rarely_tried(save.tries) as f64 / rarely_tried(goer.tries) as f64)) {
                    return (goer.id, Some(aim));
                }
                continue;
            }
            let id = self.crowd.pick(dice);
            if archive.get(id).is_some() {
                return (id, None);
            }
            self.left = 0;
        }
    }

    fn weigh(&mut self, world: &World) {
        let weight = weights(&world.archive);
        // Finding who goes can take longer than a thousand tries, and one more hardly changes it.
        let sure: Vec<Point> = sure_ends(world).map(|(end, _)| end).collect();
        if world.tries * 100 >= self.toward_at * 101 || sure != self.sure {
            let began = Instant::now();
            let going = going(world, &weight);
            self.lost = going.iter().map(|going| (going.end, going.lost)).collect();
            self.toward = going.into_iter().filter(|going| !going.parties.is_empty()).map(|going| Toward::of(going.end, going.parties)).collect();
            (self.toward_at, self.sure) = (world.tries, sure);
            self.took += began.elapsed();
        }
        self.crowd = Drawn::of(world.archive.saves().map(|(id, save)| (id, weight(save))));
        self.left = REUSE.max(self.crowd.those.len() / 1000);
    }
}

fn cumulative(weights: Vec<u64>) -> impl Iterator<Item = u64> {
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
fn rarely_tried(tries: u64) -> u64 {
    ((1u64 << 40) / (1 + tries)).isqrt()
}

#[cfg(test)]
mod tests {
    use std::collections::BTreeSet;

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

    #[test]
    fn only_a_goal_wakes_a_sleeper() {
        let picked = |has_goal| {
            let (world, mut choice, mut dice) = (world(has_goal), Choice::default(), Dice::new(&[1]));
            (0..99).map(|_| choice.pick(&world, &mut dice)).map(|(id, aim)| (id.0, aim.is_some())).collect::<BTreeSet<_>>()
        };
        assert_eq!(picked(false), BTreeSet::from([(1, false)]));
        assert_eq!(picked(true), BTreeSet::from([(1, false), (1, true), (2, true)]));
    }

    #[test]
    fn who_goes_toward_a_goal_knows_its_end_and_the_price() {
        let (world, mut choice, mut dice) = (world(true), Choice::default(), Dice::new(&[1]));
        let aims: Vec<Aim> = (0..99).filter_map(|_| choice.pick(&world, &mut dice).1).collect();
        assert!(aims.iter().all(|aim| *aim == Aim { end: [2, 0], lacks: Vec::new(), fetches: false, price: 2, beyond: 0, equal: aim.equal }), "one try to come through, one to win");
        assert!(Equal::ALL.iter().all(|equal| aims.iter().any(|aim| aim.equal == *equal)));
    }

    /// A dream took the item from next door, where a save stands that hasn't got it; those who have it are a room further back.
    #[test]
    fn who_stands_next_door_goes_as_often_as_who_holds_all_it_took() {
        let (mut world, mut choice, mut dice) = (world(true), Choice::default(), Dice::new(&[1]));
        let weak = Save { place: Place::Scroll { room: [1, 0], cell: [0, 0], health: None }, visit: Visit { held: vec![0, 0, 0], length: 1 }, ..world.archive.get(Id(1)).unwrap().clone() };
        world.archive.offer(Id(3), weak);
        let aims: Vec<(Id, Aim)> = (0..4000).map(|_| choice.pick(&world, &mut dice)).filter_map(|(id, aim)| Some((id, aim?))).collect();
        let (weak, strong): (Vec<_>, Vec<_>) = aims.into_iter().partition(|(id, _)| *id == Id(3));
        assert!((0.9..1.1).contains(&(weak.len() as f64 / strong.len() as f64)), "{} and {}", weak.len(), strong.len());
        let item = Thing { byte: 0, bits: 1, least: 1 };
        assert!(weak.iter().all(|(_, aim)| *aim == Aim { end: [2, 0], lacks: vec![item], fetches: false, price: 1, beyond: 0, equal: aim.equal }));
        assert!(strong.iter().all(|(_, aim)| aim.lacks.is_empty()));
    }

    #[test]
    fn who_was_tried_since_goes_less_often_at_once() {
        let (mut world, mut choice, mut dice) = (world(true), Choice::default(), Dice::new(&[1]));
        let mut turns = |world: &World| (0..4000).map(|_| choice.pick(world, &mut dice)).filter(|(id, aim)| aim.is_some() && *id == Id(2)).count() as f64;
        let before = turns(&world);
        (0..99).for_each(|_| world.archive.tried(Id(2), None, 1));
        assert!((0.05..0.2).contains(&(turns(&world) / before)), "a tenth as often, by the root of a hundred");
    }

    #[test]
    fn who_goes_is_found_anew_once_a_hundredth_more_was_tried() {
        let (mut world, mut choice, mut dice) = (world(true), Choice::default(), Dice::new(&[1]));
        let mut goers = |world: &World| {
            choice.left = 0;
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
        let (mut world, mut choice, mut dice) = (world(true), Choice::default(), Dice::new(&[1]));
        let mut round = |world: &World| {
            choice.new_round();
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
    fn who_fell_asleep_since_the_last_look_is_no_more_for_the_crowd() {
        let (mut world, mut choice, mut dice) = (world(false), Choice::default(), Dice::new(&[1]));
        choice.pick(&world, &mut dice);
        let better = Save { visit: Visit { held: vec![1, 3, 0], length: 1 }, ..world.archive.get(Id(1)).unwrap().clone() };
        world.archive.offer(Id(3), better);
        assert!(world.archive.get(Id(1)).is_none() && world.archive.find(Id(1)).is_some());
        assert_eq!(choice.pick(&world, &mut dice), (Id(3), None));
    }
}
