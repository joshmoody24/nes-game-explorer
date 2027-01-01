//! What does the goal take? The program's own dreams (dreams.rs), one a thread; the world keeps what they tell.
use std::{collections::{BTreeMap, BTreeSet}, sync::{Arc, RwLock}};

use anyhow::Result;
use explorer_core::{dice::Dice, dreams::{self, Asked, Coming, Dream, Learned}, goals, lend::Thing, lines::Id, packed::Packed, place::Point, play, player::Whereabouts, pool::Pool, world::World};
use rustc_hash::FxHashSet;

pub struct Dreamers<'a> {
    pub pool: &'a Pool,
    pub threads: usize,
    pub whereabouts: Whereabouts,
    pub world: Arc<RwLock<World>>,
    pub dice: &'a mut Dice,
}

type Saves = BTreeMap<Point, Vec<Id>>;

impl Dreamers<'_> {
    /// Is there a way out of these rooms for who holds everything? Of none of them but the newest, where nobody stands in them.
    pub fn with_all(&mut self, rooms: &[Point], frames: u64) -> Result<Vec<Dream>> {
        let world = self.world.clone();
        let world = world.read().expect("a thread died");
        let saves = by_room(&world);
        let newest = saves.keys().copied().max_by_key(|room| world.rooms.get(room));
        let stood_in: Vec<Point> = rooms.iter().copied().filter(|room| saves.contains_key(room)).collect();
        let rooms = if stood_in.is_empty() { newest.into_iter().collect() } else { stood_in };
        self.ask(&world, saves, &rooms.into_iter().map(|room| (room, frames, None)).collect::<Vec<_>>())
    }

    /// Does she come there with half of it, too? None are dreamt if that takes longer than this.
    pub fn with_less(&mut self, end: Point, frames: u64) -> Result<Vec<Dream>> {
        let world = self.world.clone();
        let world = world.read().expect("a thread died");
        let saves = by_room(&world);
        let asked = goals::come_to(&world, &goals::to_lend(&world)).into_iter().filter(|(room, coming)| coming.end == end && coming.askings > 0 && saves.contains_key(room));
        let asked: Vec<_> = asked.map(|(room, coming)| (room, dreams::more_with_less(room, &coming, &world.dreams, u64::MAX).1, Some(coming))).filter(|(_, each, _)| *each <= frames).collect();
        self.ask(&world, saves, &asked)
    }

    fn ask(&mut self, world: &World, mut saves: Saves, asked: &[(Point, u64, Option<Coming>)]) -> Result<Vec<Dream>> {
        let tasks: Vec<Asked<Packed>> = asked.iter().cycle().take(if asked.is_empty() { 0 } else { self.threads }).map(|(room, frames, with_less)| {
            let there = saves.get_mut(room).expect("a room with saves");
            self.dice.shuffle(there);
            // By the door: for who stands there some of it may be done already, and then less is enough.
            let origins = there.iter().cycle().take(dreams::ORIGINS).map(|id| world.comes_in(*id)).collect::<Result<_>>()?;
            Ok(Asked { room: *room, origins, names: BTreeMap::new(), at: world.played(), frames: *frames, with_less: with_less.clone(), seed: self.dice.throw() as i64 })
        }).collect::<Result<_>>()?;
        let rooms: FxHashSet<Point> = saves.keys().chain(world.rooms.keys()).copied().collect();
        let play = play::Learned { hoard: world.archive.hoard.clone(), pushed: world.pushed.clone() };
        let known = Arc::new((world.tally.never_changed(), world.tally.lasting(), goals::to_lend(world), rooms, play));
        let whereabouts = self.whereabouts;
        self.pool.map(tasks, move |player, asked| {
            let asked = asked.with_states(|state| player.packer.unpack(state))?;
            let (never_changed, lasting, things, rooms, play) = &*known;
            dreams::ask(&mut player.console, &mut player.packer, &whereabouts, Learned { never_changed, lasting, things, rooms, play }, &asked)
        })
    }
}

fn by_room(world: &World) -> Saves {
    let mut saves = Saves::new();
    world.archive.saves().for_each(|(id, save)| if let Some(room) = save.place.room() { saves.entry(room).or_default().push(id) });
    saves
}

/// What such dreams told, for people
pub fn told(dreams: &[Dream]) -> String {
    let came: Vec<&Dream> = dreams.iter().filter(|dream| !dream.ends.is_empty()).collect();
    let takes: BTreeSet<String> = came.iter().flat_map(|dream| &dream.ends).map(|end| {
        format!("{:?} with {} after {}", end.room, told_things(&end.took), end.at)
    }).collect();
    format!("{} of {} dreams came through: {}", came.len(), dreams.len(), takes.into_iter().collect::<Vec<_>>().join("; "))
}

pub fn told_things(things: &[Thing]) -> String {
    let each: Vec<String> = things.iter().map(|thing| if thing.is_amount() { format!("{} of {}", thing.least, thing.byte) } else { format!("{}&{}", thing.byte, thing.bits) }).collect();
    if each.is_empty() { "nothing".into() } else { each.join(" and ") }
}
