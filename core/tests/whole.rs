//! Real runs of our own little game (tiny/), held to their files. What takes minutes is in daily/.
mod daily;

use std::collections::{BTreeMap, BTreeSet, HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering::Relaxed};
use std::sync::Arc;
use std::time::Duration;

use rustc_hash::FxHashSet;
use serde::{Deserialize, Serialize};

use explorer_core::archive::Save;
use explorer_core::clip::from_switching_on;
use explorer_core::console::{Console, Press, A, B, DOWN, LEFT, RIGHT, START, UP};
use explorer_core::counts::{Entry as Listing, Hoard, Kind, Tally};
use explorer_core::diary::{self, Diary, Entry};
use explorer_core::dice::Dice;
use explorer_core::dreams::{ask, names, Asked, Pushed, Dream, Coming, Learned, Leaves, Less, Mark, Move, Origin, SHORTEST};
use explorer_core::file::{self, Stored};
use explorer_core::fights;
use explorer_core::game::{buttons as buttons_of, enter, PRESSES};
use explorer_core::goals::{Aim, Goal};
use explorer_core::hands::{Hands, Lesson};
use explorer_core::lend::{End, Thing};
use explorer_core::lines::{Id, Leg, Lines};
use explorer_core::listening::{beaten_at_end, listens, start_leads_on, WaitsEnd};
use explorer_core::packed::{Packed, Packer};
use explorer_core::place::{Camera, Place, Point};
use explorer_core::play::{explore, By, How, Learned as Listed, Start as From, FRAMES_PER_STEP};
use explorer_core::player::{find, Whereabouts};
use explorer_core::pool;
use explorer_core::run::{self, begin, go_on, read, Limits};
use explorer_core::show::{self, Names};
use explorer_core::world::World;

// Where tiny/ keeps them
const ROOM: usize = 770; // four across
const X: usize = 771;
const ENERGY: usize = 774;
const AMMO: usize = 775;
const BOOTS: usize = 777;
const HEALTH: usize = 785; // of whoever is in the room
const DEAD: usize = 778;
const DOOR_OPEN: usize = 779;
const HOME: usize = 794; // the ending has begun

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
    let path = std::env::temp_dir().join(format!("{name}-{}.run", std::process::id()));
    let _ = std::fs::remove_file(&path);
    begin(&path, whereabouts(), &game()).unwrap();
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

#[test]
fn the_hungry_game_is_won_by_who_fills_up_and_what_she_finds_on_the_way_is_too_little() {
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

/// Bits that are the same in all of these memories
fn never_changed(memories: &[Vec<u8>]) -> Vec<u8> {
    let mut tally = Tally::new(memories[0].clone(), &[]);
    memories.iter().for_each(|memory| tally.see(memory));
    tally.never_changed()
}

/// As many askings as are worth half a million frames, in one, each told the names that those before gave.
fn asked_often(console: &mut Console, learned: Learned, mut asked: Asked) -> Dream {
    let (mut all, seed, mut packer) = (Dream { room: asked.room, ..Dream::default() }, asked.seed, Packer::new(&asked.origins[0].state).unwrap());
    while all.frames < 500_000 {
        let dream = ask(console, &mut packer, &whereabouts(), learned, &asked).unwrap();
        all.frames += dream.frames;
        all.found.extend(dream.found);
        all.again.extend(dream.again);
        all.ends.extend(dream.ends);
        asked.names.extend(names(std::slice::from_ref(&all), |_| true, |_| false).remove(&all.room).unwrap_or_default());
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

/// A room of tiny/, all rooms but one stood in, and the states that the written win passes there until done, with these bytes set in them.
struct AtADoor {
    rom: &'static str,
    asked: Asked,
    never_changed: Vec<u8>,
    rooms: FxHashSet<Point>,
}

impl AtADoor {
    fn new(rom: &'static str, [room, new]: [u8; 2], done: impl Fn(&[u8]) -> bool, set: &[(usize, u8)]) -> Self {
        let at = |room: u8| [i64::from(room % 4), i64::from(room / 4)];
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
        let origins = states.into_iter().map(|state| Origin { state, position, way_in: Vec::new() }).collect();
        let asked = Asked { room: at(room), origins, names: Leaves::new(), at: 0, frames: SHORTEST, with_less: None, seed: 0 };
        AtADoor { rom, asked, never_changed: never_changed(&seen), rooms: (0..12).filter(|room| *room != new).map(at).collect() }
    }

    /// What each of so many seeds dreams there. known: numbers that have a name, and how many count
    fn dreams(&self, things: &[Thing], known: &Listed, seeds: i64, dream: impl Fn(&mut Console, Learned, Asked) -> Dream + Sync) -> Vec<Dream> {
        let learned = Learned { never_changed: &self.never_changed, lasting: &[], things, rooms: &self.rooms, play: known };
        std::thread::scope(|scope| {
            let askings: Vec<_> = (0..seeds).map(|seed| {
                let (asked, dream) = (Asked { seed, ..self.asked.clone() }, &dream);
                scope.spawn(move || dream(&mut game_of(self.rom).console().unwrap(), learned, asked))
            }).collect();
            askings.into_iter().map(|asking| asking.join().unwrap()).collect()
        })
    }
}

const SHOTS: Thing = Thing { byte: AMMO, bits: 255, least: 12 };

fn with_shots(numbers: &[(usize, usize)], room: Point) -> Listed {
    let pushed = numbers.iter().map(|&(hits, open)| Pushed { room, number: Move { byte: hits, rises: true }, leaves: vec![(open, 1, 1)], signs: vec![(open, 1, 1)], at: None, from: None }).collect();
    Listed { hoard: Hoard(vec![Listing { byte: AMMO, mask: 255, kind: Kind::Proven }]), pushed }
}

/// Each door takes 20 shots and has taken four.
#[test]
fn a_room_behind_two_doors_takes_the_shots_for_both() {
    const HITS: [(usize, usize); 2] = [(780, DOOR_OPEN), (796, 795)];
    let there = AtADoor::new("TINY_TWO_DOORS_ROM", [5, 1], |memory| memory[795] != 0, &HITS.map(|(hits, _)| (hits, 4)));
    let long = |console: &mut Console, learned: Learned, asked: Asked| ask(console, &mut Packer::new(&asked.origins[0].state).unwrap(), &whereabouts(), learned, &Asked { frames: 1_000_000, ..asked }).unwrap();
    let dreams = there.dreams(&[Thing { least: 40, ..SHOTS }], &with_shots(&HITS, [1, 1]), 4, long);
    let took: Vec<&[Thing]> = dreams.iter().flat_map(|dream| &dream.ends).filter(|end| end.room == [1, 0]).map(|end| &end.took[..]).collect();
    println!("{took:?}, {:?}", dreams.iter().map(|dream| (dream.tries, dream.frames)).collect::<Vec<_>>());
    assert!(took.len() >= 3 && took.iter().all(|took| matches!(took, [Thing { byte: AMMO, least: 32.., .. }])), "{took:?}");
}

fn ask_with_less(there: &AtADoor, things: &[Thing], took: &[Thing], frames: u64) -> Vec<Dream> {
    let with_less = Some(Coming { end: [1, 0], took: took.to_vec(), tries: 20, askings: 1 });
    there.dreams(things, &with_shots(&[(780, DOOR_OPEN)], [1, 1]), 4, |console, learned, asked| {
        ask(console, &mut Packer::new(&asked.origins[0].state).unwrap(), &whereabouts(), learned, &Asked { frames, with_less: with_less.clone(), ..asked }).unwrap()
    })
}

/// The door takes five. She stands there with twelve, and eight of them are the thing in question.
#[test]
fn what_she_holds_herself_is_not_told_to_be_needless() {
    let eight = [Thing { byte: AMMO, bits: 8, least: 8 }];
    let dreams = ask_with_less(&AtADoor::new("TINY_ROM", [5, 1], |memory| memory[DOOR_OPEN] != 0, &[(AMMO, 12)]), &eight, &eight, 200_000);
    assert!(dreams.iter().all(|dream| dream.frames > 0 && dream.less == Some(Less { end: [1, 0], lent: Vec::new() }) && dream.ends.is_empty()), "{dreams:?}");
}

/// The door takes five.
#[test]
fn half_of_her_shots_is_told_to_be_enough_only_where_it_is() {
    let there = AtADoor::new("TINY_ROM", [5, 1], |memory| memory[DOOR_OPEN] != 0, &[]);
    let told = [12, 8].map(|least| {
        let dreams = ask_with_less(&there, &[SHOTS], &[Thing { least, ..SHOTS }], 400_000);
        println!("{dreams:?}");
        assert!(dreams.iter().all(|dream| dream.less == Some(Less { end: [1, 0], lent: vec![Thing { least: least / 2, ..SHOTS }] }) && dream.ends.iter().all(|end| end.took == [Thing { least: least / 2, ..SHOTS }])), "{dreams:?}");
        dreams.iter().filter(|dream| !dream.ends.is_empty()).count()
    });
    assert!(told[0] >= 3 && told[1] == 0, "{told:?}");
}

#[test]
fn dreams_tell_that_a_door_takes_shots_and_no_kill() {
    let kill = Thing { byte: DEAD, bits: 1, least: 1 };
    let dreams = AtADoor::new("TINY_ROM", [5, 1], |memory| memory[DOOR_OPEN] != 0, &[(AMMO, 0)]).dreams(&[SHOTS, kill], &with_shots(&[], [1, 1]), 4, asked_often);
    let behind: Vec<_> = dreams.iter().flat_map(|dream| &dream.ends).filter(|end| end.room == [1, 0]).collect();
    let walks = |end: &End| end.through.first() == Some(&[1, 1]) && [&end.through[..], &[end.room]].concat().windows(2).all(|two| (0..2).map(|k| (two[0][k] - two[1][k]).abs()).sum::<i64>() == 1);
    assert!(behind.iter().all(|end| walks(end)), "from room to room beside it: {behind:?}");
    let of = |byte: usize| behind.iter().filter(|end| end.took.iter().any(|took| took.byte == byte)).count();
    let shots: Vec<u8> = behind.iter().flat_map(|end| &end.took).filter(|took| took.byte == AMMO).map(|took| took.least).collect();
    println!("{behind:?}");
    assert!(!shots.is_empty() && shots.iter().all(|&shots| shots >= 5), "the door takes 5 shots, and there is a way around it: {behind:?}");
    assert_eq!(of(kill.byte), 0, "{behind:?}");
}

fn limits(frames: u64, threads: usize) -> Limits {
    Limits { frames, time: Duration::from_secs(600), threads, seed: 5, saves: BUDGET, chunk: 1_000_000 }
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

/// For whoever looks for why two worlds aren't the same.
fn what_differs(one: &World, other: &World) -> Vec<&'static str> {
    let differs = [
        ("archive", one.archive != other.archive), ("lines", one.lines != other.lines), ("tally", one.tally != other.tally), ("evidence", one.evidence != other.evidence),
        ("dreams", one.dreams != other.dreams), ("lent", one.lent != other.lent), ("roads", one.roads != other.roads), ("costs", one.costs != other.costs), ("rooms", one.rooms != other.rooms),
        ("tries", (one.tries, one.tries_for_goals, one.made) != (other.tries, other.tries_for_goals, other.made)), ("frames", (one.frames, one.dreamt) != (other.frames, other.dreamt)),
    ];
    differs.into_iter().filter(|(_, differs)| *differs).map(|(what, _)| what).collect()
}

#[test]
fn a_run_killed_anywhere_goes_on_as_if_it_never_was() {
    let (path, begun) = new_run_with_an_end("killed");
    let at_first = std::fs::read(&path).unwrap();
    // The first write comes after dreams alone, so on till there is one after tries too: dreams between two took 2M frames once, and no number of frames is sure to hold both.
    let (limits, never_killed, files) = (4..=12).step_by(2).find_map(|millions| {
        std::fs::write(&path, &at_first).unwrap();
        let limits = Limits { chunk: 1, ..limits(millions * 1_000_000, 1) };
        let (played, files) = files_during(&path, || go_on(&path, &game(), &limits).unwrap());
        println!("to {millions}M frames: {} files, the first and the last among them", files.len());
        (files.len() > 3).then_some((limits, played, files))
    }).expect("the file is written twice while the run plays");
    assert!(never_killed.tries_for_goals > begun.tries_for_goals);
    for left in &files[..files.len() - 1] {
        std::fs::write(&path, left).unwrap();
        std::fs::write(path.with_extension("run.next"), &left[..left.len() / 2]).unwrap(); // killed as it wrote
        let before = Stored::read(&path).unwrap().world;
        assert!(before.frames < never_killed.frames);
        let world = go_on(&path, &game(), &limits).unwrap();
        assert!(world == never_killed, "killed at {} frames, and other than one never killed in {:?}", before.frames, what_differs(&world, &never_killed));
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
    let new_rooms = |won: &[Goal]| won.iter().filter(|goal| matches!(goal, Goal::Stand(_))).count();
    assert_eq!(of(&|entry| if let Entry::Tried { won, .. } = entry { new_rooms(won) } else { 0 }), world.rooms.len(), "each is new once");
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
fn a_run_says_how_many_programs_played_it() {
    let folder = tempfile::tempdir().unwrap();
    let another = |since: &u64| (*since, "another".to_string());
    for (name, frames, before, told) in [("new", 0, vec![], "1"), ("looked at", 7, vec![0, 7], "2"), ("only opened", 0, vec![0], "1"), ("old", 7, vec![], "1, after whoever began it")] {
        let path = folder.path().join(name);
        begin(&path, whereabouts(), &game()).unwrap();
        let (began, mut world) = read(&path, &game()).unwrap();
        (world.frames, world.programs) = (frames, before.iter().map(another).collect());
        std::fs::remove_file(&path).unwrap();
        file::begin(&path, &began, &world).unwrap();
        for more in [100_000, 1, 200_000] {
            let world = go_on(&path, &game(), &limits(more, 1)).unwrap();
            assert!(show::programs(&world).ends_with(&format!(": {told}")), "{name}: {:?}", world.programs);
        }
    }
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
    begin(&path, whereabouts(), &game()).unwrap();
    go_on(&path, &game(), &limits(1_500_000, 1)).unwrap();
    let (began, whole) = read(&path, &game()).unwrap();
    let ids = |world: &World| world.archive.saves().map(|(id, _)| id).collect::<BTreeSet<Id>>();
    let lines = || rmp_serde::from_slice::<Opened>(&rmp_serde::to_vec_named(&whole.lines).unwrap()).unwrap();
    let way = |id: Id| std::iter::successors(Some(id), |&id| Some(whole.lines.leg(id).unwrap().parent).filter(|&id| id != Id(0)));
    let mut won = whole.clone();
    won.beaten = ids(&whole).first().copied();
    file::begin(&damaged, &began, &won).unwrap();
    assert_eq!(go_on(&damaged, &game(), &limits(whole.frames + 600_000, 4)).unwrap().frames, whole.frames, "who has won plays no more");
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
        let now = Arc::new(written.clone()).states(&pool, ids(&whole).into_iter().collect()).unwrap();
        let stay: BTreeSet<Id> = whole.archive.saves().filter(|(id, save)| now[id] == save.state).map(|(id, _)| id).collect();
        let gone: Vec<Id> = ids(&whole).difference(&stay).copied().collect();
        assert!(gone.iter().all(|&id| way(id).any(|id| pressed.contains(&id))));
        let mut world = whole.clone();
        (world.lines, world.beaten) = (written.clone(), gone.first().copied());
        file::begin(&damaged, &began, &world).unwrap();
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
            let aside = damaged.with_extension(format!("run.{}.run", whole.frames));
            std::os::unix::fs::symlink("nowhere", &aside).unwrap();
            assert!(go_on(&damaged, &game(), &limits(whole.frames + 600_000, 4)).is_err() && std::fs::read(&damaged).unwrap() == was, "no file but this has them");
            std::fs::remove_file(&aside).unwrap();
            let live = go_on(&damaged, &game(), &limits(whole.frames + 600_000, 4)).unwrap();
            assert!(std::fs::read(&aside).unwrap() == was, "the file with them stays for who looks for the fault");
            std::fs::remove_file(&aside).unwrap();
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
        let from = From { place: save.place, position: save.position, before: save.before, length: save.visit.length, state: packer.unpack(&save.state).unwrap(), by: By::Random, way: Vec::new() };
        let segment = explore(&mut console, &began.whereabouts, &mut waits_end, &listed, &from, &mut dice, |_, _, _| ()).unwrap();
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
fn a_game_over_empties_her_bag_in_the_forgetful_game_alone_and_the_same_line_wins_both() {
    let bag_after_a_game_over = |rom: &str| {
        let mut console = game_of(rom).console().unwrap();
        let [_, _, lost, ending] = great_moments(&mut console);
        assert_eq!(console.bytes(&ending, &[BOOTS, DEAD, DOOR_OPEN, HOME]), [1, 3, 1, 1], "{rom}");
        console.load(&lost).unwrap();
        [START, 0].iter().for_each(|&buttons| console.hold(buttons, 16));
        let begun_again = console.now().unwrap();
        assert!(console.byte(&begun_again, ENERGY) > 0 && listens(&mut console, &begun_again).unwrap(), "{rom}: she plays again");
        console.bytes(&begun_again, &[BOOTS, DEAD, DOOR_OPEN])
    };
    assert_eq!(["TINY_ROM", "TINY_FORGETS_ROM"].map(bag_after_a_game_over), [vec![1, 3, 1], vec![0, 0, 0]]);
}

#[test]
fn a_try_that_goes_over_a_game_over_tells_what_that_undid() {
    let bags = |rom: &str| -> BTreeSet<u8> {
        let mut console = game_of(rom).console().unwrap();
        let [dying, ..] = great_moments(&mut console).map(|state| poked(&console, &state, &[(ENERGY, 0)]));
        let start = From { place: Place::Scroll { room: [2, 2], cell: [0, 0], pushed: None }, position: [512, 480], before: None, length: 0, state: dying, by: By::Random, way: Vec::new() };
        let (mut waits_end, mut dice) = (WaitsEnd::default(), Dice::new(&[1]));
        let tries = (0..200).map(|_| explore(&mut console, &whereabouts(), &mut waits_end, &Default::default(), &start, &mut dice, |_, _, _| ()).unwrap());
        let told = tries.filter_map(|segment| segment.tried.memories).filter(|memories| memories.after[ENERGY] > 0);
        told.map(|memories| { assert_eq!(memories.room, None); memories.after[BOOTS] }).collect()
    };
    assert_eq!(["TINY_ROM", "TINY_FORGETS_ROM"].map(bags), [BTreeSet::from([1]), BTreeSet::from([0])]);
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

/// She learns in all rooms but one what presses do, and then plays there. Two rooms after each other, so that no one room's shape makes it.
#[test]
fn in_a_room_that_never_taught_her_hands_come_to_more_places_than_random_presses() {
    let path = new_run("hands");
    go_on(&path, &game(), &limits(1_500_000, 4)).unwrap();
    let (began, world) = read(&path, &game()).unwrap();
    std::fs::remove_file(path).unwrap();
    let (mut console, mut packer, mut waits_end, mut dice) = (game().console().unwrap(), Packer::new(&began.first).unwrap(), WaitsEnd::default(), Dice::new(&[1]));
    let mut goes = |save: &Save, hands: Option<Arc<Hands>>| {
        let from = From { place: save.place, position: save.position, before: save.before, length: save.visit.length, state: packer.unpack(&save.state).unwrap(), by: hands.map_or(By::Random, By::Hands), way: Vec::new() };
        explore(&mut console, &began.whereabouts, &mut waits_end, &Default::default(), &from, &mut dice, |_, _, _| ()).unwrap()
    };
    let mut rooms: BTreeMap<Point, Vec<&Save>> = BTreeMap::new();
    world.archive.saves().for_each(|(_, save)| rooms.entry(save.place.room().unwrap()).or_default().push(save));
    let mut most: Vec<Point> = rooms.keys().copied().collect();
    most.sort_by_key(|room| std::cmp::Reverse(rooms[room].len()));
    for new in &most[..2] {
        let teachers: Vec<&Save> = rooms.iter().filter(|(room, _)| *room != new).flat_map(|(_, saves)| saves).copied().collect();
        let mut lesson = Lesson::default();
        let learned = teachers.iter().cycle().find_map(|save| {
            let tried = goes(save, None);
            if tried.tried.came.contains(new) { None } else { lesson.add(&tried.presses, &tried.moves) }
        });
        let hands = Arc::new(Hands::of(learned.unwrap()).unwrap());
        let mut places = |hands: Option<Arc<Hands>>| -> usize {
            let finds = rooms[new].iter().cycle().take(200).map(|save| goes(save, hands.clone()).finds);
            finds.map(|finds| finds.iter().filter(|(place, _)| place.room() == Some(*new)).count()).sum()
        };
        let [by_hands, at_random] = [Some(hands), None].map(&mut places);
        println!("{} rooms, in {new:?} from {} savers: {by_hands} places by hands, {at_random} at random", rooms.len(), rooms[new].len());
        assert!(4 * by_hands > 5 * at_random);
    }
}

#[test]
fn half_the_tries_hold_one_button_and_the_others_change_theirs() {
    let mut console = game().console().unwrap();
    let state = enter(&mut console).unwrap();
    let (mut waits_end, mut dice) = (WaitsEnd::default(), Dice::new(&[1]));
    let start = From { place: Place::Scroll { room: [0, 0], cell: [0, 0], pushed: None }, position: [0, 0], before: None, length: 0, state, by: By::Random, way: Vec::new() };
    let start_button = PRESSES.len() - 1;
    let drawn: Vec<usize> = (0..60).map(|_| {
        let tried = explore(&mut console, &whereabouts(), &mut waits_end, &Default::default(), &start, &mut dice, |_, _, _| ()).unwrap();
        tried.presses.into_iter().filter(|&press| usize::from(press) != start_button).collect::<HashSet<u8>>().len()
    }).collect();
    let held = drawn.iter().filter(|&&buttons| buttons == 1).count();
    assert!((25..45).contains(&held), "{drawn:?}");
}

fn before_him(console: &mut Console) -> Vec<u8> {
    almost_home().into_iter().find(|&(buttons, frames)| {
        console.hold(buttons, frames);
        let state = console.now().unwrap();
        console.byte(&state, ROOM) == 1 && console.byte(&state, HEALTH) == 5
    }).unwrap();
    console.hold(0, 72); // the room scrolls in: till it stands, nobody can count where she is
    console.now().unwrap()
}

/// In the room below stands one with less health, and it is there before she is.
#[test]
fn who_walks_out_of_his_room_has_not_wounded_him() {
    const HIS_ROOM: Point = [1, 0];
    let mut console = game().console().unwrap();
    let before_him = before_him(&mut console);
    let him = Pushed { room: HIS_ROOM, number: Move::down(HEALTH), leaves: vec![(DEAD, 1, 1)], signs: Vec::new(), at: Some(0), from: None };
    let listed = Listed { hoard: Hoard(vec![fights::line(&him).unwrap().0]), pushed: vec![him] };
    let start = From { place: Place::Scroll { room: HIS_ROOM, cell: [16, 0], pushed: None }, position: [256, 0], before: None, length: 0, state: before_him.clone(), by: By::Random, way: Vec::new() };
    let (mut waits_end, mut dice) = (WaitsEnd::default(), Dice::new(&[1]));
    let (mut wounds, mut left) = (0, 0);
    for _ in 0..1_000 {
        let segment = explore(&mut console, &whereabouts(), &mut waits_end, &listed, &start, &mut dice, |_, _, _| ()).unwrap();
        console.load(&before_him).unwrap();
        let lives: Vec<Option<u8>> = segment.presses.iter().map(|&press| {
            console.hold(buttons_of(press), FRAMES_PER_STEP);
            let now = console.now().unwrap();
            (console.byte(&now, ROOM) == 1).then(|| console.byte(&now, HEALTH))
        }).collect();
        let least = |lives: &[Option<u8>]| lives.iter().flatten().min().copied().unwrap();
        left += usize::from(segment.tried.came.len() > 1);
        if let Some(held) = segment.tried.landed.get(&0) {
            wounds += 1;
            assert!(!held[0] >= least(&lives), "to {} by what the try tells, {} at least while she was there", !held[0], least(&lives));
        } else {
            assert_eq!(least(&lives[..lives.len() - 1]), 5, "wounded before the last step, and the try doesn't tell");
        }
    }
    println!("of 1000 tries {wounds} wounded him, {left} came to another room");
    assert!(wounds > 0 && left > 100);
}

/// In Metroid a false one, named 12M frames before Kraid's, hid his from everybody.
#[test]
fn a_false_number_named_first_does_not_hide_the_true_one() {
    const HIS_ROOM: Point = [1, 0];
    let mut console = game().console().unwrap();
    let before_him = before_him(&mut console);
    let named = |number, sign| Pushed { room: HIS_ROOM, number, leaves: vec![sign], signs: vec![sign], at: None, from: None };
    let listed = Listed { pushed: vec![named(Move::down(X), (BOOTS, 128, 128)), named(Move::down(HEALTH), (778, 1, 1))], ..Default::default() };
    let start = From { place: Place::Scroll { room: HIS_ROOM, cell: [16, 0], pushed: Some((Move::down(X), 1)) }, position: [256, 0], before: None, length: 0, state: before_him, by: By::Random, way: Vec::new() };
    let (mut waits_end, mut dice) = (WaitsEnd::default(), Dice::new(&[1]));
    let shown: Vec<BTreeSet<usize>> = (0..60).map(|_| {
        let segment = explore(&mut console, &whereabouts(), &mut waits_end, &listed, &start, &mut dice, |_, _, _| ()).unwrap();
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

/// What the tries that begin before somebody with five lives press when they wound him, tries learn from there; those that learned it teach nobody.
#[test]
fn presses_that_wounded_him_wound_him_oftener_and_only_random_ones_are_remembered() {
    const HIS_ROOM: Point = [1, 0];
    let mut console = game().console().unwrap();
    let before_him = before_him(&mut console);
    let mut world = World::new(console.whole_memory(&before_him), &[], 9);
    world.pushed = vec![Pushed { room: HIS_ROOM, number: Move::down(HEALTH), leaves: vec![(DEAD, 1, 1)], signs: Vec::new(), at: Some(0), from: None }];
    world.archive.rehoard(Hoard(vec![fights::line(&world.pushed[0]).unwrap().0]), Vec::new());
    let listed = Listed { hoard: world.archive.hoard.clone(), pushed: world.pushed.clone() };
    let (mut waits_end, mut dice) = (WaitsEnd::default(), Dice::new(&[1]));
    let mut tries = |by: By| {
        let place = Place::Scroll { room: HIS_ROOM, cell: [16, 0], pushed: None };
        let start = From { place, position: [256, 0], before: None, length: 0, state: before_him.clone(), by, way: Vec::new() };
        explore(&mut console, &whereabouts(), &mut waits_end, &listed, &start, &mut dice, |_, _, _| ()).unwrap()
    };
    let learned = |world: &World| fights::known(world, HIS_ROOM, &[0]).next().map(|(_, presses)| presses.iter().copied().collect::<Vec<_>>());
    let known = (0..5_000).find_map(|_| {
        world.tried(tries(By::Random).tried);
        learned(&world)
    }).expect("by then enough of them wounded him");
    let mut wounds = |by: &dyn Fn() -> By| (0..400).map(|_| tries(by())).filter(|segment| !segment.tried.landed.is_empty()).collect::<Vec<_>>();
    let (random, learned) = (wounds(&|| By::Random), wounds(&|| By::Known(known.clone())));
    println!("of 400 tries at random {} wounded him, by {known:?} {}", random.len(), learned.len());
    assert!(!random.is_empty() && 2 * learned.len() > 3 * random.len());
    assert!(learned.iter().all(|segment| segment.tried.landed_by.is_empty()));
    for segment in &random {
        console.load(&before_him).unwrap();
        let lives: Vec<u8> = segment.presses.iter().map(|&press| {
            console.hold(buttons_of(press), FRAMES_PER_STEP);
            let now = console.now().unwrap();
            if console.byte(&now, ROOM) == console.byte(&before_him, ROOM) { console.byte(&now, HEALTH) } else { u8::MAX }
        }).collect();
        let wounded_at = lives.iter().position(|left| left == lives.iter().min().unwrap()).unwrap();
        let steps = |press: u8| segment.presses[..=wounded_at].iter().filter(|its| **its == press).count();
        let by: Vec<u8> = segment.tried.landed_by.values().copied().collect();
        assert_eq!(by.iter().map(|&press| steps(press)).collect::<Vec<_>>(), [(0..PRESSES.len() as u8 - 1).map(steps).max().unwrap()], "until the last wound {by:?} was held longest");
    }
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
    let dream = Dream { room, tries: Some(0), ends: vec![End { room: [1 << 40, 0], took: Vec::new(), at: 0, through: Vec::new() }], frames: 0, seed: 0, ..Dream::default() };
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
    // Dreams come first and took 2.07M frames once: of 3M nothing was left for tries
    let played = go_on(&path, &game(), &Limits { chunk: 1, ..limits(5_000_000, 4) }).unwrap();
    assert_eq!([ROOM, ENERGY, AMMO, BOOTS, DEAD, DOOR_OPEN, HEALTH].map(|byte| played.tally.goes_with_picture(byte)), [true, false, false, false, false, false, false]);
    let (tries, for_goals) = (played.tries - world.tries, played.tries_for_goals - world.tries_for_goals);
    assert!(for_goals * 10 > tries, "{for_goals} of {tries}");
    let wished: Vec<Entry> = diary::read(&path).unwrap().map(|told| told.unwrap().1).filter(|entry| matches!(entry, Entry::Goals(_))).collect();
    assert!(wished.iter().any(|entry| entry.is_of([1 << 40, 0]) && matches!(entry, Entry::Goals(goals) if goals[0].going > 0 && goals[0].foremost.is_some())), "{wished:?}");
    let (began, world) = read(&path, &game()).unwrap();
    let mut out = Vec::new();
    show::write(&mut out, &began.first, &world, &game().console().unwrap(), &Names::default()).unwrap();
    let told = String::from_utf8(out).unwrap();
    assert!(told.contains(&format!("goal: to stand in {},0\n    in the way: only the way, for {} saves", 1_u64 << 40, world.archive.len())), "{told}");
    std::fs::remove_file(path).unwrap();
}

/// In 5 of 24 games a goal did so.
#[test]
fn a_goal_leads_somebody_to_a_room_that_nobody_stood_in() {
    let leads = |seed: i64| {
        let path = new_run("led");
        go_on(&path, &game(), &Limits { seed, ..limits(2_500_000, 1) }).unwrap();
        let mut known = HashSet::new();
        let leads = diary::read(&path).unwrap().any(|told| {
            let Entry::Tried { aim, came, .. } = told.unwrap().1 else { return false };
            let is_led = aim.is_some_and(|aim| came.contains(&aim.end) && !known.contains(&aim.end));
            known.extend(came);
            is_led
        });
        println!("seed {seed}: {} rooms, {}", known.len(), if leads { "one of them by a goal" } else { "none by a goal" });
        std::fs::remove_file(path).unwrap();
        leads
    };
    assert!((1..=24).any(leads));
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
    let newest = *world.rooms.iter().max_by_key(|(_, number)| **number).unwrap().0;
    let there: Vec<u64> = world.archive.saves().filter(|(_, save)| save.place.room() == Some(newest)).map(|(_, save)| save.at).collect();
    let ((count, shortest), (_, shortest_to_most)) = (with(&saves, &|value| value & mask != 0, byte), with(&saves, &|value| value == mask, byte));
    for line in [
        format!("live saves: {}", saves.len()), format!("rooms: {}", rooms.len()), format!("newest room: {},{}, of {} that anybody came to; {} saves are there, the oldest made {} frames ago", newest[0], newest[1], world.rooms.len(), there.len(), world.frames - there.iter().min().unwrap()), "saves with nothing: 0".to_string(),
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
    begin(&path, whereabouts(), &game()).unwrap();
    let was = std::fs::read(&path).unwrap();
    assert!(begin(&path, whereabouts(), &game()).is_err(), "a run is there already");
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
fn one_thread_and_one_seed_play_the_same_also_after_a_restart_with_hands_learned_before_and_after() {
    let (path, limits) = (new_run("same"), limits(3_000_000, 1));
    let (played, files) = files_during(&path, || go_on(&path, &game(), &limits).unwrap());
    let by_hands: Vec<u64> = diary::read(&path).unwrap().map(Result::unwrap).filter(|(_, entry)| matches!(entry, Entry::Tried { how: How::Hands, .. })).map(|(frames, _)| frames).collect();
    let is_between = |file: &&Vec<u8>| {
        std::fs::write(&path, file).unwrap();
        let written = Stored::read(&path).unwrap().world.frames;
        by_hands.iter().any(|&frames| frames < written) && by_hands.iter().any(|&frames| frames > written)
    };
    files.iter().find(is_between).expect("the file is written between two tries by hands");
    assert!(go_on(&path, &game(), &limits).unwrap() == played);
    std::fs::remove_file(path).unwrap();
}

#[test]
fn as_many_tries_go_by_hands_as_at_random_and_come_to_the_next_room_on_their_way_oftener() {
    let (path, _) = new_run_with_an_end("by-hands");
    go_on(&path, &game(), &Limits { chunk: u64::MAX, ..limits(6_000_000, 4) }).unwrap();
    let mut told = diary::read(&path).unwrap().map(Result::unwrap).filter_map(|(_, entry)| if let Entry::Tried { aim, how, came, .. } = entry { Some((aim, how, came)) } else { None }).filter(|(_, how, _)| *how != How::Known);
    let _before_she_has_hands = told.find(|(_, how, _)| *how == How::Hands);
    let (mut free, mut sent) = ([0; 2], [[0; 2]; 2]);
    for (aim, how, came) in told {
        let by_hands = how == How::Hands;
        match aim {
            None => free[usize::from(by_hands)] += 1,
            Some(Aim { next: Some(next), .. }) => sent[usize::from(by_hands)][usize::from(came.contains(&next))] += 1,
            Some(_) => assert!(!by_hands, "nobody told her hands where to go"),
        }
    }
    println!("free {free:?}, sent {sent:?}: at random and by hands, who came not and who came");
    let is_half = |[one, other]: [i32; 2]| (one - other).abs() * 5 < one + other;
    assert!(is_half(free) && is_half(sent.map(|those| those.iter().sum())));
    let share = |[not, came]: [i32; 2]| f64::from(came) / f64::from(not + came);
    assert!(share(sent[1]) > 1.2 * share(sent[0]));
    std::fs::remove_file(path).unwrap();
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
