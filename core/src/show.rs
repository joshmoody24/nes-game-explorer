//! `explorer show`: how far a run got, in the words of its game's file. For people only: nothing here steers play.
#![forbid(unsafe_code)]
use std::collections::BTreeSet;
use std::io::Write;

use anyhow::Result;

use crate::console::Console;
use crate::game::Game;
use crate::log::{Id, Packer, Reader};
use crate::run::Told;

/// Lines of "what: number", which race reads too, some with a save's number behind it for clip.
pub fn write(out: &mut impl Write, log: &Reader, console: &Console, game: &Game) -> Result<()> {
    let Told { world, first, .. } = Told::by(log, console)?;
    let mut packer = Packer::new(&first)?;
    let live = world.archive.saves().map(|(id, save)| {
        Ok((id, save.visit.length, console.whole_memory(&packer.unpack(log, &log.save(id)?.state)?)))
    }).collect::<Result<Vec<_>>>()?;
    let rooms: BTreeSet<_> = world.archive.saves().filter_map(|(_, save)| save.place.room()).collect();
    writeln!(out, "frames: {}", world.frames)?;
    writeln!(out, "tries: {}", world.tries)?;
    writeln!(out, "live saves: {}", live.len())?;
    writeln!(out, "places: {}", world.archive.places())?;
    writeln!(out, "rooms: {}", rooms.len())?;
    writeln!(out, "dreams: {}", world.dreams.len())?;
    writeln!(out, "beaten: {}{}", u8::from(world.beaten.is_some()), world.beaten.map_or(String::new(), |id| format!("  (save {})", id.0)))?;
    for (name, frames) in &world.reached {
        writeln!(out, "{name} at frame: {frames}")?;
    }
    for (name, sign) in &game.has {
        let with: Vec<_> = live.iter().filter(|(_, _, memory)| sign.holds(memory)).collect();
        writeln!(out, "saves with {name}: {}{}", with.len(), shortest(with.iter().map(|(id, length, _)| (*length, *id))))?;
    }
    for (name, &byte) in &game.most {
        let most = live.iter().map(|(_, _, memory)| memory[byte]).max().unwrap_or(0);
        let with = live.iter().filter(|(_, _, memory)| most > 0 && memory[byte] == most);
        writeln!(out, "most {name}: {most}{}", shortest(with.map(|(id, length, _)| (*length, *id))))?;
    }
    Ok(())
}

fn shortest(saves: impl Iterator<Item = (u64, Id)>) -> String {
    saves.min().map_or(String::new(), |(_, id)| format!("  (save {})", id.0))
}
