use std::fs::File;
use std::hint::black_box;
use std::io::{BufRead, BufReader, BufWriter, Read, Write};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering::Relaxed};
use std::sync::Barrier;
use std::thread;
use std::time::{Duration, Instant};

use anyhow::Result;
use clap::{Args, Parser, Subcommand};
use explorer_core::console::Console;
use explorer_core::dreams::{ask, bosses, Asked, Dream, Known, Learned, A_PIECE};
use explorer_core::place::Point;
use explorer_core::play::Rules;
use explorer_core::tape;
use serde::Deserialize;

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
    /// Plays the tries asked for on standard input as a worker of the explorer does, and writes what each found to standard output (tries.rs).
    Tries,
    /// Dreams in the rooms of a file (Rooms, a line of JSON, then their saves' states) and writes each Dream, a line of JSON, then the bosses that all name.
    Dream {
        #[command(flatten)]
        game: Game,
        #[arg(long, default_value_t = 1)]
        threads: usize,
        /// How often each room is asked
        #[arg(long, default_value_t = 1)]
        times: usize,
        #[arg(long, default_value_t = 0)]
        seed: i64,
        rooms: PathBuf,
    },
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

#[derive(Args)]
struct Game {
    #[arg(long, env = "QUICKNES_CORE")]
    core: PathBuf,
    #[arg(long)]
    rom: PathBuf,
    /// The ROM's translated code for this core
    #[arg(long)]
    pieces: Option<PathBuf>,
}

impl Game {
    fn console(&self) -> Result<Console> {
        Console::open(&self.core, &self.rom, self.pieces.as_deref())
    }
}

#[derive(Args)]
struct Played {
    #[command(flatten)]
    game: Game,
    #[arg(long)]
    tape: PathBuf,
    /// Saved states, by which the tape numbers them
    starts: Vec<PathBuf>,
}

impl Played {
    fn read(&self) -> Result<(Vec<Vec<u8>>, Vec<tape::Act>)> {
        Ok((self.starts.iter().map(std::fs::read).collect::<Result<_, _>>()?, tape::read(&std::fs::read_to_string(&self.tape)?)?))
    }
}

fn play(played: &Played, beside: usize) -> Result<()> {
    let (starts, tape) = played.read()?;
    let done = AtomicBool::new(false);
    let other = || -> Result<()> {
        let mut console = played.game.console()?;
        while !done.load(Relaxed) {
            tape::play(&mut console, &starts, &tape[..tape.len().min(100)], |_, _| Ok(()))?;
        }
        Ok(())
    };
    let written = || -> Result<()> {
        let mut out = BufWriter::new(std::io::stdout().lock());
        tape::play(&mut played.game.console()?, &starts, &tape, |state, memory| {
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
        let console = played.game.console();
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

#[derive(Deserialize)]
struct Rooms {
    rules: Rules,
    known: Known,
    lasting: Vec<usize>,
    most: Vec<(usize, u8)>,
    state_size: usize,
    /// Each room and how many states are its
    rooms: Vec<(Point, usize)>,
}

fn dream(game: &Game, threads: usize, times: usize, seed: i64, rooms: &Path) -> Result<()> {
    let mut file = BufReader::new(File::open(rooms)?);
    let mut line = String::new();
    file.read_line(&mut line)?;
    let Rooms { rules, known, lasting, most, state_size, rooms } = serde_json::from_str(&line)?;
    let mut state = || -> Result<Vec<u8>> {
        let mut state = vec![0; state_size];
        file.read_exact(&mut state)?;
        Ok(state)
    };
    let asked = rooms.into_iter().map(|(room, count)| Ok(Asked { room, played: 0, states: (0..count).map(|_| state()).collect::<Result<_>>()? })).collect::<Result<Vec<_>>>()?;
    let learned = Learned { known: &known, lasting: &lasting, most: &most };
    let next = AtomicUsize::new(0);
    let one = || -> Result<Vec<(usize, Dream)>> {
        let (mut console, mut dreams) = (game.console()?, Vec::new());
        loop {
            let turn = next.fetch_add(1, Relaxed);
            if turn >= times * asked.len() {
                return Ok(dreams);
            }
            dreams.push((turn, ask(&mut console, &rules, learned, &asked[turn % asked.len()], A_PIECE, seed + (turn / asked.len()) as i64)));
        }
    };
    let mut dreams = thread::scope(|scope| {
        let asking: Vec<_> = (0..threads).map(|_| scope.spawn(one)).collect();
        asking.into_iter().map(|thread| thread.join().expect("a thread panicked")).collect::<Result<Vec<_>>>()
    })?
    .concat();
    dreams.sort_by_key(|(turn, _)| *turn);
    let dreams: Vec<Dream> = dreams.into_iter().map(|(_, dream)| dream).collect();
    for dream in &dreams {
        println!("{}", serde_json::to_string(dream)?);
    }
    println!("{}", serde_json::to_string(&bosses(&dreams))?);
    Ok(())
}

fn main() -> Result<()> {
    match Command::parse().does {
        Does::Play { played, beside } => play(&played, beside),
        Does::Tries => explorer_core::tries::serve(std::io::stdin().lock(), BufWriter::new(std::io::stdout().lock())),
        Does::Dream { game, threads, times, seed, rooms } => dream(&game, threads, times, seed, &rooms),
        Does::Speed { played, threads, seconds } => {
            println!("{:.0}", speed(&played, threads, seconds)?);
            Ok(())
        }
    }
}
