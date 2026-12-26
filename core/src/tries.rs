//! `explorer tries`: plays tries as a worker of today's Python explorer does (tries.py speaks to it). In: the settings, one line of JSON, then the
//! tasks, each a line of JSON and the start's saved state. Out: a segment for each, a line of JSON and then the bytes it names no other way.
#![forbid(unsafe_code)]
use std::io::{BufRead, Write};
use std::path::PathBuf;
use std::time::Instant;

use anyhow::{Context, Result};
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::dice::{Dice, Draws};
use crate::keep::{Known, Visit};
use crate::place::{Place, Point};
use crate::play::{explore, Experience, Hoard, Rules, Segment, Skill, Start};

#[derive(Deserialize)]
struct Settings {
    core: PathBuf,
    rom: PathBuf,
    /// The ROM's translated code for this core
    pieces: Option<PathBuf>,
    seeds: Vec<i64>,
    rules: Rules,
}

#[derive(Deserialize)]
struct Task {
    start: Start,
    state_size: usize,
    /// The archive's log so far (shared_places.write): in place of all this worker knew
    snapshot: Option<PathBuf>,
    /// (place, what a save kept there holds, its path's length)
    updates: Vec<(Place, Vec<f64>, u64)>,
    anchors: Vec<(u32, Option<Point>)>,
    hoard: Hoard,
    skills: Vec<Skill>,
    /// A recorded try's own draws, in the order they are asked for, in place of the dice
    draws: Option<Vec<f64>>,
}

#[derive(Serialize)]
struct Reply<'a> {
    #[serde(flatten)]
    segment: &'a Segment,
    presses: usize,
    watched: usize,
    state_size: usize,
    /// What the try alone took, without the telling
    seconds: f64,
}

pub fn serve(mut tasks: impl BufRead, mut segments: impl Write) -> Result<()> {
    let mut line = String::new();
    tasks.read_line(&mut line)?;
    let settings: Settings = serde_json::from_str(&line).context("the settings")?;
    let mut console = Console::open(&settings.core, &settings.rom, settings.pieces.as_deref())?;
    let (mut known, mut experience, mut dice) = (Known::default(), Experience::new(&console), Draws::Dice(Dice::new(&settings.seeds)));
    loop {
        line.clear();
        if tasks.read_line(&mut line)? == 0 {
            return Ok(());
        }
        let task: Task = serde_json::from_str(&line).context("a task")?;
        let mut state = vec![0; task.state_size];
        tasks.read_exact(&mut state)?;
        if let Some(snapshot) = &task.snapshot {
            known = Known::of(snapshot)?;
        }
        for (place, held, length) in task.updates {
            known.add(place, Visit { held, length })?;
        }
        experience.anchors.extend(task.anchors);
        let mut recorded = task.draws.map(|draws| Draws::Recorded(draws.into()));
        let dice = recorded.as_mut().unwrap_or(&mut dice);
        let begun = Instant::now();
        let segment = explore(&mut console, &settings.rules, &known, &mut experience, &task.hoard, &task.skills, &task.start, &state, dice)?;
        let seconds = begun.elapsed().as_secs_f64();
        let reply = Reply { seconds, segment: &segment, presses: segment.presses.len(), watched: segment.watched.len(), state_size: state.len() };
        serde_json::to_writer(&mut segments, &reply)?;
        segments.write_all(b"\n")?;
        let states = segment.finds.iter().flat_map(|(_, finds)| finds).map(|find| &find.state).chain(segment.milestones.iter().map(|reached| &reached.state));
        for bytes in [&segment.presses, &segment.watched, &segment.last].into_iter().chain(states) {
            segments.write_all(bytes)?;
        }
        segments.flush()?;
    }
}
