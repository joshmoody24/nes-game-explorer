//! `explorer show`: how far a run got, in people's words if a file of names/ tells them. Nothing here steers play, and nothing outside can read such a file.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::io::Write;
use std::path::Path;

use anyhow::{Context, Result};
use serde::Deserialize;

use crate::console::Console;
use crate::lines::Id;
use crate::packed::Packer;
use crate::world::World;

#[derive(Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Names {
    /// What a save may have: (byte, mask), and it has it while any of those bits is set
    #[serde(default)]
    has: BTreeMap<String, (usize, u8)>,
    /// Bytes of which more is further
    #[serde(default)]
    most: BTreeMap<String, usize>,
}

impl Names {
    pub fn read(path: &Path) -> Result<Self> {
        let file = || format!("{}", path.display());
        toml::from_str(&std::fs::read_to_string(path).with_context(file)?).with_context(file)
    }
}

/// The highest value of something that any of some saves has, how many have it, and the shortest way to one.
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

pub fn programs(world: &World) -> String {
    let who_began = if world.programs.first().is_some_and(|(since, _)| *since == 0) { "" } else { ", after whoever began it" };
    let played: BTreeSet<&String> = world.programs.iter().filter(|(since, _)| *since < world.frames).map(|(_, program)| program).collect();
    format!("programs that played it: {}{who_began}", played.len())
}

/// Lines of "what: number", some with a save's number behind it for clip.
/// first: the run's first state (Packer).
pub fn write(out: &mut impl Write, first: &[u8], world: &World, console: &Console, names: &Names) -> Result<()> {
    let mut packer = Packer::new(first)?;
    let (mut has, mut most) = (vec![Most::default(); names.has.len()], vec![Most::default(); names.most.len()]);
    let mut rooms = BTreeSet::new();
    // One memory at a time: a million live saves' would be 10 GB.
    for (id, save) in world.archive.saves() {
        rooms.extend(save.place.room());
        let memory = console.whole_memory(&packer.unpack(&save.state)?);
        let save = (save.visit.length, id);
        has.iter_mut().zip(names.has.values()).for_each(|(has, (byte, mask))| has.see((memory[*byte] & mask != 0).into(), save));
        most.iter_mut().zip(names.most.values()).for_each(|(most, &byte)| most.see(memory[byte], save));
    }
    writeln!(out, "frames: {}", world.frames)?;
    writeln!(out, "tries: {}", world.tries)?;
    writeln!(out, "live saves: {}", world.archive.len())?;
    writeln!(out, "rooms: {}", rooms.len())?;
    writeln!(out, "places: {}", world.archive.places())?;
    writeln!(out, "dreams: {}", world.dreams.len())?;
    writeln!(out, "beaten: {}{}", u8::from(world.beaten.is_some()), world.beaten.map_or(String::new(), |id| format!("  (save {})", id.0)))?;
    writeln!(out, "{}", programs(world))?;
    for (name, has) in names.has.keys().zip(&has) {
        writeln!(out, "saves with {name}: {}{}", has.with, has.save())?;
    }
    for (name, most) in names.most.keys().zip(&most) {
        writeln!(out, "most {name}: {}{}", most.value, most.save())?;
    }
    Ok(())
}
