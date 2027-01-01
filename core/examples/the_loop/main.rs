//! the_loop RUN OUT M_FRAMES SEED [X,Y: until somebody stands there | price ROOM_X,ROOM_Y BYTE=AMOUNT,BYTE=AMOUNT ..]: plays on from a run's file toward its goals with a few at a time (see play_on), and tells its way as a story.
//! With price: what the goals cost who holds so much there, before and after dreams of M_FRAMES at most.
mod can;
mod dream;
mod few;
mod price;
mod tree;
mod way;

use std::{collections::BTreeMap, path::{Path, PathBuf}};

use anyhow::{Context, Result};
use explorer_core::{console::Console, dreams, game, place::Point, pool::Game, run, translate};

use way::Way;

/// The whole of it.
fn play_on(way: &mut Way, budget: u64, until: Option<Point>) -> Result<()> {
    let mut rounds = BTreeMap::new(); // that each goal had
    while way.frames < budget && until.is_none_or(|room| !way.was_in(room)) {
        let Some(goal) = way.goal_with_fewest(&rounds) else {
            way.dream(None, dreams::SHORTEST << rounds.len())?; // of a way on from the front
            continue;
        };
        let round = rounds.entry(goal).or_insert(0u32);
        let patience = dreams::SHORTEST << *round;
        *round += 1;
        way.dream(Some(goal), patience)?;
        let Some(price) = way.price_of(goal) else { continue };
        let mut few = way.who_begins(&price, *round);
        let until = way.frames + patience * few.len() as u64;
        while !few.is_empty() && !way.has_reached(&price, &few) {
            let arrived = way.grow(&price, &few, until)?;
            if arrived.is_empty() { break } // she turns back
            few = way.go_on(&price, &few, arrived);
        }
        way.tell_the_end(&price, &few);
    }
    Ok(())
}

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let env = |name: &str| std::env::var_os(name).map(PathBuf::from).context(name.to_owned());
    let game = Game { core: env("QUICKNES_CORE")?, rom: env("ROM")?, pieces: None };
    let pieces = translate::made(&game.core, &game.rom, &game::enter(&mut Console::open(&game.core, &game.rom, None)?)?)?;
    let game = Game { pieces: Some(pieces), ..game };
    let (began, world) = run::read(Path::new(&args[1]), &game)?;
    let mut way = Way::new(&game, std::env::var("THREADS")?.parse()?, &began, world, args[4].parse()?, PathBuf::from(&args[2]))?;
    if let Some("price") = args.get(5).map(String::as_str) {
        way.tell_prices(&args[6..])?;
        let goal = way.goal_with_fewest(&BTreeMap::new()).context("no goal")?;
        way.dream(Some(goal), args[3].parse::<u64>()? * 1_000_000)?;
        return way.tell_prices(&args[6..]);
    }
    let until = args.get(5).map(|room| way::point(room)).transpose()?;
    play_on(&mut way, args[3].parse::<u64>()? * 1_000_000, until)
}
