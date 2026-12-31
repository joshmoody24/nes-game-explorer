//! wishers <run> <x,y> <out> [cut=<M frames>:<rooms first seen later, x,y;x,y>]: whom the wishes send toward a goal of a stored run, a line "save part" each. Nothing is played.
//! The nearest first, at each stop with 1/2; equal price = one stop; there any spot, and on it more often who was rarely tried.
use std::{collections::BTreeMap, fmt::Write, path::Path, time::Instant};

use explorer_core::{choice::rarely_tried, file::Stored, goals::feed::fed, goals::Goal, lines::Id, place::Place, wishes::{is_enough, rounded, Much, Wish, Wishes}, world::World};
use rustc_hash::FxHashMap;

const DIGITS: u32 = 3;
const UNTIL_NEXT: u64 = 9_000;

type Room = [i64; 2];

fn room(told: &str) -> Room {
    let (x, y) = told.split_once(',').unwrap();
    [x.parse().unwrap(), y.parse().unwrap()]
}

/// As who-gets-through/s/facts.rs does it
fn cut(world: &mut World, told: &str) {
    let (at, later) = told.split_once(':').unwrap();
    let at = at.parse::<u64>().unwrap() * 1_000_000;
    let gone: Vec<_> = world.archive.saves().filter(|(_, save)| save.at > at).map(|(id, _)| id).collect();
    world.archive.lose(&gone);
    let rooms: Vec<u32> = later.split(';').filter(|one| !one.is_empty()).filter_map(|one| world.rooms.remove(&room(one))).collect();
    world.roads.unsee(&rooms);
    world.dreams.retain(|dream| dream.asked_at <= at);
    world.frames = at;
    world.learn_pushed();
}

fn main() -> anyhow::Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let goal = room(&args[1]);
    let mut world = Stored::read(Path::new(&args[0]))?.world;
    if let Some(told) = args.get(3).and_then(|told| told.strip_prefix("cut=")) { cut(&mut world, told) }
    let world = world;
    let goals = fed(&world);
    let Some(one) = goals.iter().find(|one| one.goal == Goal::Stand(goal)) else { anyhow::bail!("goals here: {:?}", goals.iter().map(|one| one.goal).collect::<Vec<_>>()) };

    let began = Instant::now();
    let mut waiting: FxHashMap<u32, FxHashMap<Much, Vec<(Id, Place)>>> = FxHashMap::default();
    for (id, save) in world.archive.saves() {
        let Some(room) = world.room_of(&save.place) else { continue };
        waiting.entry(room).or_default().entry(one.much(&world, room, &save.visit.held)).or_default().push((id, save.place.plain()));
    }
    let grouped = began.elapsed().as_secs_f64();
    let mut first_met = None;
    let mut wishes: FxHashMap<u32, Vec<Wish>> = FxHashMap::default();
    for wish in Wishes::about(DIGITS, one.first.iter().cloned(), &one.into, &one.most) {
        let tries = rounded(wish.0, DIGITS);
        if first_met.is_some_and(|first| tries > first + UNTIL_NEXT) { break }
        if first_met.is_none() && waiting.get(&wish.1).is_some_and(|there| there.keys().any(|held| is_enough(held, &wish.2))) { first_met = Some(tries) }
        wishes.entry(wish.1).or_default().push(wish);
    }
    let mut stops: BTreeMap<u64, Vec<(Id, Place)>> = BTreeMap::new();
    for (room, there) in &waiting {
        for (held, those) in there {
            let price = wishes.get(room).into_iter().flatten().filter(|wish| is_enough(held, &wish.2)).map(|wish| wish.0).min();
            if let Some(price) = price { stops.entry(price).or_default().extend(those) }
        }
    }
    let wishes: usize = wishes.values().map(Vec::len).sum();
    println!("goal {goal:?}: {wishes} wishes, {} stops, savers grouped in {grouped:.2} s, then {:.2} s", stops.len(), began.elapsed().as_secs_f64() - grouped);
    anyhow::ensure!(!stops.is_empty(), "nobody meets a wish");

    let mut told = String::new();
    let mut left = 1.0;
    for (k, (tries, those)) in stops.iter().enumerate() {
        let part = if k + 1 == stops.len() { left } else { left / 2.0 };
        left -= part;
        let mut spots: BTreeMap<Place, Vec<Id>> = BTreeMap::new();
        those.iter().for_each(|&(id, spot)| spots.entry(spot).or_default().push(id));
        if k < 6 {
            let mut rooms: BTreeMap<Option<Room>, usize> = BTreeMap::new();
            spots.keys().for_each(|spot| *rooms.entry(spot.room()).or_default() += 1);
            println!("  {part:.3} at {tries} tries: {} savers on {} spots, rooms {:?}", those.len(), spots.len(), rooms.iter().take(6).collect::<Vec<_>>());
        }
        for ids in spots.values() {
            let turns: Vec<f64> = ids.iter().map(|id| rarely_tried(world.archive.find(*id).unwrap().tries) as f64).collect();
            let all: f64 = turns.iter().sum();
            ids.iter().zip(&turns).for_each(|(id, turns)| writeln!(told, "{} {:e}", id.0, part / spots.len() as f64 * turns / all).unwrap());
        }
    }
    std::fs::write(&args[2], told)?;
    Ok(())
}
