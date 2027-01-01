//! plan <run> <goal x,y | all> <saver>..: what the way to a goal still takes, asked for a few savers. A saver: a number, <x,y>:<full | empty | dice>, *,<y>:full for a whole row, or near: five by dice within three rooms. Nothing is kept.
use std::{collections::BTreeMap, path::{Path, PathBuf}, time::Instant};

use anyhow::Context;
use explorer_core::{console::Console, dice::Dice, file::Stored, game::enter, goals::searches, lines::Id, packed::Packer, place::Point, plan::{from_room, lacks, made::Maker, Much}, pool::{Game, Pool}, translate};

fn room(told: &str) -> Option<Point> {
    let (x, y) = told.split_once(',')?;
    Some([x.parse().ok()?, y.parse().ok()?])
}

fn main() -> anyhow::Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let env = |name: &str| std::env::var_os(name).map(PathBuf::from).with_context(|| format!("{name} isn't set"));
    let (core, rom, threads) = (env("QUICKNES_CORE")?, env("ROM")?, std::env::var("THREADS")?.parse()?);
    let stored = Stored::read(Path::new(&args[0]))?;
    let world = &stored.world;
    let (hoard, first) = (&world.archive.hoard, stored.began.first.clone());
    let mut console = Console::open(&core, &rom, None)?;
    let pieces = translate::made(&core, &rom, &enter(&mut console)?)?;
    let pool = Pool::new(&Game { core, rom, pieces: Some(pieces) }, threads, &first)?;
    let began = Instant::now();
    let maker = Maker::new(world, &pool, stored.began.whereabouts, Packer::new(&first)?.pack(&first)?);
    let goals = searches(world);
    println!("{}M frames, {} savers, goals {:?}; ready in {:.1} s", world.frames / 1_000_000, world.archive.saves().count(), goals.iter().map(|(end, search)| (end, search.asks.last.iter().find_map(|way| way.moves))).collect::<Vec<_>>(), began.elapsed().as_secs_f64());
    let end = room(&args[1]).unwrap_or_default();
    for &(end, ref search) in goals.iter().filter(|one| args[1] == "all" || one.0 == end) {
        let asked = Instant::now();
        let made = match maker.made(end, search) { Ok(made) => made, Err(why) => { println!("NO PLAN: {why:#}"); continue } };
        made.told.iter().for_each(|line| println!("  {line}"));
        println!("GOAL {end:?}: the last step takes {:?}; {:.1} s", made.last, asked.elapsed().as_secs_f64());
        // From each room how much, of all rooms that three lines or more came through
        for told in &args[2..] {
            let near: Vec<Point> = made.lines.iter().flat_map(|line| line.iter().rev().take(3)).map(|one| one.room).collect();
            let ids: Vec<Id> = match told.split_once(':') {
                None if told == "near" => {
                    let mut all: Vec<Id> = world.archive.saves().filter(|(_, save)| save.place.room().is_some_and(|at| near.contains(&at))).map(|(id, _)| id).collect();
                    all.sort();
                    Dice::new(&[1]).shuffle(&mut all);
                    all.into_iter().take(5).collect()
                }
                None => vec![Id(told.parse()?)],
                Some((at, which)) => {
                    let mut all: Vec<(u32, Id)> = world.archive.saves().filter(|(_, save)| save.place.room().is_some_and(|there| room(at) == Some(there) || at.strip_prefix("*,").is_some_and(|row| row.parse() == Ok(there[1])))).map(|(id, save)| (maker.ranks.held(hoard, &save.visit.held).values().sum(), id)).collect();
                    all.sort();
                    if which == "dice" { Dice::new(&[1]).shuffle(&mut all) }
                    if which == "full" { all.reverse() }
                    all.first().map(|one| one.1).into_iter().collect()
                }
            };
            for id in ids {
                let asked = Instant::now();
                let save = world.archive.find(id).context("no such saver")?;
                let at = save.place.room().context("nowhere")?;
                let mut held: Much = maker.ranks.held(hoard, &save.visit.held);
                held.extend(made.last.keys().filter(|thing| thing.1 != 255).map(|thing| (*thing, u32::from(hoard.of_byte(&save.visit.held, thing.0) & thing.1 != 0))));
                println!("SAVER {} in {at:?} ({told}) holds {held:?}", id.0);
                let Some(plan) = from_room(&made.lines, at) else { println!("  no line came through here"); continue };
                let ways = plan.iter().map(|one| format!("{:?} {:?}", one.room, one.need.values().collect::<Vec<_>>())).collect::<Vec<_>>();
                println!("  {} checkpoints, in the order {:?}: {}", plan.len(), plan[0].need.keys().collect::<Vec<_>>(), ways.join(" > "));
                let short: BTreeMap<_, _> = lacks(&plan[0].need, &held).into_iter().map(|(thing, much)| (thing, (much, maker.cheapest(at, thing, much)))).collect();
                println!("  {} (room, tries there and back, tries for each); {:.2} s", if short.is_empty() { "full enough".to_string() } else { format!("short of {short:?}") }, asked.elapsed().as_secs_f64());
            }
        }
    }
    Ok(())
}
