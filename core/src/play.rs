//! One try: random buttons from a save, and what that found.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;

use anyhow::Result;
use rustc_hash::FxHashMap;
use serde::Deserialize;

use crate::console::{Console, START, TURBO};
use crate::dice::Dice;
use crate::counts::{Held, Hoard, Memories};
use crate::dreams::Pushed;
use crate::fights;
use crate::keep::Visit;
use crate::listening::{beaten_at_end, listens, start_leads_on, Patience, Refills, WaitsEnd};
use crate::news::Steps;
use crate::place::{sprite_look, Camera, Place, Point, Whereabouts};

pub const FRAMES_PER_STEP: u32 = 4;
pub const STEPS_PER_TRY: usize = 50;

/// What one run's tries go by, all of its life.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Rules {
    /// The buttons of every press a step can make; random play picks from all but the last, START
    pub presses: Vec<u16>,
    pub repeat_probability: f64,
    pub repeat_spread: f64,
    pub long_try_share: f64,
    pub long_try_factor: usize,
    pub patience: Patience,
    pub whereabouts: Whereabouts,
}

impl Rules {
    /// Presses at even odds, but for START and those tapped (TURBO)
    pub fn even_odds(&self, dice: &mut Dice, steps: usize) -> Vec<u8> {
        self.briefly_held(dice, steps, self.presses.iter().filter(|&press| press & TURBO == 0 && *press != START).count())
    }

    /// Of so many of the first presses each at even odds, and held as briefly as a try ever holds them.
    pub fn briefly_held(&self, dice: &mut Dice, steps: usize, buttons: usize) -> Vec<u8> {
        drawn(dice, steps, buttons, self.repeat_probability - self.repeat_spread)
    }

    /// The presses of a try. Half of all tries hold one button to the end: that wins fights, and changing them opens doors.
    fn of_a_try(&self, dice: &mut Dice) -> Vec<u8> {
        let steps = STEPS_PER_TRY * if dice.chance(self.long_try_share) { self.long_try_factor } else { 1 };
        let stay = if dice.chance(0.5) { 1.0 } else { self.repeat_probability - dice.share() * self.repeat_spread };
        drawn(dice, steps, self.presses.len() - 1, stay)
    }
}

/// A button for each step, each of buttons as likely; stay: the odds that the last one is held on.
fn drawn(dice: &mut Dice, steps: usize, buttons: usize, stay: f64) -> Vec<u8> {
    let mut press = dice.below(buttons as u64) as u8;
    (0..steps).map(|step| {
        if step > 0 && !dice.chance(stay) {
            press = dice.below(buttons as u64) as u8;
        }
        press
    }).collect()
}

pub struct Start {
    pub place: Place,
    pub position: Point,
    /// archive.rs's Save::before
    pub before: Option<Point>,
    pub length: u64,
    pub state: Vec<u8>,
}

/// What the run has learned when a try begins.
#[derive(Default)]
pub struct Learned {
    pub hoard: Hoard,
    pub pushed: Vec<Pushed>,
}

/// What a worker's tries share.
pub struct Experience {
    news: Steps,
    waits_end: WaitsEnd,
}

impl Experience {
    pub fn new(console: &Console) -> Self {
        Experience { news: Steps::new(console), waits_end: WaitsEnd::default() }
    }

    /// A room that once only paused may by now be where the game ends.
    pub fn new_round(&mut self) {
        self.waits_end.clear();
    }
}

/// S: its state, packed or not
pub struct Find<S = Vec<u8>> {
    pub held: Held,
    pub length: u64,
    pub position: Point,
    /// archive.rs's Save::before
    pub before: Option<Point>,
    pub look: i64,
    pub state: S,
}

impl<S> Find<S> {
    pub fn visit(&self) -> Visit {
        Visit { held: self.held.clone(), length: self.length }
    }

    pub fn with<T>(self, change: impl FnOnce(S) -> Result<T>) -> Result<Find<T>> {
        let Find { held, length, position, before, look, state } = self;
        Ok(Find { held, length, position, before, look, state: change(state)? })
    }
}

/// What a try came to.
pub struct Segment {
    pub finds: Vec<(Place, Vec<Find>)>,
    pub frames: u64,
    /// world.rs's Tried::came
    pub came: Vec<Point>,
    /// world.rs's Tried
    pub began: Held,
    pub most: Held,
    pub landed: BTreeMap<usize, Held>,
    pub presses: Vec<u8>,
    /// world.rs's Tried
    pub memories: Option<Memories>,
}

/// The finds of one try, by place in the order they were first kept.
#[derive(Default)]
struct Finds {
    of: Vec<(Place, Vec<Find>)>,
    at: FxHashMap<Place, usize>,
}

impl Finds {
    /// Keeps find unless one of the try's replaces it; those that it replaces go. Whether the archive wants it is asked once, at the try's end: each question there has
    /// to wait for whoever writes.
    fn keep(&mut self, hoard: &Hoard, place: Place, visit: &Visit, find: impl FnOnce() -> Find) -> bool {
        let mine = self.at.get(&place).map(|&at| &mut self.of[at].1);
        if mine.iter().flat_map(|finds| finds.iter()).any(|rival| rival.visit().replaces(visit, hoard)) {
            return false;
        }
        match mine {
            Some(finds) => {
                finds.retain(|old| !visit.replaces(&old.visit(), hoard));
                finds.push(find());
            }
            None => {
                self.at.insert(place, self.of.len());
                self.of.push((place, vec![find()]));
            }
        }
        true
    }
}

/// The room she is in, and the other she was in last before
struct Rooms {
    now: Option<Point>,
    before: Option<Point>,
}

impl Rooms {
    fn enter(&mut self, room: Point) {
        if self.now != Some(room) {
            self.before = self.now.replace(room);
        }
    }
}

pub fn explore(console: &mut Console, rules: &Rules, experience: &mut Experience, learned: &Learned, start: &Start, dice: &mut Dice) -> Result<Segment> {
    let (patience, whereabouts) = (&rules.patience, &rules.whereabouts);
    let (Learned { hoard, pushed }, start_state) = (learned, &start.state);
    let Experience { news, waits_end } = experience;
    console.load(start_state)?;
    news.begin(start_state, hoard.0.iter().map(|entry| entry.byte));
    let before = news.memory().to_vec();
    let mut held = hoard.held(&before);
    // A place tells one of its room's numbers, in each try by dice which: a false one that lasts would hide the true one for good.
    let mut pushed = pushed.clone();
    dice.shuffle(&mut pushed);
    let mut came: Vec<Point> = start.place.room().into_iter().collect();
    let mut rooms = Rooms { now: start.place.room(), before: start.before };
    let (began, mut most) = (held.clone(), held.clone());
    let numbers: Vec<usize> = start.place.room().into_iter().flat_map(|room| fights::numbers(&learned.pushed, hoard, room)).map(|(k, ..)| k).collect();
    let mut landed: BTreeMap<usize, Held> = BTreeMap::new();
    let mut refills = Refills { trusted: held.clone(), probe_frames: 0 };
    let mut presses = rules.of_a_try(dice);
    let steps = presses.len();
    let mut camera = Camera::new(whereabouts, console, start_state, start.position);
    let mut finds = Finds::default();
    let (mut idle_steps, mut probe_frames) = (0, 0);
    let mut judged: Option<(Place, Held)> = None; // the last visit held against the others
    let mut at = start.place; // the place last stood at
    let mut state = Vec::new();
    for (step, press) in presses.iter_mut().enumerate() {
        if idle_steps >= patience.idle_steps {
            *press = (rules.presses.len() - 1) as u8;
            idle_steps = 0;
            let (leads_on, frames) = start_leads_on(console, patience, &state)?;
            probe_frames += frames;
            if leads_on {
                camera.lose();
            }
        }
        console.hold(rules.presses[usize::from(*press)], FRAMES_PER_STEP);
        console.save(&mut state)?;
        news.step(&state);
        idle_steps = if news.same() { idle_steps + 1 } else { 0 };
        let memory = news.memory();
        camera.step(console, &state);
        if news.touched() {
            held = hoard.held(memory);
        }
        let place = whereabouts.place(camera.position, camera.scroll, memory, &pushed);
        at = place;
        let length = start.length + step as u64 + 1;
        if let Some(room) = place.room().filter(|_| camera.sure()) {
            rooms.enter(room);
            if !came.contains(&room) {
                came.push(room);
            }
        }
        if camera.sure() && !judged.as_ref().is_some_and(|(where_, what)| *where_ == place && *what == held) && refills.hold(console, patience, &state, &held, hoard)? {
            judged = Some((place, held.clone()));
            if place.room().is_some() {
                hoard.0.iter().zip(&held).zip(&mut most).for_each(|((entry, now), most)| *most = if entry.is_amount() { *now.max(most) } else { *most | now });
            }
            for &k in numbers.iter().filter(|_| place.room() == start.place.room()) {
                if held[k] > landed.get(&k).unwrap_or(&began)[k] {
                    landed.insert(k, held.clone());
                }
            }
            let visit = Visit { held: held.clone(), length };
            finds.keep(hoard, place, &visit, || Find { held: held.clone(), length: visit.length, position: camera.position, before: rooms.before, look: sprite_look(memory), state: state.clone() });
        }
    }
    let changed = (steps > 1).then(|| news.changed().len());
    let (is_beaten, frames) = beaten_at_end(console, patience, &state, at.room(), changed, waits_end)?;
    let memory = news.memory();
    if is_beaten {
        let find = Find { held: hoard.held(memory), length: start.length + steps as u64, position: camera.position, before: rooms.before, look: sprite_look(memory), state: state.clone() };
        finds.of.push((Place::Beaten, vec![find]));
    }
    let still_plays = is_beaten || !camera.is_lost() || {
        probe_frames += patience.probe_frames();
        listens(console, patience, &state)?
    };
    let memories = still_plays.then(|| Memories { before, after: memory.to_vec(), room: at.room().filter(|_| camera.sure()) });
    Ok(Segment {
        finds: finds.of,
        frames: steps as u64 * u64::from(FRAMES_PER_STEP) + refills.probe_frames + probe_frames + frames,
        came,
        began,
        most,
        landed,
        presses,
        memories,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::{Entry, Kind};

    #[test]
    fn the_room_before_is_the_last_other_one_however_often_she_goes_there_and_back() {
        let before = |line: &[i64]| {
            let mut rooms = Rooms { now: Some([line[0], 0]), before: None };
            line.iter().for_each(|&room| rooms.enter([room, 0]));
            rooms.before.map(|room| room[0])
        };
        assert_eq!([&[1][..], &[1, 1], &[1, 2, 2], &[1, 2, 1], &[1, 2, 1, 3], &[1, 2, 3, 2]].map(before), [None, None, Some(1), Some(2), Some(1), Some(3)]);
    }

    #[test]
    fn a_try_keeps_a_find_unless_one_of_its_own_at_that_place_makes_it_unnecessary() {
        let hoard = Hoard(vec![Entry { byte: 0, mask: 255, kind: Kind::Proven }]);
        let mut finds = Finds::default();
        let mut keep = |cell, amount, length| {
            let visit = Visit { held: vec![amount], length };
            let find = Find { held: vec![amount], length, position: [0, 0], before: None, look: 0, state: Vec::new() };
            finds.keep(&hoard, Place::Scroll { room: [0, 0], cell: [cell, 0], pushed: None }, &visit, || find)
        };
        assert_eq!([(1, 1, 3), (1, 1, 5), (1, 2, 9), (2, 1, 5), (1, 1, 1)].map(|(cell, amount, length)| keep(cell, amount, length)), [true, false, true, true, false]);
        assert_eq!(finds.of.iter().map(|(_, finds)| finds.iter().map(|find| find.length).collect()).collect::<Vec<Vec<u64>>>(), [vec![9], vec![5]]);
    }

    #[test]
    fn even_odds_press_all_that_is_neither_tapped_nor_start() {
        let settings = crate::game::settings(crate::player::Player::default(), true, 1).to_string();
        let rules = serde_json::from_str::<crate::run::Settings>(&settings).unwrap().rules;
        let mut pressed: Vec<u16> = rules.even_odds(&mut Dice::new(&[1]), 20_000).into_iter().map(|press| rules.presses[usize::from(press)]).collect();
        pressed.sort_unstable();
        pressed.dedup();
        assert!(pressed.iter().all(|press| press & TURBO == 0 && *press != START));
        assert_eq!(pressed.len() + 1, rules.presses.iter().filter(|&press| press & TURBO == 0).count());
    }
}
