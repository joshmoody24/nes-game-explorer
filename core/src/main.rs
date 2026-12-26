use std::hint::black_box;
use std::io::{BufWriter, Write};
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::sync::Barrier;
use std::thread;
use std::time::{Duration, Instant};

use anyhow::Result;
use clap::{Args, Parser, Subcommand};
use explorer_core::console::Console;
use explorer_core::tape;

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
        Does::Tries => explorer_core::tries::serve(std::io::stdin().lock(), BufWriter::new(std::io::stdout().lock())),
        Does::Speed { played, threads, seconds } => {
            println!("{:.0}", speed(&played, threads, seconds)?);
            Ok(())
        }
    }
}
