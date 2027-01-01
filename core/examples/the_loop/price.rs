//! What a goal still costs her: the program's own price, in tries, for who stands there with that.
use std::{collections::BTreeSet, sync::{Arc, Mutex}};

use explorer_core::{archive::Save, goals::{Goal, Search}, place::Point, roads::{Far, Holding, To}, turns::Means, world::World};
use rustc_hash::FxHashMap;

pub struct Price {
    pub goal: Goal,
    pub search: Arc<Search>,
    ways: Mutex<FxHashMap<(Holding, BTreeSet<Goal>), Arc<Vec<Far>>>>,
}

impl Price {
    pub fn new(goal: Goal, search: Arc<Search>) -> Self {
        Price { goal, search, ways: Mutex::default() }
    }

    pub fn is_reached(&self, world: &World, save: &Save) -> bool {
        match self.goal {
            Goal::Stand(room) => save.place.room() == Some(room),
            _ => self.goal.lacks(&world.archive.hoard, save) == 0,
        }
    }

    fn ways(&self, world: &World, save: &Save) -> Arc<Vec<Far>> {
        let Means { holding, lacks, .. } = Means::of(&self.search.asks, &world.archive.hoard, save);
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
