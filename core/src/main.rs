use std::io::{BufWriter, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;

use anyhow::{ensure, Context, Result};
use clap::{Args, Parser, Subcommand};
use explorer_core::compare::{self, Comparison, Counted, Side};
use explorer_core::console::Console;
use explorer_core::dice::Dice;
use explorer_core::game;
use explorer_core::log::{Id, Packer, Reader, Record};
use explorer_core::run::{self, Limits, Settings, Told};
use explorer_core::show::{self, Names};
use explorer_core::{clip, player, pool, starts, translate, verdict};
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
    /// Two explorers play the same starts with the same dice until it is clear which finds things sooner. tools/compare does it for two commits.
    Compare {
        rom: PathBuf,
        /// "program options...": the explorer as it was, and what its play is told besides
        #[arg(long)]
        old: Side,
        /// The same of the changed one
        #[arg(long)]
        new: Side,
        /// What counts as found, and the stages to play: names/metroid.compare.toml
        #[arg(long)]
        counted: PathBuf,
        /// The folder of the stages' saves
        #[arg(long)]
        starts: PathBuf,
        /// What earlier comparisons of the same two printed: their pairs count too
        #[arg(long)]
        known: Option<PathBuf>,
        /// How many times as fast still counts as the same
        #[arg(long, default_value_t = 1.25)]
        within: f64,
        /// The length of a game. A change that acts only once a run has learnt something (goals) needs long ones
        #[arg(long, default_value_t = 10_000_000)]
        frames: u64,
        /// Ends within so many seconds; games still at play then don't count
        #[arg(long, default_value_t = 600)]
        seconds: u64,
        #[arg(long, default_value_t = 0)]
        seed: i64,
    },
    /// The same rule for a test of your own. It reads a pair of numbers a line, the old side's and the new one's: rates, or anything above 0 where
    /// twice as much is twice as good. Ask after every pair, stop once it is clear.
    Verdict {
        #[arg(long, default_value_t = 1.25)]
        within: f64,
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
            let every = starts::read(file)?.count() / MOMENTS + 1;
            for start in starts::read(file)?.step_by(every) {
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
    /// A new run only: live saves at most [default: 1000000]
    #[arg(long)]
    saves: Option<usize>,
}

impl Beginning {
    fn fits(&self, run: &Path) -> Result<()> {
        let began = Reader::open(run)?.began()?;
        let has = Settings::of(&began)?;
        let Beginning { from, odd_tries, saves } = self; // each, so that an option added is asked about too
        let from = from.as_deref().map(run::digest).transpose()?;
        for (other, option) in [
            (from.is_some() && from != began.from, "--from"),
            (*odd_tries && !has.rules.odd_tries, "--odd-tries"),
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
            let Beginning { from, odd_tries, saves } = beginning;
            let moments = known.moments(from.as_deref())?;
            let made = known.made(&moments)?;
            if !run.exists() {
                let begun = run::begin(&run, &game::settings(find_player(&made, &moments)?, odd_tries, saves.unwrap_or(SAVES)).to_string(), &made, from.as_deref())?;
                if from.is_some() {
                    println!("{begun} saves to begin from; of those at one place that hold different things only one stays, as a new run doesn't know yet what is worth holding");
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
                    Record::Began(_) | Record::Hoard { .. } => {}
                }
                Ok(())
            })?;
            out.flush()?;
        }
        Does::Compare { rom, old, new, counted, starts, known, within, frames, seconds, seed } => {
            let known = known.map(std::fs::read_to_string).transpose()?.unwrap_or_default();
            let comparison = Comparison { rom: &rom, sides: [old, new], counted: Counted::read(&counted)?, starts: &starts, within, frames };
            comparison.play(&mut std::io::stdout(), compare::pairs(&known)?, seed, Duration::from_secs(seconds))?;
        }
        Does::Verdict { within } => {
            let range = verdict::range(&verdict::differences(&std::io::read_to_string(std::io::stdin())?)?, verdict::MISSES);
            println!("{}: {range}", verdict::answer(&range, within));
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
