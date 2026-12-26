//! Which bytes last, by several lists, at moments of a stored run; and which of its real finds end elsewhere once one lasting thing is taken away.
use std::collections::BTreeMap;
use std::fs::File;
use std::io::{BufWriter, Write};
use std::path::{Path, PathBuf};
use std::sync::Arc;

use anyhow::{Context, Result};
use clap::{Parser, Subcommand};
use explorer_core::console::Console;
use explorer_core::counts::Kind;
use explorer_core::game::Game;
use explorer_core::log::{Id, Reader, Record};
use explorer_core::place::{Anchors, Camera, Point};
use explorer_core::play::{Rules, FRAMES_PER_STEP};
use explorer_core::pool::{self, Player, Pool};
use explorer_core::run::{Settings, Told};
use explorer_core::translate;
use serde_json::{json, Value};

#[derive(Parser)]
struct Command {
    game: PathBuf,
    #[arg(long, env = "QUICKNES_CORE")]
    core: PathBuf,
    run: PathBuf,
    folder: PathBuf,
    #[command(subcommand)]
    does: Does,
}

#[derive(Subcommand)]
enum Does {
    /// Reads the run once: lists.jsonl (each new list), finds.jsonl (the finds to ask), and <moment>.held at each moment
    Read { #[arg(long, value_delimiter = ',')] moments: Vec<u64>, #[arg(long)] one_in: u64 },
    /// asked.jsonl: a line a find, with what ended elsewhere without each thing. things: byte&mask, masks of 255 whole.
    Ask { #[arg(long)] threads: usize, #[arg(long)] things: PathBuf },
}

fn main() -> Result<()> {
    let Command { game, core, run, folder, does } = Command::parse();
    std::fs::create_dir_all(&folder)?;
    let game = Game::read(&game)?;
    let log = Reader::open(&run)?;
    match does {
        Does::Read { moments, one_in } => read(&Console::open(&core, &game.rom, None)?, &log, &folder, moments, one_in),
        Does::Ask { threads, things } => ask(&core, &game, &log, &folder, threads, &serde_json::from_reader(File::open(things)?)?),
    }
}

/// How often a bit, or (as the ninth) the whole number, rose and fell from a save to the next.
#[derive(Clone, Default)]
struct Moves {
    up: u32,
    down: u32,
    first: u64,
    /// A room a save held it in, and the frames at which a second one did
    room: Option<Point>,
    second: u64,
}

struct Seen {
    origin: Vec<u8>,
    moves: Vec<[Moves; 9]>,
    /// Rose while losing a bit
    cleared: Vec<u32>,
    /// Of each byte that never fell, the saves (by number) at which it rose
    rises: Vec<Vec<u32>>,
    saves: u32,
}

impl Seen {
    fn see(&mut self, before: &[u8], now: &[u8], room: Point, frames: u64) {
        self.saves += 1;
        for from in (0..now.len()).step_by(16) {
            let to = (from + 16).min(now.len());
            if before[from..to] != now[from..to] {
                (from..to).filter(|&byte| before[byte] != now[byte]).for_each(|byte| self.moved(byte, before[byte], now[byte], frames));
            }
            if now[from..to] != self.origin[from..to] {
                (from..to).for_each(|byte| self.held(byte, now[byte], room, frames));
            }
        }
    }

    fn moved(&mut self, byte: usize, was: u8, is: u8, frames: u64) {
        self.cleared[byte] += u32::from(is > was && is & was != was);
        let bits = (0..8).filter(|bit| (is ^ was) >> bit & 1 == 1).map(|bit| (bit, is >> bit & 1 == 1));
        for (k, up) in bits.chain([(8, is > was)]) {
            let moves = &mut self.moves[byte][k];
            if up && moves.up == 0 {
                moves.first = frames;
            }
            if up { moves.up += 1 } else { moves.down += 1 }
        }
        if self.moves[byte][8].down > 0 {
            self.rises[byte] = Vec::new();
        } else if self.rises[byte].len() < 1_000_000 {
            self.rises[byte].push(self.saves);
        }
    }

    fn held(&mut self, byte: usize, is: u8, room: Point, frames: u64) {
        let new = is & !self.origin[byte];
        if is == self.origin[byte] || self.moves[byte][8].second > 0 && (0..8).all(|bit| new >> bit & 1 == 0 || self.moves[byte][bit].second > 0) {
            return;
        }
        for k in (0..8).filter(|bit| new >> bit & 1 == 1).chain([8]) {
            let moves = &mut self.moves[byte][k];
            match moves.room {
                None => moves.room = Some(room),
                Some(known) if known != room && moves.second == 0 => moves.second = frames.max(1),
                _ => {}
            }
        }
    }

    /// Everything ever seen rising more often than falling: byte, mask, up, down, first, second.
    fn rose(&self) -> Vec<[u64; 6]> {
        (0..self.origin.len()).flat_map(|byte| (0..9).map(move |k| (byte, k))).filter(|&(byte, k)| (k == 8) == (self.cleared[byte] > 0)).filter_map(|(byte, k)| {
            let moves = &self.moves[byte][k];
            let mask = if k == 8 { 255 } else { 1 << k };
            (moves.up > 2 * moves.down).then_some([byte as u64, mask, u64::from(moves.up), u64::from(moves.down), moves.first, moves.second])
        }).collect()
    }
}

fn read(console: &Console, log: &Reader, folder: &Path, moments: Vec<u64>, one_in: u64) -> Result<()> {
    let origin = console.whole_memory(&log.first()?);
    let mut seen = Seen { moves: vec![Default::default(); origin.len()], cleared: vec![0; origin.len()], rises: vec![Vec::new(); origin.len()], saves: 0, origin };
    let mut lists = BufWriter::new(File::create(folder.join("lists.jsonl"))?);
    let mut finds = BufWriter::new(File::create(folder.join("finds.jsonl"))?);
    let mut moments = moments.into_iter().map(|moment| moment * 1_000_000).peekable();
    let (mut rooms, mut saves, mut told) = (std::collections::HashSet::new(), 0_u64, Value::Null);
    Told::watched(log, console, |world, record, memories| {
        if moments.next_if(|&moment| world.frames >= moment).is_some() {
            let mut out = BufWriter::new(File::create(folder.join(format!("{}.held", world.frames / 1_000_000)))?);
            let entries: Vec<_> = world.archive.hoard.0.iter().map(|entry| (entry.byte, entry.mask, entry.kind)).collect();
            writeln!(out, "{}", json!({"entries": entries, "lasting": world.tally.lasting(), "rose": seen.rose(), "saves": saves, "rises": world.tally.lasting().into_iter().map(|byte| (byte, &seen.rises[byte])).collect::<Vec<_>>()}))?;
            for (_, save) in world.archive.saves() {
                writeln!(out, "{}", json!([format!("{:?}", save.place), save.visit.held]))?;
            }
        }
        match record {
            Record::Hoard { hoard, .. } => {
                let of = |kind: Kind| hoard.0.iter().filter(|entry| entry.kind == kind).map(|entry| (entry.byte, entry.mask)).collect::<Vec<_>>();
                let now = json!({"items": of(Kind::Item), "unsure": of(Kind::Unsure), "proven": of(Kind::Proven)});
                if now != told {
                    writeln!(lists, "{}", json!({"at": world.frames, "list": now, "rose": seen.rose()}))?;
                    told = now;
                }
            }
            Record::Save(save) => {
                saves += 1;
                let (Some(room), Some(memories)) = (save.place.room().filter(|_| save.parent != Id(0)), memories) else { return Ok(()) };
                seen.see(&memories.before, &memories.now, room, world.frames);
                let new = rooms.insert(room);
                if new || saves.wrapping_mul(0x9E37_79B9_7F4A_7C15) >> 32 < (1 << 32) / one_in {
                    writeln!(finds, "{}", json!({"at": world.frames, "new": new, "room": room, "look": save.look, "length": save.length, "parent": save.parent, "presses": save.presses, "position": save.position}))?;
                }
            }
            _ => {}
        }
        Ok(())
    })?;
    Ok(())
}

struct Find {
    at: u64,
    new: bool,
    parent: Id,
    presses: Vec<u8>,
    position: Point,
}

type End = (String, Point, BTreeMap<usize, u8>);

fn ask(core: &Path, game: &Game, log: &Reader, folder: &Path, threads: usize, things: &Value) -> Result<()> {
    let first = log.first()?;
    let Record::Began { settings, .. } = log.record(Id(0))? else { anyhow::bail!("no run") };
    let rules = Arc::new(serde_json::from_str::<Settings>(&settings)?.rules);
    let entries: Arc<Vec<(usize, u8)>> = Arc::new(serde_json::from_value(things["things"].clone())?);
    let watched: Arc<Vec<usize>> = Arc::new(serde_json::from_value(things["supplies"].clone())?);
    let finds: Vec<Find> = std::fs::read_to_string(folder.join("finds.jsonl"))?.lines().map(|line| {
        let told: Value = serde_json::from_str(line)?;
        Ok(Find { at: told["at"].as_u64().context("at")?, new: told["new"] == true, parent: serde_json::from_value(told["parent"].clone())?,
            presses: serde_json::from_value(told["presses"].clone())?, position: serde_json::from_value(told["position"].clone())? })
    }).collect::<Result<_>>()?;
    let made = pool::Game { core: core.to_path_buf(), rom: game.rom.clone(), pieces: Some(translate::made(core, &game.rom, std::slice::from_ref(&first))?) };
    let pool = Pool::new(&made, threads, &first, [0, 0])?;
    let (log, origin) = (log.clone(), pool::Game::console(&made)?.whole_memory(&first));
    let lines = pool.map(finds, move |player, find| {
        let start = log.save(find.parent)?;
        let state = player.state(&log, find.parent)?;
        let memory = player.console.whole_memory(&state);
        let held: Vec<(usize, u8)> = entries.iter().copied().filter(|&(byte, mask)| memory[byte] & mask != origin[byte] & mask).collect();
        let mut without = |taken: &[(usize, u8)]| -> Result<End> {
            let mut state = state.clone();
            for &(byte, mask) in taken {
                let at = player.console.offset(byte);
                state[at] = state[at] & !mask | origin[byte] & mask;
            }
            played(player, &rules, state, start.position, &find.presses, &watched)
        };
        let whole = without(&[])?;
        let all = without(&held)?;
        let alone = held.iter().map(|&thing| {
            let end = without(&[thing])?;
            Ok((thing, end.0 != whole.0, end.1 != whole.1, end.2.iter().filter(|(byte, amount)| **byte != thing.0 && whole.2[byte] != **amount).map(|(byte, _)| *byte).collect::<Vec<_>>()))
        }).collect::<Result<Vec<_>>>()?;
        Ok(json!({"at": find.at, "new": find.new, "steps": find.presses.len(), "as found": whole.1 == find.position, "all matter": all.0 != whole.0, "supplies": all.2 != whole.2,
            "alone": alone, "from": start.position, "to": whole.1}).to_string())
    })?;
    std::fs::write(folder.join("asked.jsonl"), lines.join("\n") + "\n")?;
    Ok(())
}

/// Where these buttons end, and how much of the supplies is left.
fn played(player: &mut Player, rules: &Rules, mut state: Vec<u8>, position: Point, presses: &[u8], supplies: &[usize]) -> Result<End> {
    let console = &mut player.console;
    console.load(&state)?;
    let mut camera = Camera::new(&rules.whereabouts, console, &state, position);
    let mut anchors = Anchors::default();
    for &press in presses {
        console.hold(rules.presses[usize::from(press)], FRAMES_PER_STEP);
        console.save(&mut state)?;
        camera.step(console, &state, &mut anchors);
    }
    let memory = console.whole_memory(&state);
    let place = rules.whereabouts.place(camera.position, camera.scroll, &memory, &[]);
    Ok((format!("{place:?}"), camera.position, supplies.iter().map(|&byte| (byte, memory[byte])).collect()))
}
