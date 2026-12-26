//! Real runs of our own little game (tiny/), held to their files.
use std::collections::{BTreeSet, HashSet};
use std::fs::OpenOptions;
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use explorer_core::console::{Console, DOWN, START, UP};
use explorer_core::counts::{Hoard, Kind};
use explorer_core::dice::Dice;
use explorer_core::dreams::{ask, bosses, least_dreamt, Asked, Dream, Known, Learned, A_PIECE};
use explorer_core::game::{buttons, Game, Press};
use explorer_core::log::{Began, Id, Log, Packer, Reader, Record};
use explorer_core::place::Point;
use explorer_core::play::{self, explore, outlived, Experience, FRAMES_PER_STEP};
use explorer_core::player::Player;
use explorer_core::pool;
use explorer_core::run::{begin, go_on, Limits, Settings, Told};
use explorer_core::show;
use explorer_core::sign::Sign;
use explorer_core::starts::{self, Start};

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

/// Askings of the first boss's room, that many saves of his killers beside those that have no shots left for him.
fn dreams_of_the_first_boss(killers: usize) -> Vec<Dream> {
    const ROOM: usize = 770;
    const ENERGY: usize = 774;
    const AMMO: usize = 775;
    const DEAD: usize = 778;
    let mut console = game().console().unwrap();
    let told: Settings = serde_json::from_str(&settings()).unwrap();
    let mut dice = Dice::new(&[1]);
    let (mut known, mut fighting) = (Known::default(), Vec::new());
    for (buttons, frames) in almost_home() {
        console.hold(buttons, frames);
        let state = console.now().unwrap();
        if console.byte(&state, DEAD) != 0 {
            break;
        }
        known.see(&console.whole_memory(&state));
        if console.byte(&state, ROOM) == 1 && console.byte(&state, HEALTH) == 5 {
            fighting.push(poked(&console, &state, &[(AMMO, 0)]));
        }
        for _ in 0..3 {
            told.rules.even_odds(&mut dice, 200).iter().for_each(|&press| console.hold(told.rules.presses[usize::from(press)], FRAMES_PER_STEP));
            let after = console.now().unwrap();
            if console.byte(&after, DEAD) == 0 {
                known.see(&console.whole_memory(&after));
            }
        }
        console.load(&state).unwrap();
    }
    assert!(!fighting.is_empty() && fighting.iter().all(|state| console.byte(state, ENERGY) > 0));
    let mut states: Vec<Vec<u8>> = (0..killers).map(|k| poked(&console, &fighting[k % fighting.len()], &[(DEAD, 1), (HEALTH, 0)])).collect();
    states.iter().for_each(|state| known.see(&console.whole_memory(state)));
    states.extend(fighting);
    let (known, lasting, most, rules) = (&known, &[DEAD], &[(AMMO, 12)], &told.rules);
    std::thread::scope(|scope| {
        let askings: Vec<_> = (0..4).map(|seed| {
            let asked = Asked { room: [1, 0], states: states.clone() };
            scope.spawn(move || ask(&mut game().console().unwrap(), rules, Learned { known, lasting, most }, &asked, A_PIECE, seed))
        }).collect();
        askings.into_iter().map(|asking| asking.join().unwrap()).collect()
    })
}

const HEALTH: usize = 785; // the byte of tiny/ that holds whoever is in the room

fn poked(console: &Console, state: &[u8], values: &[(usize, u8)]) -> Vec<u8> {
    let mut poked = state.to_vec();
    values.iter().for_each(|&(byte, value)| poked[console.offset(byte)] = value);
    poked
}

#[test]
fn a_boss_out_of_reach_is_named_and_no_other_byte_that_falls() {
    for (killers, least) in [(0, 3), (300, 1)] {
        let dreams = dreams_of_the_first_boss(killers);
        assert!(dreams.iter().all(|dream| dream.frames <= A_PIECE));
        let named: Vec<usize> = dreams.iter().flat_map(|dream| &dream.found).map(|found| found.byte).collect();
        assert!(named.len() >= least && named.iter().all(|&byte| byte == HEALTH), "{killers} killers: {named:?}");
        assert!(bosses(&dreams).iter().map(|boss| (boss.room, boss.health)).eq([([1, 0], HEALTH)]));
    }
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
fn a_tries_record_tells_every_room_it_came_to_and_what_it_held() {
    let path = new_run("came");
    let world = go_on(&path, &game(), &limits(3_000_000, 4)).unwrap();
    let (log, console) = (Reader::open(&path).unwrap(), game().console().unwrap());
    let mut packer = Packer::new(&log.began().unwrap().first).unwrap();
    let mut hoard = Hoard::default();
    let (mut rooms, mut found) = (Vec::new(), Vec::new());
    let (mut told_levels, mut not_kept) = (0, 0);
    log.replay(|_, record| {
        match record {
            Record::Save(save) => found.push(save),
            Record::Hoard { hoard: learned, held, .. } => if held.is_some() { hoard = learned },
            Record::Tried(tried) => {
                rooms.extend(tried.new_rooms);
                let came: Vec<Point> = tried.came.iter().map(|arrival| rooms[arrival.room as usize]).collect();
                assert_eq!(came.iter().collect::<HashSet<_>>().len(), came.len(), "each room once");
                assert!(tried.came.iter().all(|arrival| arrival.levels.len() == hoard.of(Kind::Proven).count()));
                let start = log.save(tried.start)?;
                assert_eq!(Some(came[0]), start.place.room());
                let memory = console.whole_memory(&packer.unpack(&log, &start.state)?);
                assert_eq!(tried.came[0].levels, hoard.levels(&hoard.held(&memory)));
                told_levels += tried.came[0].levels.len();
                let kept: Vec<Point> = found.drain(..).filter(|save| save.parent == tried.start).filter_map(|save| save.place.room()).collect();
                assert!(tried.died || kept.iter().all(|room| came.contains(room)));
                not_kept += came[1..].iter().filter(|room| !kept.contains(room)).count();
            }
            _ => {}
        }
        Ok(())
    }).unwrap();
    assert!(told_levels > 0 && not_kept > 0);
    assert_eq!(world.rooms, rooms.iter().copied().zip(0..).collect());
    assert_eq!(world.rooms.len(), rooms.len(), "no room has two numbers");
    std::fs::remove_file(path).unwrap();
}

#[test]
fn a_try_comes_to_no_room_once_the_game_is_over() {
    let mut console = game().console().unwrap();
    let Settings { mut rules, start, .. } = serde_json::from_str(&settings()).unwrap();
    start.iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
    let (state, position) = (console.now().unwrap(), [0, 0]);
    let place = rules.whereabouts.place(position, console.scroll(&state), &console.whole_memory(&state), &[]);
    let start = play::Start { place, position, style: None, length: 0, state };
    let mut most_rooms = |game_over| {
        rules.game_over = game_over;
        let mut experience = Experience::new(&console);
        (0..20).map(|seed| {
            explore(&mut console, &rules, |_| Vec::new(), &mut experience, &play::Learned::default(), &start, &mut Dice::new(&[seed])).unwrap().came.len()
        }).max()
    };
    assert!(most_rooms(Sign::never()) > Some(1));
    assert_eq!(most_rooms(Sign::always()), Some(1), "only its start's");
}

#[test]
fn what_the_threads_were_given_is_free_once_all_have_told() {
    let first = game().console().unwrap().now().unwrap();
    let (threads, held) = (pool::Pool::new(&game(), 4, &first, [1, 0]).unwrap(), Arc::new(()));
    for _ in 0..10_000 {
        let given = held.clone();
        threads.each(move |_| Ok(Arc::strong_count(&given))).unwrap();
        assert_eq!(Arc::strong_count(&held), 1);
    }
}

#[test]
fn a_run_dreams_each_time_it_learns_as_much_as_its_share_allows() {
    let path = new_run("dreams");
    let last = go_on(&path, &game(), &limits(3_000_000, 4)).unwrap();
    let (log, console) = (Reader::open(&path).unwrap(), game().console().unwrap());
    let mut records = Vec::new();
    log.replay(|id, record| { records.push((id, record)); Ok(()) }).unwrap();
    let whole = std::fs::read(&path).unwrap();
    let up_to = |end: Id| {
        std::fs::write(&path, &whole[..end.0 as usize]).unwrap();
        Told::by(&Reader::open(&path).unwrap(), &console).unwrap().world
    };
    let learned = |k: usize| matches!(records[k].1, Record::Hoard { .. });
    let mut held_back = 0;
    for k in (1..records.len()).filter(|&k| learned(k - 1)) {
        let world = up_to(records[k].0);
        let asked: Vec<Point> = if let Record::Dreamt(dreams) = &records[k].1 { dreams.iter().map(|dream| dream.room).collect() } else { Vec::new() };
        let rooms: BTreeSet<Point> = world.archive.saves().filter_map(|(_, save)| save.place.room()).collect();
        let next = least_dreamt(rooms.into_iter().collect(), &world.dreams, &world.archive.played);
        assert!(next.starts_with(&asked));
        // A frame dreamt for two played
        let paid = |pieces: usize| 2 * (world.dreamt + pieces as u64 * A_PIECE) <= world.frames - world.dreamt;
        assert!(asked.is_empty() || paid(asked.len()), "it dreams too much");
        assert!(asked.len() == next.len() || !paid(asked.len() + 1), "it dreams too little");
        held_back += next.len() - asked.len();
    }
    assert!(!last.dreams.is_empty() && held_back > 0);
    std::fs::remove_file(path).unwrap();
}

#[test]
fn show_tells_the_most_of_a_byte_who_has_it_and_the_shortest_way_there() {
    let path = new_run("show");
    let world = go_on(&path, &game(), &limits(1_500_000, 4)).unwrap();
    let (log, console) = (Reader::open(&path).unwrap(), game().console().unwrap());
    let mut packer = Packer::new(&log.began().unwrap().first).unwrap();
    let live: Vec<(u64, Id, Vec<u8>)> = world.archive.saves().map(|(id, save)| {
        (save.visit.length, id, console.whole_memory(&packer.unpack(&log, &log.save(id).unwrap().state).unwrap()))
    }).collect();
    let values = |byte: usize| live.iter().map(move |(_, _, memory)| memory[byte]);
    let byte = (0..2048).find(|&byte| {
        let most = values(byte).max().unwrap();
        let with = values(byte).filter(|&value| value == most).count();
        most > 0 && with > 1 && with < live.len() && values(byte).next() != Some(most)
    }).unwrap();
    let most = values(byte).max().unwrap();
    let with: Vec<(u64, u64)> = live.iter().filter(|(_, _, memory)| memory[byte] == most).map(|(length, id, _)| (*length, id.0)).collect();
    let shortest = with.iter().min().unwrap().1;

    let game = Game {
        has: [("it".into(), Sign::Byte(byte, most, 255)), ("nothing".into(), Sign::never())].into(),
        most: [("of it".into(), byte)].into(),
        ..tiny()
    };
    let mut out = Vec::new();
    show::write(&mut out, &log, &console, &game).unwrap();
    let told = String::from_utf8(out).unwrap();
    for line in [format!("live saves: {}", live.len()), format!("saves with it: {}  (save {shortest})", with.len()), "saves with nothing: 0".into(), format!("most of it: {most}  (save {shortest})")] {
        assert!(told.lines().any(|told| told == line), "{line} is not in\n{told}");
    }
    std::fs::remove_file(path).unwrap();
}

#[test]
fn a_run_with_a_setting_this_program_doesnt_know_is_refused_and_left_as_it_is() {
    let known = new_run("known-settings");
    let began = Reader::open(&known).unwrap().began().unwrap();
    for place in ["", "/rules", "/rules/patience", "/rules/whereabouts"] {
        let mut settings: serde_json::Value = serde_json::from_str(&began.settings).unwrap();
        settings.pointer_mut(place).unwrap()["of a later program"] = true.into();
        let path = known.with_extension("unknown");
        let (mut log, ()) = Log::open(&path, |_| Ok((0, ()))).unwrap();
        log.append(&Record::Began(Began { settings: settings.to_string(), ..began.clone() })).unwrap();
        log.flush().unwrap();
        drop(log);
        let was = std::fs::read(&path).unwrap();
        let Err(refused) = go_on(&path, &game(), &limits(100_000, 1)) else { panic!("{place}: gone on with") };
        assert!(format!("{refused:#}").contains("of a later program"), "{refused:#}");
        assert!(std::fs::read(&path).unwrap() == was);
        std::fs::remove_file(path).unwrap();
    }
    std::fs::remove_file(known).unwrap();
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
fn a_milestone_counts_when_it_lasts_and_she_lives() {
    let mut console = game().console().unwrap();
    almost_home().into_iter().take(12).for_each(|(buttons, frames)| console.hold(buttons, frames));
    let state = console.now().unwrap();
    let now = console.whole_memory(&state);
    console.hold(0, 180);
    let later = console.whole_memory(&console.now().unwrap());
    let holds = |k: usize| Sign::Byte(k, now[k], 255);
    let of = |last: bool| (0..2048).find(|&k| (now[k] == later[k]) == last && now[k] != 0).unwrap();
    let (lasting, passing) = (("lasting".to_string(), holds(of(true))), ("passing".to_string(), holds(of(false))));
    let mut told: Settings = serde_json::from_str(&settings()).unwrap();
    let mut reached = |alive, game_over| {
        (told.rules.alive, told.rules.game_over) = (alive, game_over);
        outlived(&mut console, &told.rules, &state, &[&lasting, &passing]).unwrap()
    };
    assert_eq!(reached(Sign::always(), Sign::never()), ["lasting"]);
    assert!(reached(Sign::never(), Sign::never()).is_empty(), "she is dead");
    assert!(reached(Sign::always(), Sign::always()).is_empty(), "the game is over");
}

#[test]
fn a_kill_is_told_though_the_try_that_made_it_ended_in_her_death() {
    // A run can hold a milestone no try has told of, as here from its first moment.
    let mut settings: serde_json::Value = serde_json::from_str(&settings()).unwrap();
    settings["rules"]["milestones"] = serde_json::json!([["always so", {"all": []}], ["never so", {"any": []}]]);
    let world = go_on(&run_by("milestones", &settings.to_string()), &game(), &limits(100_000, 4)).unwrap();
    assert_eq!(world.reached.keys().collect::<Vec<_>>(), ["always so"]);
}

#[test]
fn a_new_run_leaves_one_alone_that_was_begun_as_it() {
    let path = new_run("begun");
    let moved = path.with_extension("moved");
    // What a kill at the very end of begin leaves behind.
    std::fs::hard_link(&path, path.with_extension("begun")).unwrap();
    std::fs::rename(&path, &moved).unwrap();
    let was = std::fs::read(&moved).unwrap();
    begin(&path, &settings(), &game(), None).unwrap();
    assert_eq!(std::fs::read(&moved).unwrap(), was);
    assert!(begin(&path, &settings(), &game(), None).is_err(), "a run is there already");
    [path, moved].iter().for_each(|file| std::fs::remove_file(file).unwrap());
}

#[test]
fn a_saves_presses_from_the_start_give_its_memory() {
    let path = new_run("presses");
    let world = go_on(&path, &game(), &limits(3_000_000, 4)).unwrap();
    let log = Reader::open(&path).unwrap();
    let mut console = game().console().unwrap();
    let told = Told::by(&log, &console).unwrap();
    let mut packer = Packer::new(&told.first).unwrap();
    let ids: Vec<Id> = world.archive.saves().map(|(id, _)| id).collect();
    for &id in ids.iter().step_by(ids.len() / 60 + 1) {
        let presses = log.presses(id).unwrap();
        assert_eq!(presses.len() as u64, world.archive.get(id).unwrap().visit.length);
        console.load(&told.first).unwrap();
        presses.iter().for_each(|&press| console.hold(told.settings.rules.presses[usize::from(press)], FRAMES_PER_STEP));
        let stored = packer.unpack(&log, &log.save(id).unwrap().state).unwrap();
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
        assert!(matches!(Reader::open(&path).unwrap().record(Id(0)).unwrap(), Record::Began(_)));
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
        (0..50).for_each(|_| console.hold(1 << (4 + dice.below(4)), 4));
        Start { name: k.to_string(), state: console.now().unwrap(), position: (k > 0).then_some([256 * k, 0]), held: vec![(0, 4)] }
    }).collect();
    let folder = tempfile::tempdir().unwrap();
    let [file, whole, failed] = ["five.starts", "whole.run", "failed.run"].map(|name| folder.path().join(name));

    starts::write(&file, &later).unwrap();
    assert_eq!(begin(&whole, &settings(), &game(), Some(&file)).unwrap(), 5);
    let log = Reader::open(&whole).unwrap();
    let mut packer = Packer::new(&log.began().unwrap().first).unwrap();
    let mut begun = Vec::new();
    log.replay(|_, record| {
        if let Record::Save(save) = record {
            begun.push((packer.unpack(&log, &save.state)?, save.presses.len()));
        }
        Ok(())
    }).unwrap();
    assert!(begun == later.iter().map(|start| (start.state.clone(), 1)).collect::<Vec<_>>());

    starts::write(&file, &[later[0].clone(), Start { state: vec![0; 9], ..later[1].clone() }]).unwrap();
    assert!(begin(&failed, &settings(), &game(), Some(&file)).is_err());
    assert!(!failed.exists());
}

#[test]
fn a_file_that_cannot_grow_keeps_what_is_whole() {
    let folder = tempfile::tempdir().unwrap();
    let path = folder.path().join("full.run");
    // A limit on a file's size stands in for a full disk: the write that crosses it is done in part, as there.
    let game_file = std::fs::canonicalize("../games/tiny.toml").unwrap();
    let play = format!(
        "'{0}' translate '{1}' && ulimit -f 3000 && trap '' XFSZ && exec '{0}' play '{1}' '{2}' --threads 4 --frames 40000000",
        env!("CARGO_BIN_EXE_explorer"), game_file.display(), path.display()
    );
    let rom = folder.path().join("roms/tiny.nes");
    std::fs::create_dir(folder.path().join("roms")).unwrap();
    std::fs::copy(std::env::var_os("TINY_ROM").unwrap(), rom).unwrap();
    let done = std::process::Command::new("bash").arg("-c").arg(play).env("EXPLORER_HOME", folder.path()).current_dir(folder.path()).output().unwrap();
    assert!(!done.status.success() && String::from_utf8_lossy(&done.stderr).contains("can't be written"), "{done:?}");
    let size = std::fs::metadata(&path).unwrap().len();
    assert!(size > 2_000_000);
    assert_eq!(Told::by(&Reader::open(&path).unwrap(), &game().console().unwrap()).unwrap().whole, size);
}
