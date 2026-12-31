use std::collections::BTreeMap;
use std::io::{stdout, BufWriter, Write};
use std::path::PathBuf;
use std::time::Duration;

use anyhow::{Context, Result};
use clap::{Args, Parser, Subcommand};
use explorer_core::console::Console;
use explorer_core::diary::{self, Entry};
use explorer_core::dice::Dice;
use explorer_core::{file, game};
use explorer_core::lines::Id;
use explorer_core::packed::Packer;
use explorer_core::place::Point;
use explorer_core::run::{self, Limits, Replayed};
use explorer_core::show::{self, Names};
use explorer_core::clip::{self, Way};
use explorer_core::{player, pool, tell, translate, verdict};
use serde_json::json;

const CHUNK: u64 = 800_000_000; // frames, some 20 minutes on 16 threads; each writing of a late run's file is tens of MB

/// Explores a game it was told nothing about, from power-on to its ending.
#[derive(Parser)]
struct Command {
    #[command(subcommand)]
    does: Does,
}

#[derive(Subcommand)]
enum Does {
    /// Plays: goes on with a run, or begins one where there is no such file. If it beats the game, the whole way is filmed, into an .mp4 beside the run.
    Play {
        #[command(flatten)]
        stored: Stored,
        /// Stop at so many frames of the run in all
        #[arg(long, default_value_t = u64::MAX)]
        frames: u64,
        #[arg(long, default_value_t = 1e6)]
        minutes: f64,
        #[arg(long, default_value_t = 1)]
        threads: usize,
        #[arg(long, default_value_t = 0)]
        seed: i64,
        /// Writes the file every so many frames, and at the end: a kill loses no more
        #[arg(long, default_value_t = CHUNK)]
        chunk: u64,
    },
    /// How far a run got.
    Show {
        #[command(flatten)]
        stored: Stored,
        /// People's words for what the game's memory holds: names/metroid.toml
        #[arg(long)]
        names: Option<PathBuf>,
    },
    /// A video of the way to a save, with sound; after the one that beat the game it goes on with nothing held, to show the ending. In place of the run, the .buttons
    /// file that play puts beside the film will do: it is refused if the game doesn't end there.
    Clip {
        #[command(flatten)]
        stored: Stored,
        /// As show names it; without one, the save that beat the game, or the newest
        save: Option<u64>,
        /// So many of the way's last seconds; more than there are: from switching on
        #[arg(long, default_value_t = 60.0)]
        last: f64,
        #[arg(long, default_value = "clip.mp4")]
        to: PathBuf,
    },
    /// What a run did, a line of JSON for each try, for the dreams of each round and whenever its goals changed, with the run's frames after it. To the goals it adds how many
    /// tries went for each since the diary began, and since when that is; numbers of one room share theirs.
    Diary {
        run: PathBuf,
        /// Tries from this save
        #[arg(long)]
        start: Option<u64>,
        /// Tries that came to this room, dreams of it and goals there: x,y
        #[arg(long, value_parser = room, allow_hyphen_values = true)]
        room: Option<Point>,
        /// In frames of the run
        #[arg(long, default_value_t = 0)]
        after: u64,
        #[arg(long, default_value_t = u64::MAX)]
        until: u64,
    },
    /// What bytes of memory held in every save the run made (without its diary: in the one it began from and the living), a line of JSON each: its id, the frames played when it was
    /// made, its place, the bytes.
    Bytes {
        #[command(flatten)]
        stored: Stored,
        /// Only the living saves. Of a big run anything else takes more memory than there is
        #[arg(long)]
        living: bool,
        #[arg(required = true)]
        bytes: Vec<usize>,
    },
    /// Which of two sides is better, and how sure that is, or that it is too close to say. It reads a pair of numbers a line, the old side's and the new
    /// one's: rates, or anything above 0 where twice as much is twice as good. Ask after every pair, stop once it is clear.
    Verdict {
        #[arg(long, default_value_t = 1.25)]
        within: f64,
    },
}

fn room(told: &str) -> Result<Point> {
    let (x, y) = told.split_once(',').context("a room is x,y")?;
    Ok([x.parse()?, y.parse()?])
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
    /// Without translated code.
    fn plain(&self) -> pool::Game {
        pool::Game { core: self.core.clone(), rom: self.rom.clone(), pieces: None }
    }

    fn console(&self) -> Result<Console> {
        self.plain().console()
    }

    /// Where play begins.
    fn first(&self) -> Result<Vec<u8>> {
        game::enter(&mut self.console()?)
    }

    /// For whoever plays a stored run's lines again.
    fn played(&self) -> Result<pool::Game> {
        self.made(&self.first()?)
    }

    /// The game as a run's threads open it; its translated code is made if it isn't here.
    fn made(&self, first: &[u8]) -> Result<pool::Game> {
        Ok(pool::Game { pieces: Some(translate::made(&self.core, &self.rom, first)?), ..self.plain() })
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
        Does::Play { stored: Stored { known, run }, frames, minutes, threads, seed, chunk } => {
            let first = known.first()?;
            let made = known.made(&first)?;
            if !run.exists() {
                let whereabouts = player::find(&mut made.console()?, &first, &mut Dice::new(&[0]))?;
                run::begin_at(&run, whereabouts, &made, first)?;
            }
            let limits = Limits { frames, time: Duration::from_secs_f64(minutes * 60.0), threads, seed, saves: usize::MAX, chunk };
            let (beaten, frames, programs) = { let world = run::go_on(&run, &made, &limits)?; (world.beaten, world.frames, show::programs(&world)) };
            if let Some(save) = beaten {
                tell(stdout(), &format!("beaten by save {} at {:.2}M frames, {programs}", save.0, frames as f64 / 1e6));
                let way = Way::to(save, &file::Stored::read(&run)?, &made)?;
                let [video, buttons] = ["mp4", "buttons"].map(|what| file::beside(&run, what));
                if way.write(&buttons)? {
                    tell(stdout(), &format!("what was pressed: {}", buttons.display()));
                }
                clip::film(&way, &made, f64::INFINITY, &video).context("no film of it")?;
                tell(stdout(), &format!("the film of it: {}", video.display()));
            }
        }
        Does::Show { stored: Stored { known, run }, names } => {
            let names = names.as_deref().map(Names::read).transpose()?.unwrap_or_default();
            let (began, world) = run::read(&run, &known.played()?)?;
            show::write(&mut stdout().lock(), &began.first, &world, &known.console()?, &names)?;
        }
        Does::Clip { stored: Stored { known, run }, save, last, to } => {
            if run.extension().is_some_and(|kind| kind == "buttons") {
                return clip::film(&Way::read(&run)?, &known.plain(), last, &to);
            }
            let game = known.plain();
            let way = {
                let mut stored = file::Stored::read(&run)?;
                diary::recall(&run, &mut stored.world.lines)?;
                let world = &stored.world;
                let save = save.map(Id).or(world.beaten).or_else(|| world.archive.saves().last().map(|(id, _)| id)).context("the run holds no save")?;
                Way::to(save, &stored, &game)?
            };
            clip::film(&way, &game, last, &to)?;
        }
        Does::Diary { run, start, room, after, until } => {
            let mut out = BufWriter::new(stdout().lock());
            let (mut tries, mut since) = (BTreeMap::<Point, u64>::new(), None);
            for entry in diary::read(&run)? {
                let (frames, entry) = entry?;
                let since = *since.get_or_insert(frames);
                if let Entry::Tried { aim: Some(aim), .. } = &entry {
                    *tries.entry(aim.end).or_default() += 1;
                }
                let from_there = start.is_none_or(|save| matches!(entry, Entry::Tried { start, .. } if start == Id(save)));
                if from_there && (after..=until).contains(&frames) && room.is_none_or(|room| entry.is_of(room)) {
                    let line = match &entry {
                        Entry::Goals(goals) => json!({"frames": frames, "did": entry, "tries": goals.iter().map(|one| one.goal.room().and_then(|end| tries.get(&end)).unwrap_or(&0)).collect::<Vec<_>>(), "since": since}),
                        _ => json!({"frames": frames, "did": entry}),
                    };
                    writeln!(out, "{line}")?;
                }
            }
            out.flush()?;
        }
        Does::Bytes { stored: Stored { known, run }, living, bytes } => {
            let (began, saves) = run::replayed(&run, &known.played()?, living)?;
            let (console, mut packer) = (known.console()?, Packer::new(&began.first)?);
            let mut out = BufWriter::new(stdout().lock());
            for (id, Replayed { at, place, state }) in saves {
                let held = console.bytes(&packer.unpack(&state)?, &bytes);
                writeln!(out, "{}", json!({"id": id, "at": at, "place": place, "bytes": held}))?;
            }
            out.flush()?;
        }
        Does::Verdict { within } => {
            let range = verdict::range(&verdict::differences(&std::io::read_to_string(std::io::stdin())?)?, verdict::MISSES);
            println!("{}: {range}", verdict::answer(&range, within));
        }
    }
    Ok(())
}
