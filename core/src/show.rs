//! `explorer show`: how far a run got, in the words of its game's file. For people only: nothing here steers play.
#![forbid(unsafe_code)]
use std::collections::BTreeSet;
use std::io::Write;

use anyhow::Result;

use crate::console::Console;
use crate::game::Game;
use crate::log::{Id, Packer, Reader};
use crate::run::Told;

/// The highest value of something that any save has, how many have it, and the shortest way to one.
#[derive(Clone, Default)]
struct Most {
    value: u8,
    with: usize,
    shortest: Option<(u64, Id)>,
}

impl Most {
    fn see(&mut self, value: u8, save: (u64, Id)) {
        if value > self.value {
            *self = Most { value, ..Most::default() };
        }
        if value > 0 && value == self.value {
            self.with += 1;
            self.shortest = Some(self.shortest.map_or(save, |shortest| shortest.min(save)));
        }
    }

    fn save(&self) -> String {
        self.shortest.map_or(String::new(), |(_, id)| format!("  (save {})", id.0))
    }
}

/// Lines of "what: number", which race reads too, some with a save's number behind it for clip.
pub fn write(out: &mut impl Write, log: &Reader, console: &Console, game: &Game) -> Result<()> {
    let Told { world, first, .. } = Told::by(log, console)?;
    let mut packer = Packer::new(&first)?;
    let (mut has, mut most) = (vec![Most::default(); game.has.len()], vec![Most::default(); game.most.len()]);
    // One memory at a time: a million live saves' would be 10 GB.
    for (id, save) in world.archive.saves() {
        let memory = console.whole_memory(&packer.unpack(log, &log.save(id)?.state)?);
        let save = (save.visit.length, id);
        has.iter_mut().zip(game.has.values()).for_each(|(has, sign)| has.see(sign.holds(&memory).into(), save));
        most.iter_mut().zip(game.most.values()).for_each(|(most, &byte)| most.see(memory[byte], save));
    }
    let rooms: BTreeSet<_> = world.archive.saves().filter_map(|(_, save)| save.place.room()).collect();
    writeln!(out, "frames: {}", world.frames)?;
    writeln!(out, "tries: {}", world.tries)?;
    writeln!(out, "live saves: {}", world.archive.len())?;
    writeln!(out, "places: {}", world.archive.places())?;
    writeln!(out, "rooms: {}", rooms.len())?;
    writeln!(out, "dreams: {}", world.dreams.len())?;
    writeln!(out, "beaten: {}{}", u8::from(world.beaten.is_some()), world.beaten.map_or(String::new(), |id| format!("  (save {})", id.0)))?;
    for (name, frames) in &world.reached {
        writeln!(out, "{name} at frame: {frames}")?;
    }
    for (name, has) in game.has.keys().zip(&has) {
        writeln!(out, "saves with {name}: {}{}", has.with, has.save())?;
    }
    for (name, most) in game.most.keys().zip(&most) {
        writeln!(out, "most {name}: {}{}", most.value, most.save())?;
    }
    Ok(())
}
