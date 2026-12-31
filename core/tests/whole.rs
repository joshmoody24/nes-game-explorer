//! Real runs of our own little game (tiny/), held to their files.
use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::sync::Arc;
use std::time::Duration;

use rustc_hash::FxHashSet;
use serde::{Deserialize, Serialize};

use explorer_core::archive::Save;
use explorer_core::clip::{film, from_switching_on, Way};
use explorer_core::console::{Console, Press, A, B, DOWN, FRAMES_A_SECOND, LEFT, RIGHT, START, SWITCHES, TURBO, UP};
use explorer_core::counts::{Entry as Listing, Hoard, Kind, Tally};
use explorer_core::diary::{self, Diary, Entry};
use explorer_core::dice::Dice;
use explorer_core::dreams::{ask, pushed, names, to_ask, Asked, Pushed, Dream, Learned, Leaves, Mark, Move, Origin};
use explorer_core::file::{self, Stored};
use explorer_core::game::{buttons as buttons_of, enter, PRESSES};
use explorer_core::goals::unsure;
use explorer_core::lend::{takes, End, Thing};
use explorer_core::lines::{Id, Leg, Lines};
use explorer_core::listening::{beaten_at_end, listens, start_leads_on, WaitsEnd};
use explorer_core::packed::{Packed, Packer};
use explorer_core::place::{Camera, Place, Point, SCREEN};
use explorer_core::play::{even_odds, explore, Learned as Listed, Start as From, FRAMES_PER_STEP};
use explorer_core::player::{find, Whereabouts};
use explorer_core::pool;
use explorer_core::run::{self, begin, begin_at, go_on, read, Limits};
use explorer_core::show::{self, Names};
use explorer_core::supplies;
use explorer_core::world::World;

// Where tiny/ keeps them
const ROOM: usize = 770; // four across
const X: usize = 771;
const ENERGY: usize = 774;
const BOOTS: usize = 777;
const HEALTH: usize = 785; // of whoever is in the room
const DEAD: usize = 778;
const DOOR_OPEN: usize = 779;
const HOME: usize = 794; // the ending has begun

const FRAMES_AFTER_THE_END: u32 = 18_000; // that a film shows

fn game() -> pool::Game {
    game_of("TINY_ROM")
}

fn game_of(rom: &str) -> pool::Game {
    let path = |name: &str| PathBuf::from(std::env::var_os(name).expect("run in the flake's shell"));
    pool::Game { core: path("QUICKNES_CORE"), rom: path(rom), pieces: None }
}

const BUDGET: usize = 400;

fn whereabouts() -> Whereabouts {
    Whereabouts { bytes: [X, X + 1].map(Some), scrolled: [true, false] }
}

fn new_run(name: &str) -> PathBuf {
    run_with_room_for(BUDGET, name)
}

fn run_with_room_for(saves: usize, name: &str) -> PathBuf {
    let path = std::env::temp_dir().join(format!("{name}-{}.run", std::process::id()));
    let _ = std::fs::remove_file(&path);
    begin(&path, whereabouts(), saves, &game()).unwrap();
    path
}

/// The written win without its ending's credits.
fn win() -> Vec<Press> {
    written("../tiny/winning_line.txt")
}

fn written(path: &str) -> Vec<Press> {
    let written = std::fs::read_to_string(path).unwrap();
    let line = written.lines().filter(|line| !line.is_empty() && !line.starts_with('#'));
    let press = |line: &str| {
        let (held, frames) = line.rsplit_once(' ').unwrap_or(("-", line));
        (buttons(held), frames.parse().unwrap())
    };
    line.map(press).take_while(|&(_, frames)| frames != 3700).collect()
}

/// And without its last seconds.
fn almost_home() -> Vec<Press> {
    let win = win();
    win[..win.len() - 4].to_vec()
}

/// "A RIGHT" as buttons, "-" as none.
fn buttons(names: &str) -> u16 {
    names.split(' ').map(|name| match name {
        "-" => 0,
        "A" => A,
        "B" => B,
        "START" => START,
        "UP" => UP,
        "DOWN" => DOWN,
        "LEFT" => LEFT,
        "RIGHT" => RIGHT,
        _ => panic!("no button is called {name}"),
    }).fold(0, |held, button| held | button)
}

fn output(command: &mut Command) -> Vec<u8> {
    let done = command.output().unwrap();
    assert!(done.status.success(), "{}", String::from_utf8_lossy(&done.stderr));
    done.stdout
}

/// How many pictures a film has, and for how many seconds there are pictures and sound.
fn measured(video: &Path) -> (u32, f64, f64) {
    let told = |stream: &str| {
        let entries = ["-v", "error", "-select_streams", stream, "-show_entries", "stream=duration,nb_frames", "-of", "csv=p=0"];
        let told = String::from_utf8(output(Command::new("ffprobe").args(entries).arg(video))).unwrap();
        let (seconds, frames) = told.trim().split_once(',').unwrap();
        (frames.parse().unwrap(), seconds.parse().unwrap())
    };
    let ((pictures, shown), (_, heard)): ((u32, f64), (u32, f64)) = (told("v"), told("a"));
    (pictures, shown, heard)
}

/// A film's picture as large as the console's, found by ffmpeg's options.
fn shown(video: &Path, which: &[&str]) -> Vec<u8> {
    output(Command::new("ffmpeg").args(["-v", "error"]).args(which).arg("-i").arg(video).args(["-frames:v", "1", "-vf", "scale=256:-1:flags=neighbor", "-pix_fmt", "rgb565le", "-f", "rawvideo", "-"]))
}

/// How many dots of two pictures clearly differ, by their green.
fn apart(a: &[u8], b: &[u8]) -> usize {
    assert_eq!(a.len(), b.len());
    let green = |dot: &[u8]| i32::from(u16::from_le_bytes([dot[0], dot[1]]) >> 5 & 63);
    a.chunks(2).zip(b.chunks(2)).filter(|(a, b)| (green(a) - green(b)).abs() > 12).count()
}

#[test]
fn a_run_that_beats_the_game_says_by_which_save_and_films_it_to_the_last_words() {
    let folder = tempfile::tempdir().unwrap();
    let mut console = game().console().unwrap();
    almost_home().iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
    let home = console.now().unwrap();
    let run = folder.path().join("m.run");
    let explorer = |path: &str, does: &str, told: &[&str]| {
        let mut command = Command::new(env!("CARGO_BIN_EXE_explorer"));
        command.current_dir(folder.path()).env("EXPLORER_HOME", folder.path()).env("PATH", path).arg(does).arg(game().rom).arg("m.run").args(told);
        command
    };
    let play = ["--frames", "3000000", "--threads", "4"];
    let path = std::env::var("PATH").unwrap();
    // 36 of 48 games got home in so many frames, most of them at once
    let (said, world) = (0..8).find_map(|seed| {
        let _ = std::fs::remove_file(&run);
        begin_at(&run, whereabouts(), BUDGET, &game(), home.clone()).unwrap();
        let said = String::from_utf8(output(&mut explorer(&path, "play", &[&play[..], &["--seed", &seed.to_string()]].concat()))).unwrap();
        println!("{said}");
        assert!(said.contains("K a processor second, ") && said.contains("% of 4 threads' time busy"));
        let world = Stored::read(&run).unwrap().world;
        world.beaten.is_some().then_some((said, world))
    }).expect("one of eight gets home");
    let beaten = world.beaten.unwrap();
    let news = format!("beaten by save {} at {:.2}M frames", beaten.0, world.frames as f64 / 1e6);
    assert!(said.lines().rev().take(3).any(|line| line == news), "{news}");

    let video = folder.path().join("m.run.mp4");
    let presses = world.lines.way(beaten).unwrap();
    let begins_late = "nobody knows the buttons";
    let another = world.archive.saves().filter(|&(id, _)| id != beaten).max_by_key(|(_, save)| save.visit.length).unwrap().0;
    assert!(said.contains(begins_late) && !folder.path().join("m.run.buttons").exists());
    let last_moments = output(&mut explorer(&path, "clip", &[&another.0.to_string(), "--last", "0.1"]));
    assert!(!String::from_utf8(last_moments).unwrap().contains(begins_late), "a clip of the last moments never begins there");
    let (pictures, seconds, of_sound) = measured(&video);
    assert_eq!(pictures, presses.len() as u32 * FRAMES_PER_STEP + FRAMES_AFTER_THE_END, "nobody knows the way home, so it begins there");
    assert!((seconds - of_sound).abs() < 0.03, "{seconds} s of pictures, {of_sound} s of sound");

    console.load(&home).unwrap();
    presses.iter().for_each(|&press| console.hold(buttons_of(press), FRAMES_PER_STEP));
    let before_the_end = console.picture();
    console.hold(0, FRAMES_AFTER_THE_END - 2);
    let last_words = console.picture();
    let last = shown(&video, &["-sseof", "-0.02"]);
    println!("{} dots differ from the last words, {} from where the win was seen", apart(&last, &last_words), apart(&last, &before_the_end));
    assert!(10 * apart(&last, &last_words) < apart(&last, &before_the_end));

    let was = std::fs::read(&video).unwrap();
    let done = explorer("without ffmpeg", "play", &play).output().unwrap();
    assert!(!done.status.success(), "whoever started it knows to start it again");
    assert!(String::from_utf8(done.stdout).unwrap().contains(&news) && String::from_utf8(done.stderr).unwrap().contains("no film of it"));
    assert!(std::fs::read(&video).unwrap() == was && Stored::read(&run).unwrap().world == world);
}

#[test]
fn the_buttons_alone_show_the_win_and_too_few_are_refused() {
    let folder = tempfile::tempdir().unwrap();
    let [all, too_few, tapped, video] = ["all", "few", "tapped", "m.mp4"].map(|name| folder.path().join(name));
    let switch = |held: u16| (0..).zip(SWITCHES).map(|(bit, switch)| if held & switch != 0 { 1 << bit } else { 0 }).sum::<u8>();
    let frames = |presses: &[Press]| presses.iter().flat_map(|&(held, frames)| vec![switch(held); frames as usize]).collect::<Vec<_>>();
    std::fs::write(&all, frames(&win())).unwrap();
    std::fs::write(&too_few, frames(&almost_home())).unwrap();

    film(&Way::read(&all).unwrap(), &game(), f64::INFINITY, &video).unwrap();
    assert_eq!(measured(&video).0, win().iter().map(|press| press.1).sum::<u32>() + FRAMES_AFTER_THE_END);
    let mut console = game().console().unwrap();
    win().iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
    let before_the_end = console.picture();
    console.hold(0, FRAMES_AFTER_THE_END - 2);
    let (last, last_words) = (shown(&video, &["-sseof", "-0.02"]), console.picture());
    assert!(10 * apart(&last, &last_words) < apart(&last, &before_the_end));
    assert!(film(&Way::read(&too_few).unwrap(), &game(), 1.0, &video).unwrap_err().to_string().contains("doesn't end"));

    let path = folder.path().join("m.run");
    begin(&path, whereabouts(), BUDGET, &game()).unwrap();
    let world = go_on(&path, &game(), &limits(100_000, 4)).unwrap();
    let mut console = game().console().unwrap();
    let title = from_switching_on(&mut console, &Stored::read(&path).unwrap().began.first).unwrap().unwrap();
    let id = world.archive.saves().max_by_key(|(_, save)| save.visit.length).unwrap().0;
    let presses = world.lines.way(id).unwrap();
    assert!(presses.iter().any(|&press| buttons_of(press) & TURBO != 0));
    let half = FRAMES_PER_STEP / 2;
    let play = presses.iter().map(|&press| buttons_of(press)).flat_map(|held| {
        let rest = held & !TURBO & if held & TURBO != 0 { !(A | B) } else { !0 };
        [(held & !TURBO, half), (rest, half)]
    });
    assert!(Way::to(id, &Stored::read(&path).unwrap(), &game()).unwrap().write(&tapped).unwrap());
    assert_eq!(std::fs::read(&tapped).unwrap(), frames(&title.into_iter().chain(play).collect::<Vec<_>>()));
}

#[test]
fn the_hungry_game_is_won_by_who_fills_up_and_what_she_finds_on_the_way_is_too_little() {
    const AMMO: usize = 775;
    let mut console = game_of("TINY_HUNGRY_ROM").console().unwrap();
    let states = written("../tiny/hungry_line.txt").into_iter().map(|(buttons, frames)| {
        console.hold(buttons, frames);
        console.now().unwrap()
    });
    let states: Vec<Vec<u8>> = states.collect();
    let held: Vec<Vec<u8>> = states.iter().map(|state| console.bytes(state, &[ROOM, HEALTH, AMMO, HOME])).collect();
    let hall = held.iter().position(|held| held[0] == 9 && held[1] > 0).unwrap();
    let refill_room = held.iter().position(|held| held[0] == 11).unwrap();
    assert!(held[..refill_room].iter().all(|on_the_way| on_the_way[2] < held[hall][1] / 2), "{held:?}");
    assert_eq!(held.last().unwrap()[3], 1);
    console.load(&states[hall]).unwrap();
    console.hold(LEFT, 180);
    assert_eq!(console.bytes(&console.now().unwrap(), &[ROOM]), [9], "nobody passes him while he lives");
}

#[test]
fn a_film_of_all_there_is_begins_at_switching_on_and_one_of_the_last_seconds_ends_at_the_save() {
    let folder = tempfile::tempdir().unwrap();
    let path = folder.path().join("m.run");
    begin(&path, whereabouts(), BUDGET, &game()).unwrap();
    let world = go_on(&path, &game(), &limits(300_000, 4)).unwrap();
    let (id, save) = world.archive.saves().max_by_key(|(_, save)| save.visit.length).unwrap();
    let length = save.visit.length as u32 * FRAMES_PER_STEP;
    let mut console = game().console().unwrap();
    let before_play = from_switching_on(&mut console, &Stored::read(&path).unwrap().began.first).unwrap().unwrap();
    let title = before_play.iter().map(|press| press.1).sum::<u32>();
    let video = folder.path().join("m.mp4");
    let filmed = |seconds: f64| {
        film(&Way::to(id, &Stored::read(&path).unwrap(), &game()).unwrap(), &game(), seconds, &video).unwrap();
        measured(&video)
    };

    assert!(length > 400);
    assert_eq!(filmed(2.0).0, 120, "whole steps");
    let (pictures, seconds, of_sound) = filmed(f64::INFINITY);
    assert_eq!(pictures, title + length);
    assert!((seconds - of_sound).abs() < 0.03, "{seconds} s of pictures, {of_sound} s of sound");
    let title_shown = game().console().unwrap().picture();
    let mut console = game().console().unwrap();
    before_play.iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
    let play_begins = console.picture();
    let then = shown(&video, &["-ss", &((f64::from(title) - 0.5) / FRAMES_A_SECOND).to_string()]);
    println!("{} dots differ from where play begins, {} from the title", apart(&then, &play_begins), apart(&then, &title_shown));
    assert!(10 * apart(&then, &play_begins) < apart(&then, &title_shown));
}

#[test]
fn what_was_pressed_before_play_counts_only_if_it_leads_to_the_runs_first_moment() {
    let first = enter(&mut game().console().unwrap()).unwrap();
    let mut console = game().console().unwrap();
    let before_play = from_switching_on(&mut game().console().unwrap(), &first).unwrap().unwrap();
    before_play.iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
    assert!(console.now().unwrap() == first);
    console.hold(0, 1);
    let later = console.now().unwrap();
    assert!(from_switching_on(&mut game().console().unwrap(), &later).unwrap().is_none());
}

/// Askings of the first boss's room, where numbers have names, by those that stand before him without a shot and find him with so much health, by his killers, who come in by the door, or by as many of each.
fn dreams_of_the_first_boss(standing: Option<u8>, killers: bool, names: Leaves) -> Vec<Dream> {
    const ROOM: usize = 770;
    const AMMO: usize = 775;
    const SHOT: usize = 784; // on its way: it would hit though she presses nothing
    let mut console = game().console().unwrap();
    let mut dice = Dice::new(&[1]);
    let (mut seen, mut fighting, mut outside, mut way_in) = (Vec::new(), Vec::new(), console.now().unwrap(), Vec::new());
    for (buttons, frames) in almost_home() {
        console.hold(buttons, frames);
        let state = console.now().unwrap();
        if console.byte(&state, ROOM) != 1 {
            (outside, way_in) = (state.clone(), Vec::new());
        } else if fighting.is_empty() {
            way_in.extend(vec![buttons; frames as usize]);
        }
        if console.byte(&state, DEAD) != 0 {
            break;
        }
        seen.push(console.whole_memory(&state));
        if console.byte(&state, ROOM) == 1 && console.byte(&state, HEALTH) == 5 && console.byte(&state, SHOT) == 0 {
            fighting.push(poked(&console, &state, &[(AMMO, 0), (HEALTH, standing.unwrap_or(5))]));
        }
        for _ in 0..3 {
            even_odds(&mut dice, 200).iter().for_each(|&press| console.hold(buttons_of(press), FRAMES_PER_STEP));
            let after = console.now().unwrap();
            if console.byte(&after, DEAD) == 0 {
                seen.push(console.whole_memory(&after));
            }
        }
        console.load(&state).unwrap();
    }
    assert!(!fighting.is_empty() && fighting.iter().all(|state| console.byte(state, ENERGY) > 0));
    let press = |buttons: u16| PRESSES.iter().position(|&press| press == buttons).unwrap() as u8;
    let way_in: Vec<u8> = way_in.into_iter().step_by(FRAMES_PER_STEP as usize).chain([0; 16]).map(press).collect(); // the room scrolls in for 16 steps
    let killer = poked(&console, &outside, &[(DEAD, 1)]);
    seen.push(console.whole_memory(&killer));
    let origins = || -> Vec<Origin> {
        let stand = fighting.iter().map(|state| Origin { state: state.clone(), position: [256, 0], way_in: Vec::new() });
        let come = fighting.iter().map(|_| Origin { state: killer.clone(), position: [256, 240], way_in: way_in.clone() });
        stand.filter(|_| standing.is_some()).chain(come.filter(|_| killers)).collect()
    };
    let (never_changed, lasting) = (&never_changed(&seen), &[DEAD]);
    let things = &[Thing { byte: AMMO, bits: 255, least: 12 }, Thing { byte: DEAD, bits: 1, least: 1 }];
    let rooms = &FxHashSet::from_iter([[1, 0]]);
    std::thread::scope(|scope| {
        let askings: Vec<_> = (0..4).map(|seed| {
            let asked = Asked { room: [1, 0], origins: origins(), names: names.clone(), seed };
            scope.spawn(move || asked_often(&mut game().console().unwrap(), Learned { never_changed, lasting, things, rooms }, asked))
        }).collect();
        askings.into_iter().map(|asking| asking.join().unwrap()).collect()
    })
}

/// Bits that are the same in all of these memories
fn never_changed(memories: &[Vec<u8>]) -> Vec<u8> {
    let mut tally = Tally::new(memories[0].clone(), &[]);
    memories.iter().for_each(|memory| tally.see(memory));
    tally.never_changed()
}

/// As many askings as are worth half a million frames, in one, each told the names that those before gave.
fn asked_often(console: &mut Console, learned: Learned, mut asked: Asked) -> Dream {
    let (mut all, seed) = (Dream { room: asked.room, ..Dream::default() }, asked.seed);
    while all.frames < 500_000 {
        let dream = ask(console, &whereabouts(), learned, &asked);
        all.frames += dream.frames;
        all.found.extend(dream.found);
        all.again.extend(dream.again);
        all.ends.extend(dream.ends);
        asked.names.extend(names(std::slice::from_ref(&all), |_| false).remove(&all.room).unwrap_or_default());
        asked.seed = seed + all.frames as i64 * 4;
    }
    all
}

fn poked(console: &Console, state: &[u8], values: &[(usize, u8)]) -> Vec<u8> {
    let mut poked = state.to_vec();
    values.iter().for_each(|&(byte, value)| poked[console.offset(byte)] = value);
    poked
}

#[test]
fn the_stack_holds_the_places_in_the_code_to_go_back_to() {
    let mut console = game().console().unwrap();
    for (buttons, frames) in almost_home() {
        console.hold(buttons, frames);
        let state = console.now().unwrap();
        let stack = console.memory(&state)[0][console.stack(&state)].to_vec();
        assert!(!stack.is_empty() && stack.len().is_multiple_of(2) && stack.chunks(2).all(|place| place[1] >= 0x80), "{stack:x?}"); // in the cartridge
    }
}

/// Not among the cases: that nobody stands before him alive and somebody holds the kill. Every copy holds it then and finds him dead, so nothing names him.
#[test]
fn a_boss_out_of_reach_is_named_and_no_other_byte() {
    let mut all = Vec::new();
    for (standing, killers) in [(Some(5), false), (Some(3), false), (Some(5), true)] {
        let dreams = dreams_of_the_first_boss(standing, killers, Leaves::new());
        let named: Vec<BTreeSet<Move>> = dreams.iter().map(|dream| dream.found.iter().map(|found| found.number).collect()).collect();
        println!("standing {standing:?}, killers {killers}: {named:?}, {:?} frames", dreams.iter().map(|dream| dream.frames).collect::<Vec<_>>());
        let least = if killers { 2 } else { 3 }; // of four
        assert!(named.iter().filter(|named| named.contains(&Move::down(HEALTH))).count() >= least, "standing {standing:?}, killers {killers}: {named:?}");
        all.extend(dreams);
    }
    // One case's askings are too few: of 50 times his health held 3, and luck may do that.
    assert!(pushed(&all, None, |_| false).iter().map(|one| (one.room, one.number)).eq([([1, 0], Move::down(HEALTH))]), "another byte may be named by luck, but doesn't hold");
}

/// Every copy holds his kill.
#[test]
fn a_name_is_asked_again_only_of_who_lacks_some_of_what_it_leaves() {
    const KILLED: Mark = (DEAD, 1, 1);
    let times = |leaves: &[Mark]| dreams_of_the_first_boss(Some(5), false, Leaves::from([(Move::down(HEALTH), leaves.to_vec())])).iter().flat_map(|dream| &dream.again).map(|again| again.held + again.failed).sum::<u32>();
    assert_eq!(times(&[KILLED]), 0);
    assert!(times(&[KILLED, (HEALTH, 255, 255)]) > 0, "nobody holds the second");
}

/// What so many seeds dream of a room of tiny/, all rooms but one stood in, from the states that the written win passes there until done, with these bytes set in them.
fn asked_there(rom: &str, room: u8, new: u8, done: impl Fn(&[u8]) -> bool, set: &[(usize, u8)], things: &[Thing], seeds: i64) -> Vec<Dream> {
    const ROOM: usize = 770;
    let at = |room: u8| [i64::from(room % 4), i64::from(room / 4)];
    let rooms = (0..12).filter(|room| *room != new).map(at).collect();
    let mut console = game_of(rom).console().unwrap();
    let (mut seen, mut states, mut there_for) = (Vec::new(), Vec::new(), 0);
    for (buttons, frames) in almost_home() {
        for _ in 0..frames.div_ceil(16) {
            console.hold(buttons, 16.min(frames));
            let state = console.now().unwrap();
            let memory = console.whole_memory(&state);
            if done(&memory) {
                break;
            }
            seen.push(memory.clone());
            there_for = if memory[ROOM] == room { there_for + 1 } else { 0 };
            if there_for > 6 {
                states.push(poked(&console, &state, set)); // before, the picture is still scrolling and she'd be counted a room off
            }
        }
    }
    states.truncate(20); // later ones may have shot at the door
    let position = [256 * at(room)[0], 240 * at(room)[1]];
    let asked = Asked { room: at(room), origins: states.into_iter().map(|state| Origin { state, position, way_in: Vec::new() }).collect(), names: Leaves::new(), seed: 0 };
    let never_changed = &never_changed(&seen);
    std::thread::scope(|scope| {
        let askings: Vec<_> = (0..seeds).map(|seed| {
            let (asked, learned) = (&asked, Learned { never_changed, lasting: &[], things, rooms: &rooms });
            scope.spawn(move || asked_often(&mut game_of(rom).console().unwrap(), learned, Asked { seed, ..asked.clone() }))
        }).collect();
        askings.into_iter().map(|asking| asking.join().unwrap()).collect()
    })
}

/// She has one shot and the door takes five: each hit raises a number, and from the fifth on every hit opens it.
#[test]
fn a_door_that_takes_more_shots_than_she_has_is_named_by_its_hits() {
    const HITS: Move = Move { byte: 780, rises: true };
    let dreams = asked_there("TINY_ROM", 5, 1, |memory| memory[DOOR_OPEN] != 0, &[(775, 1)], &[], 12);
    let tells = |dream: &&Dream| dream.found.iter().any(|found| found.number == HITS && found.marks.contains(&(DOOR_OPEN, 1, 1)));
    let told = dreams.iter().filter(tells).count();
    assert!(told >= 4, "{told} of 12, where 15 of 24 did when this was written: {:?}", dreams.iter().map(|dream| &dream.found).collect::<Vec<_>>());
}

/// Each door takes 20 shots, she has twelve and finds no more: nobody comes to the room but by going on from where one door's hits went on to where the other's do.
#[test]
fn a_room_behind_two_doors_she_cannot_open_takes_both_doors_open() {
    const OPEN: [usize; 2] = [DOOR_OPEN, 795];
    let dreams = asked_there("TINY_TWO_DOORS_ROM", 5, 1, |memory| memory[OPEN[1]] != 0, &[(775, 12)], &[], 36);
    let behind: Vec<Vec<Thing>> = dreams.iter().flat_map(|dream| &dream.ends).filter(|end| end.room == [1, 0]).map(|end| end.took.clone()).collect();
    println!("{behind:?}");
    assert!(behind.len() >= 2, "{} of 36 dreams, where 17 of 96 did when this was written", behind.len());
    let took = takes(&behind);
    assert!(OPEN.iter().all(|&byte| took.contains(&Thing { byte, bits: 1, least: 1 })), "{took:?}");
}

/// The way there is open from the start, but tries from where a door went find it too.
#[test]
fn a_room_that_is_open_anyway_takes_no_door() {
    let dreams = asked_there("TINY_TWO_DOORS_ROM", 5, 6, |memory| memory[795] != 0, &[(775, 12)], &[], 12);
    let took: Vec<_> = dreams.iter().flat_map(|dream| &dream.ends).filter(|end| end.room == [2, 1]).map(|end| &end.took).collect();
    println!("{took:?}");
    let took_a_door = took.iter().filter(|took| !took.is_empty()).count();
    assert!(took.len() >= 12 && took_a_door <= 2, "{took_a_door} of {}, where 1 of 39 did when this was written and 5 of 38 when nobody asked", took.len());
}

#[test]
fn dreams_tell_that_a_door_takes_shots_and_no_kill() {
    let (kill, ammo) = (Thing { byte: 778, bits: 1, least: 1 }, Thing { byte: 775, bits: 255, least: 12 });
    let dreams = asked_there("TINY_ROM", 5, 1, |memory| memory[DOOR_OPEN] != 0, &[(775, 0)], &[ammo, kill], 4);
    let behind: Vec<_> = dreams.iter().flat_map(|dream| &dream.ends).filter(|end| end.room == [1, 0]).collect();
    let of = |byte: usize| behind.iter().filter(|end| end.took.iter().any(|took| took.byte == byte)).count();
    let shots: Vec<u8> = behind.iter().flat_map(|end| &end.took).filter(|took| took.byte == ammo.byte).map(|took| took.least).collect();
    println!("{behind:?}");
    assert!(shots.len() > of(DOOR_OPEN) && shots.iter().all(|&shots| shots >= 5), "the door takes 5 shots, or to be open, and there is a way around it: {behind:?}");
    assert_eq!(of(kill.byte), 0, "{behind:?}");
}

fn limits(frames: u64, threads: usize) -> Limits {
    Limits { frames, time: Duration::from_secs(600), threads, seed: 5, saves: None, chunk: 1_000_000 }
}

fn packer(run: &Path) -> Packer {
    Packer::new(&Stored::read(run).unwrap().began.first).unwrap()
}

/// What thing gives, and every file that lay in path meanwhile.
fn files_during<T>(path: &Path, thing: impl FnOnce() -> T) -> (T, Vec<Vec<u8>>) {
    let done = AtomicBool::new(false);
    std::thread::scope(|scope| {
        let watcher = scope.spawn(|| {
            let mut files = vec![std::fs::read(path).unwrap()];
            while !done.load(Relaxed) {
                let now = std::fs::read(path).unwrap();
                if files.last() != Some(&now) {
                    files.push(now);
                }
                std::thread::sleep(Duration::from_millis(5));
            }
            files
        });
        let given = thing();
        done.store(true, Relaxed);
        (given, watcher.join().unwrap())
    })
}

#[test]
fn a_run_killed_anywhere_goes_on_as_if_it_never_was() {
    let (path, begun) = new_run_with_an_end("killed");
    let limits = Limits { chunk: 1, ..limits(5_000_000, 1) };
    let (never_killed, files) = files_during(&path, || go_on(&path, &game(), &limits).unwrap());
    assert!(never_killed.tries_for_goals > begun.tries_for_goals);
    assert!(files.len() > 3, "written {} times", files.len());
    for left in &files[..files.len() - 1] {
        std::fs::write(&path, left).unwrap();
        std::fs::write(path.with_extension("run.next"), &left[..left.len() / 2]).unwrap(); // killed as it wrote
        let before = Stored::read(&path).unwrap().world;
        assert!(before.frames < never_killed.frames);
        let world = go_on(&path, &game(), &limits).unwrap();
        assert!(world == never_killed, "killed at {} frames", before.frames);
        is_told_in_full(&path, &world);
    }
    std::fs::remove_file(path).unwrap();
}

#[test]
fn the_world_read_from_the_file_is_the_one_that_played() {
    let path = new_run("read");
    for turn in 1..4 {
        let live = go_on(&path, &game(), &limits(turn * 1_200_000, 4)).unwrap();
        let its = read(&path, &game()).unwrap().1;
        assert!(its == live);
        let held = || [&live, &its].into_iter().flat_map(|world| world.archive.saves()).map(|(_, save)| &save.visit.held);
        assert_eq!(held().map(|held| held.as_ptr()).collect::<HashSet<_>>().len(), held().collect::<HashSet<_>>().len(), "what many hold is in memory once");
        let a_try = 50; // its own saves come after the trim
        assert!(live.archive.len() > 1 && live.archive.len() <= 425 + a_try);
    }
    std::fs::remove_file(path).unwrap();
}

/// Every try and save up to the world's last frame, each once.
fn is_told_in_full(run: &Path, world: &World) {
    let entries: Vec<(u64, Entry)> = diary::read(run).unwrap().map(Result::unwrap).collect();
    let tries: Vec<&Entry> = entries.iter().map(|(_, entry)| entry).filter(|entry| matches!(entry, Entry::Tried { .. })).collect();
    assert_eq!((entries.last().unwrap().0, tries.len() as u64), (world.frames, world.tries));
    assert!(tries.iter().all(|entry| matches!(entry, Entry::Tried { saves, .. } if saves.is_sorted_by_key(|save| save.steps))), "a try's saves in the order it made them");
    let at: HashMap<Id, (u64, Place, Leg)> = entries.iter().flat_map(|(frames, entry)| {
        let places = if let Entry::Tried { saves, .. } = entry { saves.iter().map(|save| save.place).collect() } else { Vec::new() };
        entry.legs().into_iter().zip(places).map(|((id, leg), place)| (id, (*frames, place, leg)))
    }).collect();
    assert!(world.made > 1 && at.len() as u64 + 1 >= world.made);
    for (id, save) in world.archive.saves().filter(|(_, save)| save.parent != Id(0)) {
        let (at, place, leg) = &at[&id];
        assert_eq!((*at, leg), (save.at, world.lines.leg(id).unwrap()), "save {}", id.0);
        // The diary tells where she was then. If a number's name falls later, she stands at the plain place.
        let is_named = |room: &Point, number: Move| world.pushed.iter().any(|one| one.room == *room && one.number == number);
        let has_fallen = matches!(place, Place::Scroll { room, pushed: Some((number, _)), .. } if !is_named(room, *number));
        assert!(save.place == *place || has_fallen && save.place == place.plain(), "save {} was told at {place:?} and stands at {:?}", id.0, save.place);
    }
    let of = |told: &dyn Fn(&Entry) -> usize| entries.iter().map(|(_, entry)| told(entry)).sum::<usize>();
    assert_eq!(of(&|entry| usize::from(matches!(entry, Entry::Tried { aim: Some(_), .. }))) as u64, world.tries_for_goals);
    assert_eq!(of(&|entry| if let Entry::Dreamt(dreams) = entry { dreams.len() } else { 0 }), world.dreams.len());
}

#[test]
fn dead_saves_are_rebuilt_from_the_diary() {
    let path = new_run("dead");
    let mut had: HashMap<Id, Vec<u8>> = HashMap::new();
    let mut packer = packer(&path);
    let turns = 12;
    for turn in 1..=turns {
        let world = go_on(&path, &game(), &limits(turn * 200_000, 4)).unwrap();
        is_told_in_full(&path, &world);
        had.extend(world.archive.saves().map(|(id, save)| (id, packer.unpack(&save.state).unwrap())));
    }
    let world = Stored::read(&path).unwrap().world;
    let dead: Vec<Id> = had.keys().copied().filter(|&id| world.lines.leg(id).is_err()).collect();
    assert!(dead.len() >= 100, "{} died", dead.len());
    let replayed = |only_living| run::replayed(&path, &game(), only_living).unwrap().1;
    let every = replayed(false);
    assert!(had.iter().all(|(id, state)| packer.unpack(&every[id].state).unwrap() == *state));
    let living: BTreeMap<Id, &Save> = world.archive.saves().collect();
    assert!(living.iter().all(|(id, save)| (every[id].at, every[id].place) == (save.at, Some(save.place))));
    let ats: Vec<u64> = every.values().map(|save| save.at).collect();
    assert!(ats[..2] != [0, 0] && ats[0] == 0 && ats.is_sorted(), "one start, and the rest as they came: {ats:?}");
    assert!(replayed(true).keys().eq(living.keys()));
    let beside = path.with_extension("run.diary");
    std::fs::remove_file(&beside).unwrap();
    assert!(replayed(false).keys().eq(world.lines.roots().chain(living.keys().copied()).collect::<BTreeSet<_>>().iter()));
    let world = go_on(&path, &game(), &limits(world.frames + 200_000, 4)).unwrap(); // the last dreams may have led beyond the limit
    assert_eq!(diary::read(&path).unwrap().last().unwrap().unwrap().0, world.frames);
    [path, beside].iter().for_each(|file| std::fs::remove_file(file).unwrap());
}

#[test]
fn a_run_whose_diary_cannot_be_written_is_written_all_the_same() {
    let path = new_run("full-disk");
    let beside = path.with_extension("run.diary");
    std::os::unix::fs::symlink("/dev/full", &beside).unwrap();
    let limits = Limits { chunk: 1, ..limits(1_500_000, 4) };
    let world = go_on(&path, &game(), &limits).unwrap();
    assert!(world.frames >= 1_500_000 && read(&path, &game()).unwrap().1 == world);
    std::fs::remove_file(beside).unwrap();
    std::fs::remove_file(path).unwrap();
}

#[test]
fn a_run_goes_on_after_a_write_that_failed_and_writes_all_of_it_later() {
    let path = new_run("full-for-a-while");
    let next = path.with_extension("run.next");
    std::os::unix::fs::symlink("/dev/full", &next).unwrap(); // whoever failed to write there takes it away
    let (world, files) = files_during(&path, || go_on(&path, &game(), &Limits { chunk: 1, ..limits(6_000_000, 4) }).unwrap());
    assert!(!next.is_symlink());
    assert!(files.len() > 2, "the first there was, one that was written while it played, and the last: {}", files.len());
    assert!(read(&path, &game()).unwrap().1 == world);
    is_told_in_full(&path, &world);
    std::fs::remove_file(path).unwrap();
}

#[test]
fn two_programs_cannot_play_one_run() {
    let path = new_run("held");
    let (_held, _) = file::Held::open(&path).unwrap();
    assert!(go_on(&path, &game(), &limits(100_000, 1)).is_err());
    std::fs::remove_file(path).unwrap();
}

/// Lines as their file has them, for a test to press something else.
#[derive(Serialize, Deserialize)]
struct Opened {
    made: u64,
    legs: BTreeMap<Id, Leg>,
    begun: BTreeMap<Id, Packed>,
}

/// Other buttons in every leg, then in one leg each time: most saves come out different, then a few.
#[test]
fn a_run_goes_on_without_the_few_saves_that_come_out_different() {
    let folder = tempfile::tempdir().unwrap();
    let [path, damaged] = ["whole.run", "damaged.run"].map(|name| folder.path().join(name));
    begin(&path, whereabouts(), BUDGET, &game()).unwrap();
    go_on(&path, &game(), &limits(1_500_000, 1)).unwrap();
    let (began, whole) = read(&path, &game()).unwrap();
    let ids = |world: &World| world.archive.saves().map(|(id, _)| id).collect::<BTreeSet<Id>>();
    let lines = || rmp_serde::from_slice::<Opened>(&rmp_serde::to_vec_named(&whole.lines).unwrap()).unwrap();
    let way = |id: Id| std::iter::successors(Some(id), |&id| Some(whole.lines.leg(id).unwrap().parent).filter(|&id| id != Id(0)));
    let pool = pool::Pool::new(&game(), 4, &began.first).unwrap();
    let mut after: BTreeMap<Id, usize> = BTreeMap::new();
    ids(&whole).into_iter().flat_map(way).for_each(|id| *after.entry(id).or_default() += 1);
    let mut legs: Vec<Id> = after.keys().copied().filter(|&id| !whole.lines.leg(id).unwrap().presses.is_empty()).collect();
    legs.sort_by_key(|id| std::cmp::Reverse(after[id]));
    let (mut went, mut went_with_others, mut refused) = (0, 0, 0);
    let one_each = legs.iter().step_by(legs.len() / 20).map(|&leg| BTreeSet::from([leg]));
    for pressed in std::iter::once(legs.iter().copied().collect()).chain(one_each) {
        let mut lines = lines();
        for leg in &pressed {
            lines.legs.get_mut(leg).unwrap().presses.iter_mut().for_each(|press| *press = (*press + 1) % 8);
        }
        let written: Lines = rmp_serde::from_slice(&rmp_serde::to_vec_named(&lines).unwrap()).unwrap();
        let _ = std::fs::remove_file(&damaged);
        let mut world = whole.clone();
        world.lines = written.clone();
        file::begin(&damaged, &began, &world).unwrap();
        let now = Arc::new(written.clone()).states(&pool, ids(&whole).into_iter().collect()).unwrap();
        let stay: BTreeSet<Id> = whole.archive.saves().filter(|(id, save)| now[id] == save.state).map(|(id, _)| id).collect();
        let gone: Vec<Id> = ids(&whole).difference(&stay).copied().collect();
        assert!(gone.iter().all(|&id| way(id).any(|id| pressed.contains(&id))));
        let told = run::replayed(&damaged, &game(), true).map(|(_, saves)| saves.into_keys().collect::<BTreeSet<_>>());
        assert_eq!(told.ok(), (2 * stay.len() >= ids(&whole).len()).then(|| stay.clone()), "bytes tells none that came out different");
        if 2 * stay.len() < ids(&whole).len() {
            let error = read(&damaged, &game()).unwrap_err();
            assert!(format!("{error:#}").contains(&format!("the buttons of {} saves of {} led somewhere else", gone.len(), ids(&whole).len())), "{error:#}");
            refused += 1;
            continue;
        }
        let (_, world) = read(&damaged, &game()).unwrap();
        assert_eq!(ids(&world), stay);
        for (id, save) in world.archive.saves() {
            let mut was = whole.archive.find(id).unwrap().clone();
            // She is who she was, though the buttons before her entrance led elsewhere.
            if let (Some(was), Some(now)) = (&mut was.came_in, save.came_in.as_ref().filter(|now| way(now.by).any(|id| pressed.contains(&id)))) {
                was.state = now.state.clone();
            }
            assert!(was == *save, "save {}", id.0);
            assert_eq!(world.lines.way(id).unwrap(), written.way(id).unwrap());
        }
        (went, went_with_others) = (went + usize::from(!gone.is_empty()), went_with_others + usize::from(gone.len() > 1));
        if went_with_others < 4 && gone.len() > 1 {
            let was = std::fs::read(&damaged).unwrap();
            let live = go_on(&damaged, &game(), &limits(whole.frames + 600_000, 4)).unwrap();
            assert!(std::fs::read(damaged.with_extension(format!("run.{}.run", whole.frames))).unwrap() == was, "the file with them stays for who looks for the fault");
            std::fs::remove_file(damaged.with_extension(format!("run.{}.run", whole.frames))).unwrap();
            assert!(live.frames > whole.frames && gone.iter().all(|&id| live.archive.find(id).is_none()));
            assert!(read(&damaged, &game()).unwrap().1 == live);
        }
    }
    println!("{went} times some went, {went_with_others} times with others, {refused} times refused");
    assert!(went > 4 && went_with_others > 1 && refused > 0);
}

#[test]
fn a_new_run_knows_what_changes_while_nobody_plays() {
    let path = new_run("clocks");
    let tally = Stored::read(&path).unwrap().world.tally;
    assert!((0..0x800).any(|byte| tally.is_clock(byte)) && ![X, ENERGY].iter().any(|&byte| tally.is_clock(byte)));
    std::fs::remove_file(path).unwrap();
}

#[test]
fn metroids_names_can_be_read() {
    Names::read(std::path::Path::new("../names/metroid.toml")).unwrap();
}

#[test]
fn a_try_counts_though_its_own_find_replaced_its_start() {
    let path = new_run("counted");
    let world = go_on(&path, &game(), &limits(1_500_000, 1)).unwrap();
    assert_eq!(world.archive.played.values().sum::<u64>(), world.frames - world.dreamt);
    std::fs::remove_file(path).unwrap();
}

#[test]
fn a_try_tells_every_room_it_came_to_and_all_it_won() {
    let path = new_run("came");
    let world = go_on(&path, &game(), &limits(1_500_000, 1)).unwrap();
    let began = Stored::read(&path).unwrap().began;
    let (mut console, mut packer) = (game().console().unwrap(), Packer::new(&began.first).unwrap());
    let (mut waits_end, mut dice) = (WaitsEnd::default(), Dice::new(&[1]));
    // Few of these saves lack a thing that a try wins: where she stands across a screen goes up in nearly every one.
    let hoard = Hoard([&world.archive.hoard.0[..], &[Listing { byte: X, mask: 255, kind: Kind::Item }]].concat());
    let listed = Listed { hoard, pushed: world.pushed.clone() };
    let (mut other_rooms, mut came_from_another, mut wins, mut nowhere) = (0, 0, 0, 0);
    for (_, save) in world.archive.saves() {
        let from = From { place: save.place, position: save.position, before: save.before, length: save.visit.length, state: packer.unpack(&save.state).unwrap() };
        let segment = explore(&mut console, &began.whereabouts, &mut waits_end, &listed, &from, &mut dice).unwrap();
        assert!(segment.finds.iter().filter_map(|(place, _)| place.room()).all(|room| segment.tried.came.contains(&room)));
        assert_eq!(segment.tried.came.first().copied(), save.place.room());
        assert_eq!(segment.tried.came.iter().collect::<HashSet<_>>().len(), segment.tried.came.len(), "each room once");
        for (place, finds) in segment.finds.iter().filter(|(place, _)| place.room().is_some()) {
            let stayed = segment.tried.came.len() == 1;
            assert!(finds.iter().all(|find| if stayed { find.before == save.before } else { find.before != place.room() && (place.room() == save.place.room() || find.before.is_some()) }));
        }
        assert!(save.before.is_none_or(|before| Some(before) != save.place.room() && world.rooms.contains_key(&before)));
        assert!(save.came_in.is_none() || save.before.is_some(), "a try goes on from what its start's line came through");
        came_from_another += usize::from(save.before.is_some());
        other_rooms += segment.tried.came.len() - 1;
        let had = listed.hoard.held(&console.whole_memory(&from.state));
        assert!(segment.finds.iter().flat_map(|(_, finds)| finds).all(|find| find.held == listed.hoard.held(&console.whole_memory(&find.state))), "what a find holds is read from its own state");
        let kept = segment.finds.iter().filter(|(place, _)| place.room().is_some()).flat_map(|(_, finds)| finds);
        assert!(kept.flat_map(|find| find.held.iter().zip(&had).zip(&segment.tried.most)).all(|((now, had), most)| now <= had || most & now & !had != 0 || most > now));
        assert!(segment.tried.most.iter().zip(&had).all(|(most, had)| most >= had), "what she had she held");
        wins += usize::from(segment.tried.most != had);
        let ended_in = segment.tried.memories.as_ref().and_then(|memories| memories.room);
        assert_eq!(segment.end.as_ref().map(|(place, _)| place.room()), ended_in.map(Some), "where it ended is told if she still plays and anybody knows where that is");
        assert!(segment.end.is_none_or(|(_, end)| end.length == from.length + segment.presses.len() as u64 && listed.hoard.held(&console.whole_memory(&end.state)) == end.held));
        nowhere += usize::from(ended_in.is_none());
    }
    assert!(nowhere > 0);
    assert!(other_rooms > 9 && came_from_another > 9 && wins > 9, "{other_rooms} {came_from_another} {wins}");
    assert!(format!("{:?}", world.roads).replace("returned: {}", "").contains("returned: {"), "tries are noted by where their starts had come from");
    assert_eq!(world.rooms.values().copied().collect::<HashSet<_>>(), (0..world.rooms.len() as u32).collect(), "a number for each room");
    std::fs::remove_file(path).unwrap();
}

#[test]
fn shots_are_spent_by_the_one_switch_that_shoots_and_with_less_energy_play_goes_worse() {
    // In 24 of 48 games of this length nobody had shot where the judge looks, and in 8 of 48 it didn't see what energy is good for
    let learned = (0..12).any(|seed| {
        let path = new_run("supplies");
        go_on(&path, &game(), &Limits { seed, ..limits(1_500_000, 1) }).unwrap();
        let (began, world) = read(&path, &game()).unwrap();
        std::fs::remove_file(path).unwrap();
        let pool = pool::Pool::new(&game(), 4, &began.first).unwrap();
        let asked = supplies::ask(&pool, whereabouts(), &world, &[ENERGY, 775, ROOM], &mut Dice::new(&[1])).unwrap();
        let numbers: Vec<u8> = asked[2].2.iter().filter_map(|(_, number)| *number).collect();
        assert!(numbers.len() > 2 && numbers.iter().collect::<HashSet<_>>().len() == numbers.len(), "each room has a number of its own: {numbers:?}");
        let answers: BTreeMap<usize, Vec<_>> = asked.into_iter().map(|(byte, answers, _)| (byte, answers)).collect();
        let spends = |odds: &[i64]| odds.iter().map(|&odds| odds > 0).collect::<Vec<_>>();
        assert!(answers[&775].iter().all(|odds| spends(odds) == [false, true, false, false, false, false, false, false, false]), "{answers:?}");
        let less_is_worse = answers[&ENERGY].iter().filter(|odds| odds[8] > 0).count();
        !answers[&775].is_empty() && 2 * less_is_worse > answers[&ENERGY].len()
    });
    assert!(learned);
}

/// Of the written win: just before its end, the boots' fanfare on the way, a game over from there, and the ending.
fn great_moments(console: &mut Console) -> [Vec<u8>; 4] {
    let (mut fanfare, mut boots) = (Vec::new(), 0);
    for (buttons, frames) in almost_home() {
        for _ in 0..frames {
            console.hold(buttons, 1);
            let state = console.now().unwrap();
            if console.byte(&state, BOOTS) != boots {
                (boots, fanfare) = (console.byte(&state, BOOTS), state);
            }
        }
    }
    let home = console.now().unwrap();
    console.load(&poked(console, &home, &[(ENERGY, 0)])).unwrap();
    console.hold(0, 60 * FRAMES_PER_STEP);
    let lost = console.now().unwrap();
    console.load(&home).unwrap();
    win()[almost_home().len()..].iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
    [home, fanfare, lost, console.now().unwrap()]
}

#[test]
fn the_game_listens_in_play_and_neither_to_a_fanfare_nor_once_it_is_over() {
    let mut console = game().console().unwrap();
    let moments = great_moments(&mut console);
    assert_eq!(moments.each_ref().map(|state| listens(&mut console, state).unwrap()), [true, false, false, false]);
    listens(&mut console, &moments[0]).unwrap();
    assert!(console.now().unwrap() == moments[0], "put back");
}

#[test]
fn a_room_where_she_lost_can_still_be_where_the_game_ends() {
    let mut console = game().console().unwrap();
    let [_, fanfare, lost, ending] = great_moments(&mut console);
    let (mut waits_end, room) = (WaitsEnd::default(), Some([0, 0]));
    let mut won = |state, waits_end: &mut _| beaten_at_end(&mut console, state, room, 0, waits_end).unwrap().0;
    assert!(!won(&lost, &mut waits_end) && waits_end.is_empty());
    assert!(won(&ending, &mut waits_end));
    assert!(!won(&fanfare, &mut waits_end) && waits_end.contains(&room), "a wait that passes by itself isn't waited out twice");
}

/// tiny's rooms are its true map: only this test knows them. With room for fewer saves than there are places, 2,014 here, whole rooms are given up.
#[test]
fn the_map_is_the_games_own() {
    let path = run_with_room_for(3_000, "map");
    let world = go_on(&path, &game(), &limits(5_000_000, 4)).unwrap();
    let (mut console, mut packer) = (game().console().unwrap(), packer(&path));
    let mut rooms: HashMap<(Point, Point), usize> = HashMap::new();
    for (_, save) in world.archive.saves() {
        let state = packer.unpack(&save.state).unwrap();
        let scroll = console.scroll(&state);
        assert!((0..2).all(|k| (save.position[k] - scroll[k]) % SCREEN[k] == 0), "{:?} at scroll {scroll:?}", save.position);
        console.load(&state).unwrap();
        console.hold(0, 4 * FRAMES_PER_STEP);
        let later = console.now().unwrap();
        let slides = console.scroll(&later) != scroll || scroll.iter().zip(SCREEN).any(|(scroll, screen)| scroll % screen != 0);
        if let Some(reckoned) = save.place.room().filter(|_| !slides && console.byte(&state, ENERGY) > 0) {
            let room = i64::from(console.byte(&state, ROOM));
            *rooms.entry(([room % 4, room / 4], reckoned)).or_default() += 1;
        }
    }
    let wrong: Vec<_> = rooms.iter().filter(|((own, reckoned), _)| own != reckoned).collect();
    assert!(wrong.is_empty(), "tiny's room and hers, saves: {wrong:?} of {rooms:?}");
    assert_eq!(rooms.len(), world.rooms.len(), "somebody stands in every room she was in");
    assert!(rooms.len() >= 9);
    std::fs::remove_file(path).unwrap();
}

#[test]
fn a_long_death_that_start_ends_at_last_is_no_ending() {
    let mut console = game_of("TINY_SLOW_DEATH_ROM").console().unwrap();
    let first = enter(&mut console).unwrap();
    console.load(&poked(&console, &first, &[(ENERGY, 0)])).unwrap();
    console.hold(0, 8);
    let dying = console.now().unwrap();
    let (won, frames) = beaten_at_end(&mut console, &dying, Some([0, 0]), 0, &mut WaitsEnd::default()).unwrap();
    assert!(!won);
    assert!(frames > 2048, "START didn't answer at once");
}

#[test]
fn start_leads_on_from_a_game_over_and_not_from_play() {
    let mut console = game().console().unwrap();
    let playing = enter(&mut console).unwrap();
    let asked = |console: &mut Console, state: &[u8]| start_leads_on(console, state).unwrap().0;
    assert!(!asked(&mut console, &playing));
    assert_eq!(console.now().unwrap(), playing, "put back");
    console.load(&poked(&console, &playing, &[(ENERGY, 0)])).unwrap();
    console.hold(0, 60 * FRAMES_PER_STEP);
    let over = console.now().unwrap();
    assert!(asked(&mut console, &over));
}

#[test]
fn half_the_tries_hold_one_button_and_the_others_change_theirs() {
    let mut console = game().console().unwrap();
    let state = enter(&mut console).unwrap();
    let (mut waits_end, mut dice) = (WaitsEnd::default(), Dice::new(&[1]));
    let start = From { place: Place::Scroll { room: [0, 0], cell: [0, 0], pushed: None }, position: [0, 0], before: None, length: 0, state };
    let start_button = PRESSES.len() - 1;
    let drawn: Vec<usize> = (0..60).map(|_| {
        let tried = explore(&mut console, &whereabouts(), &mut waits_end, &Default::default(), &start, &mut dice).unwrap();
        tried.presses.into_iter().filter(|&press| usize::from(press) != start_button).collect::<HashSet<u8>>().len()
    }).collect();
    let held = drawn.iter().filter(|&&buttons| buttons == 1).count();
    assert!((25..45).contains(&held), "{drawn:?}");
}

/// In Metroid a false one, named 12M frames before Kraid's, hid his from everybody.
#[test]
fn a_false_number_named_first_does_not_hide_the_true_one() {
    const HIS_ROOM: Point = [1, 0];
    let mut console = game().console().unwrap();
    let before_him = almost_home().into_iter().find_map(|(buttons, frames)| {
        console.hold(buttons, frames);
        Some(console.now().unwrap()).filter(|state| console.byte(state, ROOM) == 1 && console.byte(state, HEALTH) == 5)
    }).unwrap();
    let named = |number, sign| Pushed { room: HIS_ROOM, number, leaves: vec![sign], signs: vec![sign], at: None };
    let listed = Listed { pushed: vec![named(Move::down(X), (BOOTS, 128, 128)), named(Move::down(HEALTH), (778, 1, 1))], ..Default::default() };
    let start = From { place: Place::Scroll { room: HIS_ROOM, cell: [16, 0], pushed: Some((Move::down(X), 1)) }, position: [256, 0], before: None, length: 0, state: before_him };
    let (mut waits_end, mut dice) = (WaitsEnd::default(), Dice::new(&[1]));
    let shown: Vec<BTreeSet<usize>> = (0..60).map(|_| {
        let segment = explore(&mut console, &whereabouts(), &mut waits_end, &listed, &start, &mut dice).unwrap();
        let memories = segment.tried.memories.unwrap();
        assert_eq!(memories.before, console.whole_memory(&start.state));
        for (place, find) in segment.finds.iter().flat_map(|(place, finds)| finds.iter().map(move |find| (place, find))).filter(|(_, find)| find.length == segment.presses.len() as u64) {
            assert_eq!((&memories.after, memories.room), (&console.whole_memory(&find.state), place.room()));
        }
        segment.finds.iter().filter_map(|(place, _)| if let Place::Scroll { room: HIS_ROOM, pushed, .. } = place { pushed.map(|(number, _)| number.byte) } else { None }).collect()
    }).collect();
    assert!(shown.iter().all(|bytes| bytes.len() <= 1), "a try goes by one: {shown:?}");
    let tries = |byte: usize| shown.iter().filter(|bytes| bytes.contains(&byte)).count();
    assert!(tries(X) >= 20 && tries(HEALTH) >= 20, "by dice: {shown:?}");
}

#[test]
fn after_a_game_over_nobody_says_where_she_is() {
    const WHERE_SHE_LOST: Point = [512, 480];
    let mut console = game().console().unwrap();
    almost_home().iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
    let lost = poked(&console, &console.now().unwrap(), &[(ENERGY, 0)]);
    console.load(&lost).unwrap();
    let mut camera = Camera::new(&console, &lost, WHERE_SHE_LOST);
    let mut sure = Vec::new();
    let mut waiting = lost.clone();
    for step in 0..100 {
        if step == 60 {
            assert!(start_leads_on(&mut console, &waiting).unwrap().0);
            camera.lose();
        }
        console.hold(if step == 60 { START } else { 0 }, FRAMES_PER_STEP);
        waiting = console.now().unwrap();
        camera.step(&console, &waiting);
        sure.push(camera.sure());
    }
    assert!(sure[0] && sure[60..].iter().all(|sure| !sure));
    assert_ne!(console.byte(&console.now().unwrap(), ROOM), console.byte(&lost, ROOM), "she is elsewhere by then");
}

#[test]
fn from_power_on_she_gets_into_play_and_is_found_there_by_no_buttons_name() {
    let mut console = game().console().unwrap();
    let first = enter(&mut console).unwrap();
    assert_eq!(console.now().unwrap(), first);
    let mut x_after = |held| {
        console.load(&first).unwrap();
        console.hold(held, 16);
        console.byte(&console.now().unwrap(), X)
    };
    assert!(x_after(LEFT) < x_after(0) && x_after(0) < x_after(RIGHT));
    for seed in 0..3 {
        assert_eq!(find(&mut console, &first, &mut Dice::new(&[seed])).unwrap().bytes, [X, X + 1].map(Some));
    }
}

#[test]
fn what_the_threads_were_given_is_free_once_all_have_told() {
    let first = game().console().unwrap().now().unwrap();
    let (threads, held) = (pool::Pool::new(&game(), 4, &first).unwrap(), Arc::new(()));
    for _ in 0..10_000 {
        let given = held.clone();
        threads.each(move |_| Ok(Arc::strong_count(&given))).unwrap();
        assert_eq!(Arc::strong_count(&held), 1);
    }
}

/// A run that dreams have shown a room nobody can stand in, and its world.
fn new_run_with_an_end(name: &str) -> (PathBuf, World) {
    let path = new_run(name);
    go_on(&path, &game(), &limits(1_000_000, 4)).unwrap();
    let (began, mut world) = read(&path, &game()).unwrap();
    let room = world.archive.saves().find_map(|(_, save)| save.place.room()).unwrap();
    let dream = Dream { room, tries: Some(0), ends: vec![End { room: [1 << 40, 0], took: Vec::new(), at: 0 }], frames: 0, seed: 0, ..Dream::default() };
    let dreams = vec![dream; 9];
    world.dreamt(dreams.clone());
    let mut diary = Diary::open(&path, world.frames).unwrap();
    diary.note(Entry::Dreamt(dreams)).unwrap();
    diary.end_block(world.frames).unwrap();
    std::fs::remove_file(&path).unwrap();
    file::begin(&path, &began, &world).unwrap();
    (path, world)
}

/// Who goes is found on a thread of its own and is there only some time later: if a write threw it away, nobody would go in a run that writes after every round.
#[test]
fn goals_go_on_over_every_write_of_the_file() {
    let (path, world) = new_run_with_an_end("goals-over-writes");
    let played = go_on(&path, &game(), &Limits { chunk: 1, ..limits(3_000_000, 4) }).unwrap();
    let (tries, for_goals) = (played.tries - world.tries, played.tries_for_goals - world.tries_for_goals);
    assert!(for_goals * 10 > tries, "{for_goals} of {tries}");
    std::fs::remove_file(path).unwrap();
}

#[test]
fn a_run_dreams_each_time_it_learns_all_that_play_paid_for() {
    let path = new_run("dreams");
    let every_round = Limits { chunk: 1, ..limits(5_000_000, 4) };
    let (_, files) = files_during(&path, || go_on(&path, &game(), &every_round).unwrap());
    let (mut before, mut asked_twice) = (0, 0);
    for file in &files[1..files.len() - 1] {
        std::fs::write(&path, file).unwrap();
        let world = Stored::read(&path).unwrap().world;
        let (then, now) = world.dreams.split_at(before);
        let mut when_asked = world.clone();
        when_asked.dreams.truncate(before);
        let rooms: BTreeSet<Point> = world.archive.saves().filter_map(|(_, save)| save.place.room()).collect();
        let rooms: Vec<Point> = rooms.into_iter().collect();
        // A frame dreamt for two played
        let paid = ((world.frames - world.dreamt) / 2).saturating_sub(then.iter().map(|dream| dream.frames).sum());
        let asked: Vec<Point> = now.iter().map(|dream| dream.room).collect();
        assert_eq!(asked, to_ask(&rooms, &unsure(&when_asked), then, &world.archive.played, paid));
        asked_twice += usize::from(asked.iter().collect::<BTreeSet<_>>().len() < asked.len());
        before = world.dreams.len();
    }
    assert!(before > 0 && asked_twice > 0, "{before} dreams, {asked_twice} rounds that asked a room twice");
    std::fs::remove_file(path).unwrap();
}

#[test]
fn show_tells_the_most_of_a_byte_who_has_it_and_the_shortest_way_there() {
    let path = new_run("show");
    // How many have any of these bits, or as much, and the shortest way to one
    let with = |saves: &[(u64, u64, Vec<u8>)], has: &dyn Fn(u8) -> bool, byte: usize| {
        let with: Vec<(u64, u64)> = saves.iter().filter(|(.., memory)| has(memory[byte])).map(|(length, id, _)| (*length, *id)).collect();
        (with.len(), with.iter().min().map(|(_, id)| *id))
    };
    let most_of = |saves: &[(u64, u64, Vec<u8>)], byte: usize| saves.iter().map(|(.., memory)| memory[byte]).max().unwrap();
    let console = game().console().unwrap();
    go_on(&path, &game(), &limits(1_500_000, 1)).unwrap();
    let (began, world) = read(&path, &game()).unwrap();
    let mut packer = packer(&path);
    let saves: Vec<(u64, u64, Vec<u8>)> = world.archive.saves().map(|(id, save)| (save.visit.length, id.0, console.whole_memory(&packer.unpack(&save.state).unwrap()))).collect();
    let byte = (0..2048).find(|&byte| {
        let most = most_of(&saves, byte);
        let (count, _) = with(&saves, &|value| value == most, byte);
        count > 1 && count < saves.len() && saves[0].2[byte] != most
    }).unwrap();
    let mask = most_of(&saves, byte);

    let file = path.with_extension("names");
    std::fs::write(&file, format!("[has]\nit = [{byte}, {mask}]\nnothing = [{byte}, 0]\n[most]\n\"of it\" = {byte}\n")).unwrap();
    let mut out = Vec::new();
    show::write(&mut out, &began.first, &world, &console, &Names::read(&file).unwrap()).unwrap();
    let told = String::from_utf8(out).unwrap();
    let rooms = world.archive.saves().filter_map(|(_, save)| save.place.room()).collect::<HashSet<_>>();
    let ((count, shortest), (_, shortest_to_most)) = (with(&saves, &|value| value & mask != 0, byte), with(&saves, &|value| value == mask, byte));
    for line in [
        format!("live saves: {}", saves.len()), format!("rooms: {}", rooms.len()), "saves with nothing: 0".to_string(),
        format!("saves with it: {count}  (save {})", shortest.unwrap()), format!("most of it: {mask}  (save {})", shortest_to_most.unwrap()),
    ] {
        assert!(told.lines().any(|told| told == line), "{line} is not in\n{told}");
    }
    std::fs::remove_file(path).unwrap();
}

#[test]
fn a_damaged_file_is_refused() {
    let path = new_run("damaged");
    go_on(&path, &game(), &limits(300_000, 1)).unwrap();
    let whole = std::fs::read(&path).unwrap();
    let world = Stored::read(&path).unwrap().world;
    let (mut dice, mut refused) = (Dice::new(&[1]), 0);
    for _ in 0..100 {
        let at = dice.below(whole.len() as u64) as usize;
        let mut damaged = whole.clone();
        damaged[at] ^= 1 << dice.below(8);
        for bytes in [&damaged, &whole[..at], &[&whole[..], &whole[at..]].concat()] {
            std::fs::write(&path, bytes).unwrap();
            match Stored::read(&path) {
                Ok(stored) => assert!(stored.world == world, "damaged at {at} of {}", whole.len()), // zstd leaves some bits unused
                Err(_) => {
                    refused += 1;
                    assert!(go_on(&path, &game(), &limits(400_000, 1)).is_err() && std::fs::read(&path).unwrap() == *bytes);
                }
            }
        }
    }
    assert!(refused > 290, "{refused} of 300");
    std::fs::remove_file(path).unwrap();
}

#[test]
fn a_new_run_leaves_one_alone_that_is_there() {
    let folder = tempfile::tempdir().unwrap();
    let path = folder.path().join("a.run");
    begin(&path, whereabouts(), BUDGET, &game()).unwrap();
    let was = std::fs::read(&path).unwrap();
    assert!(begin(&path, whereabouts(), BUDGET, &game()).is_err(), "a run is there already");
    assert_eq!(std::fs::read(&path).unwrap(), was);
    assert_eq!(std::fs::read_dir(folder.path()).unwrap().count(), 1);
}

#[test]
fn a_saves_presses_from_the_start_give_its_state() {
    let path = new_run("presses");
    let world = go_on(&path, &game(), &limits(3_000_000, 4)).unwrap();
    let began = Stored::read(&path).unwrap().began;
    let (mut console, mut packer) = (game().console().unwrap(), packer(&path));
    let (count, mut from_the_start) = (world.archive.len(), HashMap::new());
    for (id, save) in world.archive.saves().step_by(count / 60 + 1) {
        let presses = world.lines.way(id).unwrap();
        assert_eq!(presses.len() as u64, save.visit.length);
        console.load(&began.first).unwrap();
        presses.iter().for_each(|&press| console.hold(buttons_of(press), FRAMES_PER_STEP));
        let state = console.now().unwrap();
        assert!(state == packer.unpack(&save.state).unwrap(), "save {}", id.0);
        from_the_start.insert(id, state);
    }
    assert!(from_the_start.len() > 30);
    std::fs::remove_file(path).unwrap();
}

#[test]
fn one_thread_and_one_seed_play_the_same() {
    let runs: Vec<Vec<u8>> = ["same-a", "same-b"].into_iter().map(|name| {
        let path = new_run(name);
        go_on(&path, &game(), &limits(1_500_000, 1)).unwrap();
        let bytes = std::fs::read(&path).unwrap();
        std::fs::remove_file(path).unwrap();
        bytes
    }).collect();
    assert!(runs[0] == runs[1]);
}

#[test]
fn a_file_that_cannot_be_written_stays_as_it_was() {
    let path = new_run("full");
    go_on(&path, &game(), &limits(300_000, 4)).unwrap();
    let was = std::fs::read(&path).unwrap();
    std::os::unix::fs::symlink("/dev/full", path.with_extension("run.next")).unwrap();
    let refused = go_on(&path, &game(), &limits(600_000, 4)).unwrap_err();
    assert!(format!("{refused:#}").contains("can't be written"), "{refused:#}");
    assert!(std::fs::read(&path).unwrap() == was);
    let world = go_on(&path, &game(), &limits(600_000, 4)).unwrap();
    is_told_in_full(&path, &world);
    std::fs::remove_file(path).unwrap();
}
