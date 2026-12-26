//! Asks a run's room again as the run did, with other dice: cut takes what each asking was given, ask dreams it.
use std::collections::BTreeMap;
use std::fs::File;
use std::path::{Path, PathBuf};

use anyhow::{Context, Result};
use clap::{Parser, Subcommand};
use explorer_core::console::Console;
use explorer_core::dreams::{ask_and_tell, of_each, Asked, Draw, Known, Learned, A_PIECE};
use explorer_core::game::Game;
use explorer_core::log::{Id, Packer, Reader, Record};
use explorer_core::place::Point;
use explorer_core::pool::{self, Pool};
use explorer_core::run::{lasting_and_most, saves_in, Settings, Told};
use explorer_core::translate;
use serde::{Deserialize, Serialize};
use serde_json::json;

#[derive(Parser)]
struct Command {
    game: PathBuf,
    #[arg(long, env = "QUICKNES_CORE")]
    core: PathBuf,
    #[command(subcommand)]
    does: Does,
}

#[derive(Subcommand)]
enum Does {
    /// Writes a file for each of the room's first askings, <folder>/<frames of the run, M>.moment, and <folder>/played.jsonl: at each time the run could
    /// dream, what each room was played until then, where that changed.
    Cut { run: PathBuf, folder: PathBuf, #[arg(long, value_delimiter = ',')] room: Vec<i64>, #[arg(long)] askings: usize },
    /// A line for each save of a cut: its id and these bytes
    Bytes { cut: PathBuf, bytes: Vec<usize> },
    /// A line for each dream
    Ask {
        cuts: Vec<PathBuf>,
        #[arg(long, default_value_t = 1)]
        first_seed: i64,
        #[arg(long)]
        seeds: i64,
        #[arg(long)]
        threads: usize,
        /// What the answer key asks after: how far these bytes came in each dream
        #[arg(long, value_delimiter = ',')]
        about: Vec<usize>,
        /// byte=value lent to every save
        #[arg(long, value_delimiter = ',')]
        lend: Vec<String>,
        /// Lent only where it is more than the save has
        #[arg(long)]
        at_least: bool,
        /// A cut whose run knew what these dreams are told, in place of their own
        #[arg(long)]
        knowing: Option<PathBuf>,
        /// Which supplies' most goes along with it: all of the other cut's (default) or none of them
        #[arg(long)]
        but_supplies: bool,
        /// Not dreams, but each save's own odds: --each <mark's byte>, --seeds tries each, about the first byte asked after
        #[arg(long)]
        each: Option<usize>,
        /// Whose copies (dreams::Draw): set, as the run did, evenly or either
        #[arg(long, default_value = "set")]
        draw: String,
    },
}

/// All a dream is given.
#[derive(Serialize, Deserialize)]
struct Moment {
    at: u64,
    room: Point,
    played: u64,
    known: Known,
    lasting: Vec<usize>,
    most: Vec<(usize, u8)>,
    settings: String,
    first: Vec<u8>,
    saves: Vec<(u64, Vec<u8>)>,
}

impl Moment {
    fn read(path: &PathBuf) -> Result<Self> {
        let unpacked = zstd::decode_all(File::open(path).with_context(|| format!("{}", path.display()))?)?;
        Ok(postcard::from_bytes(&unpacked)?)
    }
}

fn main() -> Result<()> {
    let Command { game, core, does } = Command::parse();
    let game = Game::read(&game)?;
    let plain = Console::open(&core, &game.rom, None)?;
    match does {
        Does::Cut { run, folder, room, askings } => cut(&plain, &run, &folder, [room[0], room[1]], askings),
        Does::Bytes { cut, bytes } => {
            for (id, state) in Moment::read(&cut)?.saves {
                println!("{id} {:?}", plain.bytes(&state, &bytes));
            }
            Ok(())
        }
        Does::Ask { cuts, first_seed, seeds, threads, about, lend, at_least, knowing, but_supplies, each, draw } => {
            for path in cuts {
                let mut moment = Moment::read(&path)?;
                for lent in &lend {
                    let (byte, value) = lent.split_once('=').context("byte=value")?;
                    let (at, value) = (plain.offset(byte.parse()?), value.parse()?);
                    moment.saves.iter_mut().for_each(|(_, state)| state[at] = if at_least { state[at].max(value) } else { value });
                }
                let mut told = lend.clone();
                let whose = match draw.as_str() {
                    "set" => Draw::BySet,
                    "evenly" => Draw::Evenly,
                    "either" => Draw::Either,
                    _ => anyhow::bail!("draw set, evenly or either"),
                };
                if whose != Draw::BySet {
                    told.push(draw.clone());
                }
                if let Some(other) = &knowing {
                    let Moment { at, known, lasting, most, .. } = Moment::read(other)?;
                    (moment.known, moment.lasting) = (known, lasting);
                    if !but_supplies {
                        moment.most = most;
                    }
                    told.push(format!("knows{}{}", at / 1_000_000, if but_supplies { "butsupplies" } else { "" }));
                }
                let begun = std::iter::once(moment.first.clone()).chain(moment.saves.iter().step_by(moment.saves.len() / 60 + 1).map(|(_, state)| state.clone()));
                let made = pool::Game { core: core.clone(), rom: game.rom.clone(), pieces: Some(translate::made(&core, &game.rom, &begun.collect::<Vec<_>>())?) };
                let rules = serde_json::from_str::<Settings>(&moment.settings)?.rules;
                let pool = Pool::new(&made, threads, &moment.first, [0, 0])?;
                let Moment { at, room, played, known, lasting, most, saves, .. } = moment;
                let asked = Asked { room, played, states: saves.into_iter().map(|(_, state)| state).collect() };
                let (name, lend) = (at / 1_000_000, told);
                let about = about.clone();
                if let Some(mark) = each {
                    let byte = about[0];
                    pool.map((0..asked.states.len()).collect(), move |player, &save| {
                        let learned = Learned { known: &known, lasting: &lasting, most: &most };
                        let odds = of_each(&mut player.console, &rules, learned, &asked, save, (byte, mark), seeds);
                        println!("{}", json!({"moment": name, "save": save, "tries": seeds, "as it is": odds[0], "strong": odds[1]}));
                        Ok(())
                    })?;
                    continue;
                }
                pool.map((first_seed..first_seed + seeds).collect(), move |player, &seed| {
                    let learned = Learned { known: &known, lasting: &lasting, most: &most };
                    let (dream, course) = ask_and_tell(&mut player.console, &rules, learned, &asked, A_PIECE, seed, whose);
                    let about: BTreeMap<usize, _> = about.iter().map(|&byte| {
                        let low = course.rounds.iter().filter(|round| round.low.contains(&byte));
                        let (rounds, strong, won) = low.fold((0, 0, 0), |(n, s, w), round| (n + 1, s + u32::from(round.strong), w + u32::from(round.won)));
                        let alone: Vec<_> = course.rounds.iter().flat_map(|round| round.alone.iter().filter(|(who, _)| *who == byte).map(|(_, named)| (round.strong, *named))).collect();
                        (byte, json!({"falls": course.falling.contains(&byte), "low": rounds, "strong": strong, "won": won, "alone": alone}))
                    }).collect();
                    let sure = course.rounds.iter().map(|round| round.alone.len()).sum::<usize>();
                    println!("{}", json!({"moment": name, "lend": lend, "seed": seed, "frames": dream.frames, "found": dream.found, "falling": course.falling.len(), "rounds": course.rounds.len(), "asked for sure": sure, "about": about}));
                    Ok(())
                })?;
            }
            Ok(())
        }
    }
}

fn cut(console: &Console, run: &Path, folder: &Path, room: Point, askings: usize) -> Result<()> {
    use std::io::Write;
    std::fs::create_dir_all(folder)?;
    let log = Reader::open(run)?;
    let Record::Began { settings, first, .. } = log.record(Id(0))? else { anyhow::bail!("no run") };
    let mut out = std::io::BufWriter::new(File::create(folder.join("played.jsonl"))?);
    let (mut before, mut cuts) = (BTreeMap::new(), 0);
    Told::watched(&log, console, |world, record| {
        if matches!(record, Record::Hoard { .. }) {
            let now: BTreeMap<Point, u64> = world.archive.played.iter().map(|(&room, &played)| (room, played)).collect();
            let changed: Vec<_> = now.iter().filter(|(room, played)| before.get(*room) != Some(*played)).collect();
            writeln!(out, "{}", json!({"at": world.frames, "dreamt": world.dreamt, "played": changed}))?;
            before = now;
        }
        let Record::Dreamt(dreams) = record else { return Ok(()) };
        writeln!(out, "{}", json!({"at": world.frames, "dreams": dreams.iter().map(|dream| (dream.room, dream.played, dream.frames, dream.found.len())).collect::<Vec<_>>()}))?;
        let Some(dream) = dreams.iter().find(|dream| dream.room == room) else { return Ok(()) };
        let mut packer = Packer::new(&first)?;
        let saves = saves_in(world, room).into_iter().map(|id| Ok((id.0, packer.unpack(&log, &log.save(id)?.state)?))).collect::<Result<Vec<_>>>()?;
        let (lasting, most) = lasting_and_most(world);
        anyhow::ensure!(dream.played == world.archive.played[&room], "read otherwise than it was played");
        println!("{} played {} saves {} lasting {lasting:?} most {most:?} the run found {:?}", world.frames, dream.played, saves.len(), dream.found);
        let moment = Moment { at: world.frames, room, played: dream.played, known: world.known.clone(), lasting, most, settings: settings.clone(), first: first.clone(), saves };
        std::fs::write(folder.join(format!("{}.moment", world.frames / 1_000_000)), zstd::encode_all(&postcard::to_stdvec(&moment)?[..], 3)?)?;
        cuts += 1;
        if cuts == askings {
            out.flush()?;
            std::process::exit(0);
        }
        Ok(())
    })?;
    Ok(())
}
