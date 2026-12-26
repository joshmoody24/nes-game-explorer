//! Real runs of our own little game (tiny/), held to their files.
use std::fs::OpenOptions;
use std::path::PathBuf;
use std::time::Duration;

use explorer_core::counts::Tally;
use explorer_core::dice::Dice;
use explorer_core::dreams::Dream;
use explorer_core::game::{buttons, Game, Press};
use explorer_core::log::{Id, Learnt, Packer, Reader, Record};
use explorer_core::play::FRAMES_PER_STEP;
use explorer_core::player::Player;
use explorer_core::pool;
use explorer_core::run::{begin, go_on, Limits, Told};
use explorer_core::starts::{self, Start};
use explorer_core::world::World;

fn game() -> pool::Game {
    let path = |name: &str| PathBuf::from(std::env::var_os(name).expect("run in the flake's shell"));
    pool::Game { core: path("QUICKNES_CORE"), rom: path("TINY_ROM"), pieces: None }
}

fn tiny() -> Game {
    toml::from_str(&std::fs::read_to_string("../games/tiny.toml").unwrap()).unwrap()
}

fn settings() -> String {
    tiny().settings(Some(Player { bytes: vec![771, 772], scrolled: [true, false] }), true, 400).to_string()
}

fn new_run(name: &str) -> PathBuf {
    run_by(name, &settings())
}

fn run_by(name: &str, settings: &str) -> PathBuf {
    let path = std::env::temp_dir().join(format!("{name}-{}.run", std::process::id()));
    let _ = std::fs::remove_file(&path);
    begin(&path, settings, &game(), None).unwrap();
    path
}

/// The written win without its ending's credits and its last seconds before them.
fn almost_home() -> Vec<Press> {
    let written = std::fs::read_to_string("../tiny/winning_line.txt").unwrap();
    let line = written.lines().filter(|line| !line.is_empty() && !line.starts_with('#'));
    let press = |line: &str| {
        let (held, frames) = line.rsplit_once(' ').unwrap_or(("-", line));
        (buttons(&held.replace(' ', "+")).unwrap(), frames.parse().unwrap())
    };
    let mut presses: Vec<Press> = line.map(press).take_while(|&(_, frames)| frames != 3700).collect();
    presses.truncate(presses.len() - 4);
    presses
}

#[test]
fn she_knows_that_she_is_home() {
    let mut settings: serde_json::Value = serde_json::from_str(&settings()).unwrap();
    settings["start"] = serde_json::to_value(almost_home()).unwrap();
    let path = run_by("home", &settings.to_string());
    let world = go_on(&path, &game(), &limits(3_000_000, 4)).unwrap();
    assert!(world.beaten.is_some() && world.frames < 3_000_000);
    std::fs::remove_file(path).unwrap();
}

fn limits(frames: u64, threads: usize) -> Limits {
    Limits { frames, time: Duration::from_secs(600), threads, seed: 5 }
}

#[test]
fn a_run_killed_anywhere_goes_on_as_it_was() {
    let path = new_run("killed");
    let mut dice = Dice::new(&[1]);
    let console = game().console().unwrap();
    for turn in 1..5 {
        let live = go_on(&path, &game(), &limits(turn * 1_200_000, 4)).unwrap();
        let log = Reader::open(&path).unwrap();
        assert_eq!(Told::by(&log, &console).unwrap().world, live);
        assert!(live.archive.len() > 1 && live.archive.len() <= 425);
        // A kill leaves the file's beginning: cut it somewhere in its last tenth.
        let size = std::fs::metadata(&path).unwrap().len();
        let cut = size - dice.below(size / 10);
        OpenOptions::new().write(true).open(&path).unwrap().set_len(cut).unwrap();
        assert!(Told::by(&log, &console).unwrap().whole <= cut);
    }
    std::fs::remove_file(path).unwrap();
}

#[test]
fn a_damaged_file_is_refused() {
    let path = new_run("damaged");
    go_on(&path, &game(), &limits(100_000, 1)).unwrap();
    let mut bytes = std::fs::read(&path).unwrap();
    let middle = bytes.len() / 2;
    bytes[middle] ^= 1;
    std::fs::write(&path, bytes).unwrap();
    assert!(Told::by(&Reader::open(&path).unwrap(), &game().console().unwrap()).is_err());
    std::fs::remove_file(path).unwrap();
}

#[test]
fn a_saves_presses_from_the_start_give_its_memory() {
    let path = new_run("presses");
    let world = go_on(&path, &game(), &limits(3_000_000, 4)).unwrap();
    let log = Reader::open(&path).unwrap();
    let mut console = game().console().unwrap();
    let told = Told::by(&log, &console).unwrap();
    let mut packer = explorer_core::log::Packer::new(&told.first).unwrap();
    let ids: Vec<Id> = world.archive.saves().map(|(id, _)| id).collect();
    for &id in ids.iter().step_by(ids.len() / 60 + 1) {
        let presses = log.presses(id).unwrap();
        assert_eq!(presses.len() as u64, world.archive.get(id).unwrap().visit.length);
        console.load(&told.first).unwrap();
        presses.iter().for_each(|&press| console.hold(told.settings.rules.presses[usize::from(press)], FRAMES_PER_STEP));
        let stored = packer.unpack(&log.save(id).unwrap().state).unwrap();
        assert_eq!(console.whole_memory(&console.now().unwrap()), console.whole_memory(&stored), "save {}", id.0);
    }
    std::fs::remove_file(path).unwrap();
}

#[test]
fn one_thread_and_one_seed_play_the_same() {
    let runs: Vec<Vec<u8>> = ["same-a", "same-b"].into_iter().map(|name| {
        let path = new_run(name);
        go_on(&path, &game(), &limits(1_500_000, 1)).unwrap();
        let bytes = std::fs::read(&path).unwrap();
        assert!(matches!(Reader::open(&path).unwrap().record(Id(0)).unwrap(), Record::Began { .. }));
        std::fs::remove_file(path).unwrap();
        bytes
    }).collect();
    assert!(runs[0] == runs[1]);
}

#[test]
fn a_run_begins_from_the_very_states_of_its_file_and_one_that_fails_leaves_no_run() {
    let mut console = game().console().unwrap();
    tiny().begin(&mut console).unwrap();
    let mut dice = Dice::new(&[1]);
    let later: Vec<Start> = (0..5).map(|k| {
        (0..400).for_each(|_| console.hold(1 << (4 + dice.below(4)), 4));
        Start { name: k.to_string(), state: console.now().unwrap(), position: (k > 1).then_some([256 * k, 0]), held: vec![(0, 4)], length: 1 }
    }).collect();
    let folder = tempfile::tempdir().unwrap();
    let [file, whole, failed] = ["five.starts", "whole.run", "failed.run"].map(|name| folder.path().join(name));

    starts::write(&file, None, &later).unwrap();
    assert_eq!(begin(&whole, &settings(), &game(), Some(&file)).unwrap(), 5);
    let log = Reader::open(&whole).unwrap();
    let mut packer = Packer::new(&log.first().unwrap()).unwrap();
    let (mut begun, mut positions) = (Vec::new(), Vec::new());
    log.replay(|_, record| {
        if let Record::Save(save) = record {
            positions.push(save.position);
            begun.push((packer.unpack(&save.state)?, save.presses.len()));
        }
        Ok(())
    }).unwrap();
    // Of two nobody knows how they lie to each other: no place of one is one of the other's.
    let scrolled = [0, 1].map(|k| console.scroll(&later[k].state));
    assert!([positions[0][1], positions[1][1]] == scrolled.map(|scroll| scroll[1]));
    assert!(positions[1][0] - positions[0][0] > 1_000_000 && positions[2..] == [[512, 0], [768, 0], [1024, 0]]);
    assert!(begun == later.iter().map(|start| (start.state.clone(), 1)).collect::<Vec<_>>());

    starts::write(&file, None, &[later[0].clone(), Start { state: vec![0; 9], ..later[1].clone() }]).unwrap();
    assert!(begin(&failed, &settings(), &game(), Some(&file)).is_err());
    assert!(!failed.exists());
}

/// A run's live saves and what it has learnt, as another begins with them.
fn handed_over(world: &World, log: &Reader) -> (Learnt, Vec<Start>) {
    let mut packer = Packer::new(&log.first().unwrap()).unwrap();
    let World { tally, pickups, evidence, dreams, archive, made, .. } = world.clone();
    let starts = archive.saves().map(|(id, save)| {
        let state = packer.unpack(&log.save(id).unwrap().state).unwrap();
        Start { name: id.0.to_string(), state, position: Some(save.position), held: Vec::new(), length: save.visit.length }
    }).collect();
    let dreams = dreams.into_iter().map(|dream| Dream { played: 0, ..dream }).collect();
    (Learnt { tally, pickups, evidence, dreams, made: made - archive.len() as u64 }, starts)
}

#[test]
fn a_run_begun_from_anothers_saves_knows_what_that_had_learnt_and_goes_on() {
    let (old, new) = (new_run("old"), std::env::temp_dir().join(format!("new-{}.run", std::process::id())));
    let _ = std::fs::remove_file(&new);
    let before = go_on(&old, &game(), &limits(4_000_000, 4)).unwrap();
    let (learnt, starts) = handed_over(&before, &Reader::open(&old).unwrap());
    let file = new.with_extension("starts");
    starts::write(&file, Some(&learnt), &starts).unwrap();
    begin(&new, &settings(), &game(), Some(&file)).unwrap();

    let console = game().console().unwrap();
    let begun = Told::by(&Reader::open(&new).unwrap(), &console).unwrap().world;
    assert!(before.archive.hoard.items().count() > 0);
    assert_eq!(begun.archive.hoard, before.worth_holding(&before.evidence));
    assert_eq!((&begun.tally, &begun.pickups, &begun.bosses, begun.frames), (&before.tally, &before.pickups, &before.bosses, 0));
    assert!(learnt.made < begun.made && begun.made <= before.made); // a given save that another makes unnecessary isn't counted again
    // Where each stands is asked of the new run: a boss named since the old one kept it can have made its place another.
    let (hoard, mut given) = (&begun.archive.hoard, 0);
    Reader::open(&new).unwrap().replay(|id, record| {
        if let Record::Save(save) = record {
            given += 1;
            assert!(begun.archive.visits(&save.place).iter().any(|visit| hoard.has_every_item_of(&visit.held, &save.held)), "{} left nobody with its items", id.0);
        }
        Ok(())
    }).unwrap();
    assert_eq!(given, starts.len());

    let live = go_on(&new, &game(), &limits(2_500_000, 4)).unwrap();
    assert!(live.tally != begun.tally && live.made > begun.made);
    assert_eq!(Told::by(&Reader::open(&new).unwrap(), &console).unwrap().world, live);

    let short = Learnt { tally: Tally::new(vec![0; 5]), ..learnt };
    starts::write(&file, Some(&short), &starts).unwrap();
    std::fs::remove_file(&new).unwrap();
    assert!(begin(&new, &settings(), &game(), Some(&file)).is_err() && !new.exists());
    [old, file].into_iter().for_each(|path| std::fs::remove_file(path).unwrap());
}
