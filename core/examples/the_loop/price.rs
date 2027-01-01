//! What a goal still costs her: the program's own price, in tries, for who stands there with that.
use std::{collections::{BTreeMap, BTreeSet}, sync::{Arc, Mutex}};

use explorer_core::{archive::Save, counts::{least, level}, dreams::{Level, Move}, goals::{self, Goal, Search}, keep::Visit, place::{Place, Point}, roads::{Far, Holding, To}, turns::Means, world::World};
use rustc_hash::FxHashMap;

pub struct Price {
    pub goal: Goal,
    pub search: Arc<Search>,
    need: Need,
    ways: Mutex<FxHashMap<(Holding, BTreeSet<Goal>), Arc<Vec<Far>>>>,
}

/// What dreams that were lent less came to the goal with
#[derive(Default)]
struct Need {
    /// By the supply's byte
    amounts: BTreeMap<usize, u8>,
    /// Where they began
    from: Option<Point>,
    /// How far the numbers of that room are from their end for who comes in
    whole: BTreeMap<Move, u8>,
}

impl Price {
    pub fn new(goal: Goal, search: Search, world: &World) -> Self {
        let need = Need::of(goal, world);
        Price { goal, search: search.which_takes(&need.amounts).into(), need, ways: Mutex::default() }
    }

    pub fn is_reached(&self, world: &World, save: &Save) -> bool {
        match self.goal {
            Goal::Stand(room) => save.place.room() == Some(room),
            _ => self.goal.lacks(&world.archive.hoard, save) == 0,
        }
    }

    fn ways(&self, world: &World, save: &Save) -> Arc<Vec<Far>> {
        let Means { holding, lacks, .. } = Means::of(&self.search.asks, &world.archive.hoard, &self.need.counts(world, save));
        let mut ways = self.ways.lock().expect("a thread died");
        ways.entry((holding, lacks)).or_insert_with_key(|(holding, lacks)| Arc::new(self.search.ways(holding, lacks))).clone()
    }

    /// In tries; None: no way is known from there.
    pub fn of(&self, world: &World, save: &Save) -> Option<u64> {
        if self.is_reached(world, save) { return Some(0) }
        self.ways(world, save).iter().filter_map(|far| self.search.price(far, world, save)).min()
    }

    /// What she does next, by the cheapest way.
    pub fn next(&self, world: &World, save: &Save) -> Option<To> {
        let ways = self.ways(world, save);
        let far = ways.iter().filter_map(|far| Some((self.search.price(far, world, save)?, far))).min_by_key(|(price, _)| *price)?.1;
        self.search.asks.begins(far, world.room_of(&save.place)?, &world.archive.hoard, save)?.0.to
    }

    /// Every supply that the goal or a fight before it asks for
    pub fn supplies(&self) -> BTreeSet<usize> {
        self.search.asks.amounts.iter().copied().chain(self.search.asks.use_up()).collect()
    }
}

impl Need {
    fn of(goal: Goal, world: &World) -> Self {
        let Some((from, coming)) = goals::come_to(world, &goals::to_lend(world)).into_iter().find(|(_, coming)| goal == Goal::Stand(coming.end)) else { return Need::default() };
        let mut times: BTreeMap<Move, BTreeMap<u8, usize>> = BTreeMap::new();
        let came_in = world.archive.saves().filter(|(id, save)| save.place.room() == Some(from) && save.came_in.as_ref().is_some_and(|entrance| entrance.by == *id));
        came_in.filter_map(|(_, save)| level_of(save)).for_each(|(number, left)| *times.entry(number).or_default().entry(left).or_default() += 1);
        let whole = times.into_iter().filter_map(|(number, times)| Some((number, times.into_iter().max_by_key(|(_, times)| *times)?.0))).collect();
        Need { amounts: coming.took.iter().filter(|thing| thing.is_amount()).map(|thing| (thing.byte, thing.least)).collect(), from: Some(from), whole }
    }

    /// How much of it is left: whoever brought a number there half the way needs half.
    fn left(&self, need: u8, save: &Save) -> u8 {
        let begun = level_of(save).filter(|_| save.place.room() == self.from).and_then(|(number, left)| Some((left, *self.whole.get(&number)?)));
        begun.filter(|(left, whole)| left < whole).map_or(need, |(left, whole)| (u16::from(need) * u16::from(left)).div_ceil(whole.into()) as u8)
    }

    /// The program reckons amounts by doublings, where 4 is as good as 5. Here who has enough counts as holding what is needed, and who hasn't as of the doubling below.
    fn counts(&self, world: &World, save: &Save) -> Save {
        let held = world.archive.hoard.0.iter().zip(&*save.visit.held).map(|(entry, &held)| match self.amounts.get(&entry.byte).filter(|_| entry.is_amount()) {
            Some(&need) if held >= self.left(need, save) => held.max(need),
            Some(&need) => held.min(least(level(need)).saturating_sub(1)),
            None => held,
        }).collect();
        Save { visit: Visit { held, ..save.visit.clone() }, ..save.clone() }
    }
}

fn level_of(save: &Save) -> Option<Level> {
    if let Place::Scroll { pushed, .. } = save.place { pushed } else { None }
}

pub fn told(world: &World, to: Option<To>) -> String {
    let room = |number: u32| world.rooms.iter().find(|(_, its)| **its == number).map_or([99, 99], |(at, _)| *at as Point);
    match to {
        Some(To::Room(number)) => format!("on to {:?}", room(number)),
        Some(To::Won(byte, 255)) => format!("fetch more of {byte}"),
        Some(To::Won(byte, bits)) => format!("win {byte}&{bits}"),
        Some(To::Step(entry) | To::Watched(entry)) => format!("move the number {} on", entry.byte),
        None => "into the new room".into(),
    }
}
