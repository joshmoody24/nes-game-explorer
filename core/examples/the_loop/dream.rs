//! What does the goal take? The program's own dreams (dreams.rs), a round of them; the world keeps what they tell.
use std::{collections::{BTreeMap, BTreeSet}, sync::Arc};

use anyhow::Result;
use explorer_core::{dice::Dice, dreams::{self, Asked, Dream, Learned, Origin}, goals, lines::Id, packed::Packed, place::Point, play, player::Whereabouts, pool::Pool, world::World};
use rustc_hash::FxHashSet;

/// A dream for each thread, each so long. Is a goal known, whether less will do there; else whether there is a way out of the rooms at the front, with everything lent.
pub fn dream(pool: &Pool, threads: usize, whereabouts: Whereabouts, world: &World, goal: Option<Point>, frames: u64, dice: &mut Dice) -> Result<Vec<Dream>> {
    let things = goals::to_lend(world);
    let mut by_room: BTreeMap<Point, Vec<Id>> = BTreeMap::new();
    world.archive.saves().for_each(|(id, save)| if let Some(room) = save.place.room() { by_room.entry(room).or_default().push(id) });
    let rooms: Vec<Point> = by_room.keys().copied().collect();
    let ask: Vec<(Point, Option<dreams::Coming>)> = match goal {
        Some(end) => goals::come_to(world, &things).into_iter().filter(|(room, coming)| coming.end == end && by_room.contains_key(room)).map(|(room, coming)| (room, Some(coming))).collect(),
        None => goals::fronts(world, &rooms).into_iter().map(|room| (room, None)).collect(),
    };
    let tasks: Vec<Asked<Packed>> = ask.iter().cycle().take(if ask.is_empty() { 0 } else { threads }).map(|(room, with_less)| {
        let saves = by_room.get_mut(room).expect("a room with saves");
        dice.shuffle(saves);
        Ok(Asked { room: *room, origins: origins(world, saves)?, names: BTreeMap::new(), at: world.played(), frames, with_less: with_less.clone(), seed: dice.throw() as i64 })
    }).collect::<Result<_>>()?;
    let rooms: FxHashSet<Point> = rooms.into_iter().chain(world.rooms.keys().copied()).collect();
    let play = play::Learned { hoard: world.archive.hoard.clone(), pushed: world.pushed.clone() };
    let known = Arc::new((world.tally.never_changed(), world.tally.lasting(), things, rooms, play));
    pool.map(tasks, move |player, asked| {
        let asked = asked.with_states(|state| player.packer.unpack(state))?;
        let (never_changed, lasting, things, rooms, play) = &*known;
        dreams::ask(&mut player.console, &mut player.packer, &whereabouts, Learned { never_changed, lasting, things, rooms, play }, &asked)
    })
}

/// As run.rs has it: every other one by the door.
fn origins(world: &World, saves: &[Id]) -> Result<Vec<Origin<Packed>>> {
    (0..dreams::ORIGINS).map(|k| if k % 2 == 1 { world.comes_in(saves[k % saves.len()]) } else { world.stands(saves[k / 2 % saves.len()]) }).collect()
}

/// What such dreams told, for people
pub fn told(dreams: &[Dream]) -> String {
    let came: Vec<&Dream> = dreams.iter().filter(|dream| !dream.ends.is_empty()).collect();
    let takes: BTreeSet<String> = came.iter().flat_map(|dream| &dream.ends).map(|end| {
        let things: Vec<String> = end.took.iter().map(|thing| if thing.is_amount() { format!("{} of {}", thing.least, thing.byte) } else { format!("{}&{}", thing.byte, thing.bits) }).collect();
        format!("{:?} with {}", end.room, if things.is_empty() { "nothing".into() } else { things.join(" and ") })
    }).collect();
    format!("{} of {} dreams came through: {}", came.len(), dreams.len(), takes.into_iter().collect::<Vec<_>>().join("; "))
}
