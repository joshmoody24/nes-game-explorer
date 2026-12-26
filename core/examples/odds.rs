//! A throwaway probe: do energy and missiles change how far a save gets?
//!   odds count <core> <game> <starts>                                     a line for each start: what it holds and where it stands
//!   odds play <core> <game> <starts> <list> <walks> <tries> <threads> <seed>   every walk from the starts the list names
//! A line of the list: <pair> <arm> <start's number> <three bytes to lend: $106 $107 missiles, or - - ->. Walks of a pair share their dice.
use std::collections::BTreeMap;
use std::fmt::Write as _;
use std::io::Write as _;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use anyhow::{bail, Context, Result};
use explorer_core::console::Console;
use explorer_core::dice::Dice;
use explorer_core::game::Game;
use explorer_core::place::{Place, Point};
use explorer_core::play::{self, Seen};
use explorer_core::pool::{self, Pool};
use explorer_core::run::Settings;
use explorer_core::{player, starts, translate};

const SUPPLIES: [usize; 3] = [0x106, 0x107, 0x1079];
const ITEMS: [usize; 5] = [0x1078, 0x1077, 0x107a, 0x107b, 0x107c]; // gear, tanks, room for missiles, two bosses
const MODE: usize = 0x1e;
const AREA: usize = 0x74;

/// Ones in the high half of $106, tens and tanks in the halves of $107.
fn energy(memory: &[u8]) -> u32 {
    u32::from(memory[0x106] >> 4) + 10 * u32::from(memory[0x107] & 15) + 100 * u32::from(memory[0x107] >> 4)
}

fn settings(game: &Game, core: &Path) -> Result<Settings> {
    let mut console = Console::open(core, &game.rom, None)?;
    let begun = game.begin(&mut console)?;
    let found = player::find(&mut console, &begun, [game.across, game.up_and_down], &mut Dice::new(&[0]))?;
    eprintln!("player at {:?}, scrolled {:?}", found.bytes, found.scrolled);
    Ok(serde_json::from_str(&game.settings(Some(found), false, 1).to_string())?)
}

fn count(core: &Path, game: &Game, file: &Path) -> Result<()> {
    let (rules, console) = (settings(game, core)?.rules, Console::open(core, &game.rom, None)?);
    let mut out = std::io::BufWriter::new(std::io::stdout().lock());
    for (k, start) in starts::read(file)?.1.enumerate() {
        let start = start?;
        let Some(position) = start.position else { continue };
        let memory = console.whole_memory(&start.state);
        let Place::Scroll { room, cell, .. } = rules.whereabouts.place(position, console.scroll(&start.state), &memory, &[]) else { continue };
        let items: String = ITEMS.iter().map(|&byte| format!("{:02x}", memory[byte])).collect();
        writeln!(out, "{k} {} {} {} {} {items} {} {} {} {:x} {} {} {} {}", room[0], room[1], cell[0], cell[1], energy(&memory), memory[0x1079], start.length, memory[AREA], memory[MODE],
            memory[SUPPLIES[0]], memory[SUPPLIES[1]], memory[SUPPLIES[2]])?;
    }
    Ok(out.flush()?)
}

struct Walk {
    pair: i64,
    arm: String,
    number: i64,
    start: Arc<(Vec<u8>, Point)>,
}

/// A line: pair, arm, number, frames | then what was seen, each with its frame, energy and missiles: r a room entered, D death, t a try's end,
/// e and m more energy or missiles than ever since the start or the last death, E and M the same in the room she began in.
fn told(player: &mut pool::Player, rules: &play::Rules, walk: &Walk, tries: usize, seed: i64) -> Result<String> {
    let (state, position) = &*walk.start;
    let start = play::Start { place: Place::Beaten, position: *position, style: None, length: 0, state: state.clone() };
    let mut dice = Dice::new(&[seed, walk.pair, walk.number]);
    let memory = player.console.whole_memory(state);
    let begun = [energy(&memory), u32::from(memory[0x1079])];
    let (mut line, mut at, mut home) = (String::new(), None, None);
    let mut most = [begun, begun]; // anywhere, at home
    let mut now = begun;
    let frames = play::walk(&mut player.console, rules, &mut player.experience, &start, tries, &mut dice, |frame, seen| match seen {
        Seen::Died => {
            write!(line, " D{frame}").unwrap();
            (most, at) = ([[0; 2]; 2], None);
        }
        Seen::TryOver => write!(line, " t{frame},{},{}", now[0], now[1]).unwrap(),
        Seen::Step { room, memory } => {
            now = [energy(memory), u32::from(memory[0x1079])];
            if room.is_some() && room != at {
                at = room;
                home = home.or(room);
                let [x, y] = room.unwrap();
                write!(line, " r{frame},{},{},{x},{y},{:x}", now[0], now[1], memory[AREA]).unwrap();
            }
            for (most, names, here) in most.iter_mut().zip([["e", "m"], ["E", "M"]]).zip([true, at == home]).map(|((most, names), here)| (most, names, here)) {
                for k in (0..2).filter(|_| here) {
                    if now[k] > most[k] {
                        most[k] = now[k];
                        write!(line, " {}{frame},{}", names[k], now[k]).unwrap();
                    }
                }
            }
        }
    })?;
    Ok(format!("{} {} {} {frames} |{line}", walk.pair, walk.arm, walk.number))
}

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let (core, file) = (PathBuf::from(&args[1]), PathBuf::from(&args[3]));
    let game = Game::read(Path::new(&args[2]))?;
    match args[0].as_str() {
        "count" => count(&core, &game, &file),
        "play" => {
            let [walks, tries, threads, seed] = [5, 6, 7, 8].map(|k| args[k].parse::<i64>().expect("a number"));
            let list = std::fs::read_to_string(&args[4])?;
            let mut wanted: BTreeMap<usize, Vec<(i64, String, Vec<Option<u8>>)>> = BTreeMap::new();
            for line in list.lines() {
                let words: Vec<&str> = line.split_whitespace().collect();
                wanted.entry(words[2].parse()?).or_default().push((words[0].parse()?, words[1].into(), words[3..6].iter().map(|word| word.parse().ok()).collect()));
            }
            let console = Console::open(&core, &game.rom, None)?;
            let (mut all, mut states) = (Vec::new(), Vec::new());
            for (k, start) in starts::read(&file)?.1.enumerate() {
                let start = start?;
                for (pair, arm, lent) in wanted.remove(&k).unwrap_or_default() {
                    let mut state = start.state.clone();
                    for (byte, value) in SUPPLIES.iter().zip(lent) {
                        value.into_iter().for_each(|value| state[console.offset(*byte)] = value);
                    }
                    states.push(state.clone());
                    let start = Arc::new((state, start.position.context("nobody knows where it stands")?));
                    all.extend((0..walks).map(|number| Walk { pair, arm: arm.clone(), number, start: start.clone() }));
                }
                if wanted.is_empty() { break }
            }
            anyhow::ensure!(wanted.is_empty(), "starts not in the file: {wanted:?}");
            let settings = settings(&game, &core)?;
            let mut moments = vec![game.begin(&mut Console::open(&core, &game.rom, None)?)?];
            moments.extend(states.into_iter().step_by(all.len() / walks as usize / 64 + 1));
            let made = pool::Game { core: core.clone(), rom: game.rom.clone(), pieces: Some(translate::made(&core, &game.rom, &moments)?) };
            let pool = Pool::new(&made, threads as usize, &moments[0], [seed, 0])?;
            Dice::new(&[seed]).shuffle(&mut all); // what a thread's looks have told it favours no arm
            let (rules, began, walks) = (settings.rules, std::time::Instant::now(), all.len());
            let lines = pool.map(all, move |player, walk| told(player, &rules, walk, tries as usize, seed))?;
            let frames: u64 = lines.iter().map(|line| line.split(' ').nth(3).unwrap().parse::<u64>().unwrap()).sum();
            eprintln!("{walks} walks, {frames} frames, {:.0} s", began.elapsed().as_secs_f64());
            let mut out = std::io::BufWriter::new(std::io::stdout().lock());
            lines.iter().try_for_each(|line| writeln!(out, "{line}"))?;
            Ok(out.flush()?)
        }
        other => bail!("{other}?"),
    }
}
