//! A real run of a game (the little one: LOOP_ROM, LOOP_SETTINGS, QUICKNES_CORE), held to its own file.
use std::fs::OpenOptions;
use std::path::PathBuf;
use std::time::Duration;

use explorer_core::console::{A, B, DOWN, LEFT, RIGHT, START, UP};
use explorer_core::dice::Dice;
use explorer_core::log::{Id, Reader, Record};
use explorer_core::play::FRAMES_PER_STEP;
use explorer_core::pool::Game;
use explorer_core::run::{begin, go_on, Limits, Told};

fn game() -> Game {
    let path = |name: &str| PathBuf::from(std::env::var_os(name).unwrap_or_else(|| panic!("{name} isn't set")));
    Game { core: path("QUICKNES_CORE"), rom: path("LOOP_ROM"), pieces: std::env::var_os("LOOP_PIECES").map(PathBuf::from) }
}

fn new_run(name: &str) -> PathBuf {
    run_from(name, None)
}

/// start: the buttons from power-on to where play begins, if not where the settings say.
fn run_from(name: &str, start: Option<Vec<(u16, u32)>>) -> PathBuf {
    let path = std::env::temp_dir().join(format!("{name}-{}.log", std::process::id()));
    let _ = std::fs::remove_file(&path);
    let settings = std::fs::read_to_string(std::env::var_os("LOOP_SETTINGS").expect("LOOP_SETTINGS isn't set")).unwrap();
    let mut settings: serde_json::Value = serde_json::from_str(&settings).unwrap();
    settings["budget"] = 400.into();
    if let Some(start) = start {
        settings["start"] = serde_json::to_value(start).unwrap();
    }
    begin(&path, &settings.to_string(), &game()).unwrap();
    path
}

/// The written win without its ending's credits and its last seconds before them.
fn almost_home() -> Vec<(u16, u32)> {
    let button = |name: &str| match name { "A" => A, "B" => B, "START" => START, "UP" => UP, "DOWN" => DOWN, "LEFT" => LEFT, "RIGHT" => RIGHT, _ => panic!("{name}?") };
    let written = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/../tiny/winning_line.txt")).unwrap();
    let line = written.lines().filter(|line| !line.is_empty() && !line.starts_with('#'));
    let mut presses: Vec<(u16, u32)> = line.map(|line| {
        let mut words: Vec<&str> = line.split(' ').collect();
        let frames = words.pop().unwrap().parse().unwrap();
        (words.into_iter().map(button).sum(), frames)
    }).take_while(|&(_, frames)| frames != 3700).collect();
    presses.truncate(presses.len() - 4);
    presses
}

#[test]
#[ignore = "needs a game"]
fn she_knows_that_she_is_home() {
    let path = run_from("home", Some(almost_home()));
    let world = go_on(&path, &game(), &limits(3_000_000, 4)).unwrap();
    assert!(world.beaten.is_some() && world.frames < 3_000_000);
    std::fs::remove_file(path).unwrap();
}

fn limits(frames: u64, threads: usize) -> Limits {
    Limits { frames, time: Duration::from_secs(600), threads, seed: 5 }
}

#[test]
#[ignore = "needs a game"]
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
#[ignore = "needs a game"]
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
#[ignore = "needs a game"]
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
#[ignore = "needs a game"]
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
