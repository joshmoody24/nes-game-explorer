use std::hint::black_box;
use std::io::{BufWriter, Write};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::sync::Barrier;
use std::thread;
use std::time::{Duration, Instant};

use anyhow::{Context, Result};
use clap::{Args, Parser, Subcommand};
use explorer_core::console::Console;
use explorer_core::log::{Id, Packer, Reader, Record};
use explorer_core::pool::Game;
use explorer_core::run::{begin, go_on, Limits, Told};
use explorer_core::tape;
use serde_json::json;

#[derive(Parser)]
struct Command {
    #[command(subcommand)]
    does: Does,
}

#[derive(Subcommand)]
enum Does {
    /// Plays a tape once and writes the state and the memory after each hold to standard output.
    Play {
        #[command(flatten)]
        played: Played,
        /// So many other threads play it too meanwhile, each on a console of its own
        #[arg(long, default_value_t = 0)]
        beside: usize,
    },
    /// Explores a game: goes on with the run in a file, or begins one there.
    Run {
        #[command(flatten)]
        stored: Stored,
        /// A new run's: run::Settings as JSON
        #[arg(long)]
        settings: Option<PathBuf>,
        /// Stop at so many frames of the run in all
        #[arg(long, default_value_t = u64::MAX)]
        frames: u64,
        #[arg(long, default_value_t = 1e6)]
        minutes: f64,
        #[arg(long, default_value_t = 1)]
        threads: usize,
        #[arg(long, default_value_t = 0)]
        seed: i64,
    },
    /// A run's live saves, a line of JSON each, oldest first.
    Saves {
        #[command(flatten)]
        stored: Stored,
    },
    /// What bytes of memory each save ever made held, a line of JSON each: its id, the frames played by then, its place, the bytes.
    Bytes {
        #[command(flatten)]
        stored: Stored,
        #[arg(required = true)]
        bytes: Vec<usize>,
    },
    /// The buttons from a run's start to a save, a byte a step: positions in the rules' presses.
    Presses { log: PathBuf, id: u64 },
    /// Plays a tape over and over, on several threads at once, and says how many frames a second that makes together.
    Speed {
        #[command(flatten)]
        played: Played,
        #[arg(long, default_value_t = 1)]
        threads: usize,
        #[arg(long, default_value_t = 5.0)]
        seconds: f64,
    },
}

/// A run's file and the game it is of.
#[derive(Args)]
struct Stored {
    log: PathBuf,
    #[arg(long, env = "QUICKNES_CORE")]
    core: PathBuf,
    #[arg(long)]
    rom: PathBuf,
    /// The ROM's translated code for this core
    #[arg(long)]
    pieces: Option<PathBuf>,
}

impl Stored {
    fn game(&self) -> Game {
        Game { core: self.core.clone(), rom: self.rom.clone(), pieces: self.pieces.clone() }
    }
}

#[derive(Args)]
struct Played {
    #[arg(long, env = "QUICKNES_CORE")]
    core: PathBuf,
    #[arg(long)]
    rom: PathBuf,
    /// The ROM's translated code for this core
    #[arg(long)]
    pieces: Option<PathBuf>,
    #[arg(long)]
    tape: PathBuf,
    /// Saved states, by which the tape numbers them
    starts: Vec<PathBuf>,
}

impl Played {
    fn console(&self) -> Result<Console> {
        Console::open(&self.core, &self.rom, self.pieces.as_deref())
    }

    fn read(&self) -> Result<(Vec<Vec<u8>>, Vec<tape::Act>)> {
        Ok((self.starts.iter().map(std::fs::read).collect::<Result<_, _>>()?, tape::read(&std::fs::read_to_string(&self.tape)?)?))
    }
}

fn play(played: &Played, beside: usize) -> Result<()> {
    let (starts, tape) = played.read()?;
    let done = AtomicBool::new(false);
    let other = || -> Result<()> {
        let mut console = played.console()?;
        while !done.load(Relaxed) {
            tape::play(&mut console, &starts, &tape[..tape.len().min(100)], |_, _| Ok(()))?;
        }
        Ok(())
    };
    let written = || -> Result<()> {
        let mut out = BufWriter::new(std::io::stdout().lock());
        tape::play(&mut played.console()?, &starts, &tape, |state, memory| {
            out.write_all(state)?;
            memory.into_iter().try_for_each(|piece| Ok(out.write_all(piece)?))
        })?;
        Ok(out.flush()?)
    };
    thread::scope(|scope| {
        let others: Vec<_> = (0..beside).map(|_| scope.spawn(other)).collect();
        let result = written();
        done.store(true, Relaxed);
        others.into_iter().try_for_each(|thread| thread.join().expect("a thread panicked"))?;
        result
    })
}

/// Frames a second of all threads together.
fn speed(played: &Played, threads: usize, seconds: f64) -> Result<f64> {
    let (starts, tape) = played.read()?;
    let ready = Barrier::new(threads);
    let one = || -> Result<f64> {
        let console = played.console();
        ready.wait();
        let mut console = console?;
        let mut memory = Vec::new();
        let (began, mut frames) = (Instant::now(), 0);
        while began.elapsed() < Duration::from_secs_f64(seconds) {
            frames += tape::play(&mut console, &starts, &tape, |_, pieces| {
                memory.clear();
                pieces.into_iter().for_each(|piece| memory.extend_from_slice(piece));
                black_box(&memory);
                Ok(())
            })?;
        }
        Ok(frames as f64 / began.elapsed().as_secs_f64())
    };
    thread::scope(|scope| {
        let playing: Vec<_> = (0..threads).map(|_| scope.spawn(one)).collect();
        playing.into_iter().map(|thread| thread.join().expect("a thread panicked")).sum()
    })
}

fn main() -> Result<()> {
    match Command::parse().does {
        Does::Play { played, beside } => play(&played, beside),
        Does::Run { settings, stored, frames, minutes, threads, seed } => {
            if !stored.log.exists() {
                begin(&stored.log, &std::fs::read_to_string(settings.context("a new run needs --settings")?)?, &stored.game())?;
            }
            go_on(&stored.log, &stored.game(), &Limits { frames, time: Duration::from_secs_f64(minutes * 60.0), threads, seed })?;
            Ok(())
        }
        Does::Saves { stored } => {
            let told = Told::by(&Reader::open(&stored.log)?, &stored.game().console()?)?;
            let mut out = BufWriter::new(std::io::stdout().lock());
            for (id, save) in told.world.archive.saves() {
                let line = json!({"id": id, "parent": save.parent, "place": save.place, "position": save.position, "held": save.visit.held, "length": save.visit.length, "at": save.at, "tries": save.tries});
                writeln!(out, "{line}")?;
            }
            Ok(out.flush()?)
        }
        Does::Bytes { stored, bytes } => {
            let (log, console) = (Reader::open(&stored.log)?, stored.game().console()?);
            let mut packer = Packer::new(&log.first()?)?;
            let mut out = BufWriter::new(std::io::stdout().lock());
            let mut frames = 0;
            log.replay(|id, record| {
                match record {
                    Record::Save(save) => {
                        let held = console.bytes(&packer.unpack(&save.state)?, &bytes);
                        writeln!(out, "{}", json!({"id": id, "at": frames, "place": save.place, "bytes": held}))?;
                    }
                    Record::Tried(tried) => frames += tried.frames,
                    Record::Dreamt(dreams) => frames += dreams.iter().map(|dream| dream.frames).sum::<u64>(),
                    Record::Began { .. } | Record::Hoard { .. } => {}
                }
                Ok(())
            })?;
            Ok(out.flush()?)
        }
        Does::Presses { log, id } => Ok(std::io::stdout().write_all(&Reader::open(&log)?.presses(Id(id))?)?),
        Does::Speed { played, threads, seconds } => {
            println!("{:.0}", speed(&played, threads, seconds)?);
            Ok(())
        }
    }
}
