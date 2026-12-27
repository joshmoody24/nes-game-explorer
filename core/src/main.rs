use std::io::{BufWriter, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;

use anyhow::{ensure, Context, Result};
use clap::{Args, Parser, Subcommand};
use explorer_core::console::Console;
use explorer_core::dice::Dice;
use explorer_core::game;
use explorer_core::log::{Id, Packer, Reader, Record};
use explorer_core::race::{self, Side};
use explorer_core::run::{self, Limits, Settings, Told};
use explorer_core::show::{self, Names};
use explorer_core::{clip, player, pool, starts, translate};
use serde_json::json;

const SAVES: usize = 1_000_000;
const MOMENTS: usize = 64; // of a file of starts, that show which code to translate and where the player is

/// Explores a game it was told nothing about, from power-on to its ending.
#[derive(Parser)]
struct Command {
    #[command(subcommand)]
    does: Does,
}

#[derive(Subcommand)]
enum Does {
    /// Plays: goes on with a run, or begins one where there is no such file.
    Play {
        #[command(flatten)]
        stored: Stored,
        #[command(flatten)]
        beginning: Beginning,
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
    /// How far a run got.
    Show {
        #[command(flatten)]
        stored: Stored,
        /// People's words for what the game's memory holds: names/metroid.toml
        #[arg(long)]
        names: Option<PathBuf>,
    },
    /// A video of the way to a save, with sound.
    Clip {
        #[command(flatten)]
        stored: Stored,
        /// As show names it; without one, the save that beat the game, or the newest
        save: Option<u64>,
        /// So many of the way's last seconds
        #[arg(long, default_value_t = 60.0)]
        last: f64,
        #[arg(long, default_value = "clip.mp4")]
        to: PathBuf,
    },
    /// What bytes of memory each save ever made held, a line of JSON each: its id, the frames played by then, its place, the bytes.
    Bytes {
        #[command(flatten)]
        stored: Stored,
        #[arg(required = true)]
        bytes: Vec<usize>,
    },
    /// Two sides play the same start and seeds at the same time, and what show says of them is laid side by side.
    Race {
        rom: PathBuf,
        /// "name=program options...": an explorer, and what its play is told besides
        #[arg(long, value_parser = Side::read, num_args = 1, required = true)]
        side: Vec<Side>,
        #[arg(long, value_delimiter = ',', default_value = "1,2,3")]
        seeds: Vec<i64>,
        /// What both sides' show is told, as show is
        #[arg(long)]
        names: Option<PathBuf>,
        /// Where the runs' files go
        #[arg(long)]
        folder: PathBuf,
        /// What both sides' play is told: -- --frames 20000000 --threads 2
        #[arg(last = true)]
        told: Vec<String>,
    },
    /// Turns a game's code into machine code, which plays several times faster, and names the file. Play does it by itself, from its starts.
    Translate {
        #[command(flatten)]
        known: Known,
        /// Later moments of the game (a file of starts), so that code only they play is translated too
        #[arg(long)]
        later: Option<PathBuf>,
    },
    /// Which bytes say where the player is, found as a new run finds them.
    Player {
        #[command(flatten)]
        known: Known,
        /// Later moments of the game (a file of starts), as a run from that file looks too
        #[arg(long)]
        later: Option<PathBuf>,
    },
}

/// All that a run is told: a game and the program that plays it.
#[derive(Args)]
struct Known {
    /// The game: roms/metroid.nes
    rom: PathBuf,
    #[arg(long, env = "QUICKNES_CORE")]
    core: PathBuf,
}

impl Known {
    fn console(&self) -> Result<Console> {
        Console::open(&self.core, &self.rom, None)
    }

    /// Where play begins, and moments spread over a file of starts.
    fn moments(&self, later: Option<&Path>) -> Result<Vec<Vec<u8>>> {
        let mut moments = vec![game::enter(&mut self.console()?)?];
        if let Some(file) = later {
            let every = starts::read(file)?.1.count() / MOMENTS + 1;
            for start in starts::read(file)?.1.step_by(every) {
                moments.push(start?.state);
            }
        }
        Ok(moments)
    }

    /// The game as a run's threads open it; its translated code is made if it isn't here.
    fn made(&self, moments: &[Vec<u8>]) -> Result<pool::Game> {
        Ok(pool::Game { core: self.core.clone(), rom: self.rom.clone(), pieces: Some(translate::made(&self.core, &self.rom, moments)?) })
    }
}

fn find_player(made: &pool::Game, moments: &[Vec<u8>]) -> Result<player::Player> {
    player::find(&mut made.console()?, moments, &mut Dice::new(&[0]))
}

/// What a run keeps from its beginning on: refused for a run that is there already, unless it was begun with the same.
#[derive(Args)]
struct Beginning {
    /// A new run only: begin from these saves (starts.rs), not from power-on
    #[arg(long)]
    from: Option<PathBuf>,
    /// A new run only: a quarter of its tries hold one button, a quarter draw every button at even odds
    #[arg(long)]
    odd_tries: bool,
    /// A new run only: lend things, and go where they do something new (goals.rs)
    #[arg(long)]
    goals: bool,
    /// A new run only: live saves at most [default: 1000000]
    #[arg(long)]
    saves: Option<usize>,
}

impl Beginning {
    fn fits(&self, run: &Path) -> Result<()> {
        let began = Reader::open(run)?.began()?;
        let has = Settings::of(&began)?;
        let Beginning { from, odd_tries, goals, saves } = self; // each, so that an option added is asked about too
        let from = from.as_deref().map(run::digest).transpose()?;
        for (other, option) in [
            (from.is_some() && from != began.from, "--from"),
            (*odd_tries && !has.rules.odd_tries, "--odd-tries"),
            (*goals && !has.goals, "--goals"),
            (saves.is_some_and(|saves| saves != has.budget), "--saves"),
        ] {
            ensure!(!other, "{} wasn't begun with this {option}, and a run keeps what it was begun with", run.display());
        }
        Ok(())
    }
}

/// A game and a run of it.
#[derive(Args)]
struct Stored {
    #[command(flatten)]
    known: Known,
    /// The run's file
    run: PathBuf,
}

fn main() -> Result<()> {
    match Command::parse().does {
        Does::Play { stored: Stored { known, run }, beginning, frames, minutes, threads, seed } => {
            if run.exists() {
                beginning.fits(&run)?;
            }
            let Beginning { from, odd_tries, goals, saves } = beginning;
            let moments = known.moments(from.as_deref())?;
            let made = known.made(&moments)?;
            if !run.exists() {
                let begun = run::begin(&run, &game::settings(find_player(&made, &moments)?, odd_tries, goals, saves.unwrap_or(SAVES)).to_string(), &made, from.as_deref())?;
                if from.is_some() {
                    println!("{begun} saves to begin from; those that another at their place makes unnecessary don't stay, by what their file says is worth holding");
                }
            }
            run::go_on(&run, &made, &Limits { frames, time: Duration::from_secs_f64(minutes * 60.0), threads, seed })?;
        }
        Does::Show { stored: Stored { known, run }, names } => {
            let names = names.as_deref().map(Names::read).transpose()?.unwrap_or_default();
            show::write(&mut std::io::stdout().lock(), &Reader::open(&run)?, &known.console()?, &names)?;
        }
        Does::Clip { stored: Stored { known, run }, save, last, to } => {
            let log = Reader::open(&run)?;
            let mut console = known.made(&known.moments(None)?)?.console()?;
            let Told { settings, first, world, .. } = Told::by(&log, &console)?;
            let save = save.map(Id).or(world.beaten).or_else(|| world.archive.saves().last().map(|(id, _)| id)).context("the run holds no save")?;
            clip::film(&log, &mut console, &settings.rules, &first, save, last, &to)?;
        }
        Does::Bytes { stored: Stored { known, run }, bytes } => {
            let (log, console) = (Reader::open(&run)?, known.console()?);
            let mut packer = Packer::new(&log.began()?.first)?;
            let mut out = BufWriter::new(std::io::stdout().lock());
            let mut frames = 0;
            log.replay(|id, record| {
                match record {
                    Record::Save(save) => {
                        let held = console.bytes(&packer.unpack(&log, &save.state)?, &bytes);
                        writeln!(out, "{}", json!({"id": id, "at": frames, "place": save.place, "bytes": held}))?;
                    }
                    Record::Tried(tried) => frames += tried.frames,
                    Record::Dreamt(dreams) => frames += dreams.iter().map(|dream| dream.frames).sum::<u64>(),
                    Record::Lent(lendings) => frames += lendings.iter().map(|lending| lending.frames).sum::<u64>(),
                    Record::Began(_) | Record::Hoard { .. } | Record::Learnt(_) => {}
                }
                Ok(())
            })?;
            out.flush()?;
        }
        Does::Race { rom, side, seeds, names, folder, told } => {
            let sides = side.try_into().ok().context("a race has two sides")?;
            race::run(&mut std::io::stdout(), &rom, names.as_deref(), &sides, &seeds, &told, &folder)?;
        }
        Does::Translate { known, later } => {
            let made = known.made(&known.moments(later.as_deref())?)?;
            println!("{}", made.pieces.expect("made just now").display());
        }
        Does::Player { known, later } => {
            let moments = known.moments(later.as_deref())?;
            let found = find_player(&known.made(&moments)?, &moments)?;
            println!("bytes {:?}, on the background (not the screen): {:?}", found.bytes, found.scrolled);
        }
    }
    Ok(())
}
