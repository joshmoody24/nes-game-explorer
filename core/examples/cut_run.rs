//! cut_run <run> <folder> <x,y=askings>..: at each of so many askings of these rooms, all a dream is given, all there is to lend, and where the saves
//! came in: the last save of their line in another room, and the buttons from there. Reads the run, never writes to it; ends before it has written 95 MB.
use anyhow::{Context, Result};
use explorer_core::{console::Console, counts::Kind, dice::Dice, dreams::{bosses, Known}, game::Game, log::{Id, Packer, Reader, Record}, place::Point, run::{lasting_and_most, saves_in, Settings, Told}};
use serde::Serialize;
use std::{collections::HashMap, path::PathBuf};

const MOST_WRITTEN: usize = 95_000_000;
const MOST_SAVES: usize = 2000;

#[derive(Serialize)]
struct Moment { at: u64, room: Point, played: u64, known: Known, lasting: Vec<usize>, most: Vec<(usize, u8)>, settings: String, first: Vec<u8>, saves: Vec<(u64, Vec<u8>)>, more: Option<More>, doors: Doors }
/// things: of each entry of the hoard its byte, mask, kind (0 item, 1 unsure, 2 supply, 3 proven), the bits any save holds, the most
#[derive(Serialize)]
struct More { things: Vec<(usize, u8, u8, u8, u8)>, deaths: Vec<(Point, usize, Vec<(usize, u8, u8)>)> }
/// before: the state outside, its position and the buttons that lead in. of: each save's, None if its line began in the room
#[derive(Serialize)]
struct Doors { before: Vec<(Vec<u8>, Point, Vec<u16>)>, of: Vec<Option<usize>> }

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mut left: HashMap<Point, usize> = args[2..].iter().map(|text| {
        let (room, askings) = text.split_once('=').expect("x,y=askings");
        let (x, y) = room.split_once(',').expect("x,y");
        ([x.parse().unwrap(), y.parse().unwrap()], askings.parse().unwrap())
    }).collect();
    let (run, folder) = (PathBuf::from(&args[0]), PathBuf::from(&args[1]));
    let game = Game::read(&PathBuf::from("games/metroid.toml"))?;
    let console = &Console::open(&PathBuf::from(std::env::var("QUICKNES_CORE")?), &game.rom, None)?;
    std::fs::create_dir_all(&folder)?;
    let log = Reader::open(&run)?;
    let Record::Began { settings, first, .. } = log.record(Id(0))? else { anyhow::bail!("no run") };
    let presses = serde_json::from_str::<Settings>(&settings)?.rules.presses;
    let (mut written, mut dice, mut came_in) = (0, Dice::new(&[7]), HashMap::<(Point, Id), Option<Id>>::new());
    Told::watched(&log, console, |world, record| {
        let Record::Dreamt(dreams) = record else { return Ok(()) };
        for dream in dreams {
            let room = dream.room;
            let Some(askings) = left.get_mut(&room).filter(|askings| **askings > 0) else { continue };
            *askings -= 1;
            let mut ids = saves_in(world, room);
            let all = ids.len();
            dice.shuffle(&mut ids);
            ids.truncate(MOST_SAVES);
            let mut packer = Packer::new(&first)?;
            let (mut numbers, mut before, mut of) = (HashMap::new(), Vec::new(), Vec::new());
            for &id in &ids {
                // The first of the line that stood in the room for good: its parent stood outside
                let (mut at, mut walked) = (id, Vec::new());
                let entered = loop {
                    if let Some(known) = came_in.get(&(room, at)) { break *known }
                    walked.push(at);
                    let parent = log.save(at)?.parent;
                    if parent == Id(0) { break None }
                    if log.save(parent)?.place.room() != Some(room) { break Some(at) }
                    at = parent;
                };
                walked.into_iter().for_each(|save| { came_in.insert((room, save), entered); });
                of.push(match entered {
                    None => None,
                    Some(entered) => Some(match numbers.get(&entered) {
                        Some(&number) => number,
                        None => {
                            let save = log.save(entered)?;
                            let outside = log.save(save.parent)?;
                            before.push((packer.unpack(&log, &outside.state)?, outside.position, save.presses.iter().map(|&press| presses[usize::from(press)]).collect()));
                            numbers.insert(entered, before.len() - 1);
                            before.len() - 1
                        }
                    }),
                });
            }
            let saves = ids.iter().map(|&id| Ok((id.0, packer.unpack(&log, &log.save(id)?.state)?))).collect::<Result<Vec<_>>>()?;
            let (lasting, most) = lasting_and_most(world);
            let hoard = &world.archive.hoard.0;
            let mut held = vec![(0u8, 0u8); hoard.len()];
            for (_, save) in world.archive.saves() { for (all, &its) in held.iter_mut().zip(&save.visit.held) { *all = (all.0 | its, all.1.max(its)); } }
            let kind = |kind| match kind { Kind::Item => 0, Kind::Unsure => 1, Kind::Supply => 2, Kind::Proven => 3 };
            let things: Vec<_> = hoard.iter().zip(&held).map(|(entry, &(bits, most))| (entry.byte as usize, entry.mask, kind(entry.kind), bits, most)).collect();
            let deaths: Vec<_> = bosses(&world.dreams).into_iter().map(|boss| (boss.room, boss.health, boss.death)).collect();
            let with = |byte: usize| saves.iter().filter(|(_, state)| console.byte(state, byte) & 131 != 0).count();
            let told = format!("{} {room:?} played {} saves {all}, kept {}, of them {} with 4219, {} with 4220; {} ways in for {} of them; named {:?}, known deaths here {:?}", world.frames, dream.played, saves.len(),
                with(4219), with(4220), before.len(), of.iter().flatten().count(), dream.found.iter().map(|found| found.byte).collect::<Vec<_>>(), deaths.iter().filter(|death| death.0 == room).map(|death| death.1).collect::<Vec<_>>());
            let moment = Moment { at: world.frames, room, played: dream.played, known: world.known.clone(), lasting, most, settings: settings.clone(), first: first.clone(), saves, more: Some(More { things, deaths }), doors: Doors { before, of } };
            let packed = zstd::encode_all(&postcard::to_stdvec(&moment)?[..], 9)?;
            written += packed.len();
            anyhow::ensure!(written <= MOST_WRITTEN, "enough written");
            std::fs::write(folder.join(format!("r2-{}-{}-{}.moment", room[0], room[1], world.frames / 1_000_000)), &packed)?;
            println!("{told}; {} bytes", packed.len());
        }
        if left.values().all(|&askings| askings == 0) { println!("all asked for, {written} bytes"); std::process::exit(0); }
        Ok(())
    }).context("reading")?;
    println!("the run ended, {written} bytes");
    Ok(())
}
