//! What takes minutes: `tools/test daily` plays these, a landing doesn't.
use std::process::Command;

use explorer_core::clip::{film, Way};
use explorer_core::console::{FRAMES_A_SECOND, SWITCHES, TURBO};
use explorer_core::dreams::pushed;
use explorer_core::place::SCREEN;
use explorer_core::play::even_odds;
use explorer_core::run::begin_at;
use explorer_core::supplies;

use super::*;

const FRAMES_AFTER_THE_END: u32 = 18_000; // that a film shows

/// The program, in a folder where it keeps all it makes.
fn explorer(folder: &Path, does: &str) -> Command {
    let mut command = Command::new(env!("CARGO_BIN_EXE_explorer"));
    command.current_dir(folder).env("EXPLORER_HOME", folder).arg(does);
    command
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

/// The first four of these runs that were tried got home, after 29M to 46M frames.
#[test]
#[ignore = "tools/test daily"]
fn somebody_gets_home_from_switching_on() {
    let folder = tempfile::tempdir().unwrap();
    let play = |seed: u64| {
        let run = format!("{seed}.run");
        let told = ["--frames", "60000000", "--threads", "4", "--seed", &seed.to_string()];
        let said = String::from_utf8(output(explorer(folder.path(), "play").arg(game().rom).arg(&run).args(told))).unwrap();
        println!("{said}");
        assert!(!said.contains("nobody knows the buttons"), "a film begins at switching on");
        let run = folder.path().join(run);
        assert!(diary::read(&run).unwrap().any(|entry| matches!(entry.unwrap().1, Entry::Tried { how: How::Known, .. })), "some tries went by presses that hit before");
        run
    };
    assert!((0..4).map(play).any(|run| Stored::read(&run).unwrap().world.beaten.is_some()), "one of four gets home");
}

#[test]
#[ignore = "tools/test daily"]
fn a_run_that_beats_the_game_says_by_which_save_and_films_it_to_the_last_words() {
    let folder = tempfile::tempdir().unwrap();
    let mut console = game().console().unwrap();
    almost_home().iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
    let home = console.now().unwrap();
    let run = folder.path().join("m.run");
    let explorer = |path: &str, does: &str, told: &[&str]| {
        let mut command = explorer(folder.path(), does);
        command.env("PATH", path).arg(game().rom).arg("m.run").args(told);
        command
    };
    let play = ["--frames", "3000000", "--threads", "4"];
    let path = std::env::var("PATH").unwrap();
    std::fs::write(folder.path().join("m.run.buttons"), "another win's").unwrap();
    // 36 of 48 games got home in so many frames, most of them at once
    let (said, world) = (0..8).find_map(|seed| {
        let _ = std::fs::remove_file(&run);
        begin_at(&run, whereabouts(), &game(), home.clone()).unwrap();
        let said = String::from_utf8(output(&mut explorer(&path, "play", &[&play[..], &["--seed", &seed.to_string()]].concat()))).unwrap();
        println!("{said}");
        let world = Stored::read(&run).unwrap().world;
        world.beaten.is_some().then_some((said, world))
    }).expect("one of eight gets home");
    let beaten = world.beaten.unwrap();
    let news = format!("beaten by save {} at {:.2}M frames, programs that played it: 1", beaten.0, world.frames as f64 / 1e6);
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
#[ignore = "tools/test daily"]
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
    begin(&path, whereabouts(), &game()).unwrap();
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
#[ignore = "tools/test daily"]
fn a_film_of_all_there_is_begins_at_switching_on_and_one_of_the_last_seconds_ends_at_the_save() {
    let folder = tempfile::tempdir().unwrap();
    let path = folder.path().join("m.run");
    begin(&path, whereabouts(), &game()).unwrap();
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
            let asked = Asked { room: [1, 0], origins: origins(), names: names.clone(), at: 0, seed };
            scope.spawn(move || asked_often(&mut game().console().unwrap(), Learned { never_changed, lasting, things, rooms }, asked))
        }).collect();
        askings.into_iter().map(|asking| asking.join().unwrap()).collect()
    })
}

/// Not among the cases: that nobody stands before him alive and somebody holds the kill. Every copy holds it then and finds him dead, so nothing names him.
#[test]
#[ignore = "tools/test daily"]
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
    assert!(pushed(&all, |_| false).iter().map(|one| (one.room, one.number)).eq([([1, 0], Move::down(HEALTH))]), "another byte may be named by luck, but doesn't hold");
}

/// Every copy holds his kill.
#[test]
#[ignore = "tools/test daily"]
fn a_name_is_asked_again_only_of_who_lacks_some_of_what_it_leaves() {
    const KILLED: Mark = (DEAD, 1, 1);
    let times = |leaves: &[Mark]| dreams_of_the_first_boss(Some(5), false, Leaves::from([(Move::down(HEALTH), leaves.to_vec())])).iter().flat_map(|dream| &dream.again).map(|again| again.held + again.failed).sum::<u32>();
    assert_eq!(times(&[KILLED]), 0);
    assert!(times(&[KILLED, (HEALTH, 255, 255)]) > 0, "nobody holds the second");
}

/// She has one shot and the door takes five: each hit raises a number, and from the fifth on every hit opens it.
#[test]
#[ignore = "tools/test daily"]
fn a_door_that_takes_more_shots_than_she_has_is_named_by_its_hits() {
    const HITS: Move = Move { byte: 780, rises: true };
    let dreams = asked_there("TINY_ROM", [5, 1], |memory| memory[DOOR_OPEN] != 0, &[(775, 1)], &[], Leaves::new(), 12);
    let tells = |dream: &&Dream| dream.found.iter().any(|found| found.number == HITS && found.marks.contains(&(DOOR_OPEN, 1, 1)));
    let told = dreams.iter().filter(tells).count();
    assert!(told >= 4, "{told} of 12, where 15 of 24 did when this was written: {:?}", dreams.iter().map(|dream| &dream.found).collect::<Vec<_>>());
}

/// Each door takes 20 shots, she has twelve and finds no more: nobody comes to the room but by going on from where one door's hits went on to where the other's do.
#[test]
#[ignore = "tools/test daily"]
fn a_room_behind_two_doors_she_cannot_open_takes_both_doors_open() {
    const OPEN: [usize; 2] = [DOOR_OPEN, 795];
    let dreams = asked_there("TINY_TWO_DOORS_ROM", [5, 1], |memory| memory[OPEN[1]] != 0, &[(775, 12)], &[], Leaves::new(), 36);
    let behind: Vec<Vec<Thing>> = dreams.iter().flat_map(|dream| &dream.ends).filter(|end| end.room == [1, 0]).map(|end| end.took.clone()).collect();
    println!("{behind:?}");
    assert!(behind.len() >= 2, "{} of 36 dreams, where 17 of 96 did when this was written", behind.len());
    assert!(behind.iter().all(|took| OPEN.iter().all(|&byte| took.contains(&Thing { byte, bits: 1, least: 1 }))), "{behind:?}");
}

/// A name whose hit came to nothing is asked about again by the hits of other tries.
#[test]
#[ignore = "tools/test daily"]
fn a_room_behind_two_doors_whose_hits_have_names_is_come_to_in_one_asking() {
    let names = Leaves::from([(780, DOOR_OPEN), (796, 795)].map(|(hits, open)| (Move { byte: hits, rises: true }, vec![(open, 1, 1)])));
    let dreams = asked_there("TINY_TWO_DOORS_ROM", [5, 1], |memory| memory[795] != 0, &[(775, 12)], &[], names, 36);
    let behind = dreams.iter().filter(|dream| dream.ends.iter().any(|end| end.room == [1, 0])).count();
    let held = |hits: usize| dreams.iter().filter(|dream| dream.again.iter().any(|again| again.number.byte == hits && again.held > 0)).count();
    println!("{behind} of 36 behind both, the first door's hits held in {}, the second's in {}", held(796), held(780));
    assert!(held(796) >= 22, "{} of 36, where 286 of 360 did when this was written and 212 when a round asked once about each number", held(796));
}

/// The way there is open from the start, but tries from where a door went find it too.
#[test]
#[ignore = "tools/test daily"]
fn a_room_that_is_open_anyway_takes_no_door() {
    let dreams = asked_there("TINY_TWO_DOORS_ROM", [5, 6], |memory| memory[795] != 0, &[(775, 12)], &[], Leaves::new(), 12);
    let took: Vec<_> = dreams.iter().flat_map(|dream| &dream.ends).filter(|end| end.room == [2, 1]).map(|end| &end.took).collect();
    println!("{took:?}");
    let took_a_door = took.iter().filter(|took| !took.is_empty()).count();
    assert!(took.len() >= 12 && took_a_door <= 2, "{took_a_door} of {}, where 1 of 39 did when this was written and 5 of 38 when nobody asked", took.len());
}

#[test]
#[ignore = "tools/test daily"]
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

/// tiny's rooms are its true map: only this test knows them. With room for fewer saves than there are places, 2,014 here, whole rooms are given up.
#[test]
#[ignore = "tools/test daily"]
fn the_map_is_the_games_own() {
    let folder = tempfile::tempdir().unwrap();
    let path = folder.path().join("m.run");
    begin(&path, whereabouts(), &game()).unwrap();
    let world = go_on(&path, &game(), &Limits { saves: 3_000, ..limits(5_000_000, 4) }).unwrap();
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
}
