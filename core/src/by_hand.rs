//! DIAGNOSTIC, NEVER TO LAND. The true need at one corridor of Metroid, typed by hand: does she get on sooner if she knows it? This module knows all that is typed.
//! $NEED_ENERGY: who goes reads it in place of what dreams took to come behind the corridor; unset: as on main. $INSIST=1: toward there only who holds as much goes, while
//! anybody does. $HAND_LOG: a file that gets what was counted so far, every 5M frames.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::io::Write;
use std::sync::{LazyLock, Mutex};

use rustc_hash::FxHashMap;

use crate::archive::Save;
use crate::goals::{Aim, Sent};
use crate::lend::{End, Thing};
use crate::lines::Id;
use crate::place::Point;
use crate::world::World;

pub const CORRIDOR: Point = [3, -3];
pub const BEHIND: Point = [2, -3];
const ENERGY: usize = 263; // in tens, a digit in each half of the byte
const ENOUGH_TO_COME_IN: u8 = 0x29;
const ROOMS_AT_THE_START: u32 = 463;
const A_LINE_EVERY: u64 = 5_000_000;

static NEED: LazyLock<Option<u8>> = LazyLock::new(|| {
    let energy: u32 = std::env::var("NEED_ENERGY").ok()?.parse().expect("NEED_ENERGY is a number");
    Some(u8::from_str_radix(&(energy / 10).to_string(), 16).expect("at most 990"))
});
static INSIST: LazyLock<bool> = LazyLock::new(|| std::env::var("INSIST").is_ok_and(|told| told == "1"));
/// With how much energy each line came into the corridor, by the first save it made there
static CAME_IN_WITH: LazyLock<Mutex<FxHashMap<Id, u8>>> = LazyLock::new(Default::default);
static COUNTED: LazyLock<Mutex<Counted>> = LazyLock::new(Default::default);

pub fn energy(world: &World, save: &Save) -> u8 {
    world.archive.hoard.of_byte(&save.visit.held, ENERGY)
}

/// What the dream came there by, as who goes reads it.
pub fn as_typed(end: &End) -> End {
    let took = NEED.filter(|_| end.room == BEHIND).map(|least| vec![Thing { byte: ENERGY, bits: 255, least }]);
    End { took: took.unwrap_or_else(|| end.took.clone()), ..end.clone() }
}

pub fn insists(world: &World, end: Point) -> bool {
    *INSIST && end == BEHIND && world.archive.saves().any(|(_, save)| may_go(world, save))
}

/// She has as much, or had when she came into the corridor: crossing it takes some.
pub fn may_go(world: &World, save: &Save) -> bool {
    let came_in_with = || {
        let by = save.came_in.as_ref().filter(|_| save.place.room() == Some(CORRIDOR))?.by;
        CAME_IN_WITH.lock().expect("a thread died").get(&by).copied()
    };
    NEED.is_none_or(|need| energy(world, save) >= need || came_in_with().is_some_and(|had| had >= need))
}

/// Of a save that the archive took.
pub fn made(world: &World, id: Id, from: &Save, save: &Save) {
    if save.place.room() == Some(CORRIDOR) && from.place.room() != Some(CORRIDOR) {
        CAME_IN_WITH.lock().expect("a thread died").insert(id, energy(world, save));
    }
}

/// Since the program began. Energy by its hundreds
#[derive(Default)]
struct Counted {
    told_at: u64,
    /// Tries toward the room behind the corridor, by who sent them, where they began, and with how much; and how many of them by whoever has enough to come in
    toward: BTreeMap<(&'static str, String), u64>,
    enough: BTreeMap<&'static str, [u64; 2]>,
    /// Tries that came into a room from another: [all, those with a save there that was kept], and with how much the best of these
    came: BTreeMap<String, ([u64; 2], BTreeMap<u8, u64>)>,
}

/// A try ended, and its saves that were kept are in the archive.
pub fn tried(world: &World, from: &Save, aim: &Option<Aim>, came: &[Point], kept: &[Id]) {
    let Some(file) = std::env::var_os("HAND_LOG") else { return };
    let mut counted = COUNTED.lock().expect("a thread died");
    let hers = energy(world, from);
    if let Some(aim) = aim.as_ref().filter(|aim| aim.end == BEHIND) {
        let by = if aim.sent == Sent::ByPlan { "plan" } else { "price" };
        *counted.toward.entry((by, format!("{}00", hers >> 4))).or_default() += 1;
        let enough = counted.enough.entry(by).or_default();
        *enough = [enough[0] + 1, enough[1] + u64::from(hers >= ENOUGH_TO_COME_IN)];
    }
    let saves: Vec<&Save> = kept.iter().filter_map(|&id| world.archive.find(id)).collect();
    let is_watched = |room: &Point| ((0..=5).contains(&room[0]) && room[1] == CORRIDOR[1]) || world.rooms.get(room).is_some_and(|&number| number >= ROOMS_AT_THE_START);
    for room in came.iter().filter(|room| Some(**room) != from.place.room() && is_watched(room)) {
        let most = saves.iter().filter(|save| save.place.room() == Some(*room)).map(|save| energy(world, save)).max();
        let (tries, with) = counted.came.entry(format!("{},{}", room[0], room[1])).or_default();
        *tries = [tries[0] + 1, tries[1] + u64::from(most.is_some())];
        most.into_iter().for_each(|most| *with.entry(most >> 4).or_default() += 1);
    }
    if world.frames >= counted.told_at + A_LINE_EVERY {
        counted.told_at = world.frames;
        let toward: BTreeMap<String, u64> = counted.toward.iter().map(|((by, energy), many)| (format!("{by} {energy}"), *many)).collect();
        let line = serde_json::json!({ "at": world.frames, "toward [all, with 290+]": counted.enough, "by energy": toward, "came in [all, kept], energy in hundreds": counted.came });
        let told = std::fs::File::options().create(true).append(true).open(file).and_then(|mut file| writeln!(file, "{line}"));
        told.expect("HAND_LOG can't be written");
    }
}
