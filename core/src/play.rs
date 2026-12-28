//! One try: random buttons from a save, and what that found.
#![forbid(unsafe_code)]
use anyhow::Result;
use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::console::{Console, START, TURBO};
use crate::dice::{habit_odds, nudged, Dice};
use crate::counts::{Held, Hoard, Kind};
use crate::dreams::Boss;
use crate::keep::Visit;
use crate::listening::{beaten_at_end, listens, start_leads_on, ItemsInPlay, Patience, Pickups, Refills, WaitsEnd};
use crate::news::Steps;
use crate::place::{sprite_look, Camera, Place, Point, Whereabouts};

pub const FRAMES_PER_STEP: u32 = 4;
pub const STEPS_PER_TRY: usize = 50;
const HOARDED: u8 = 1; // the marks of bytes the try asks its news about
const ITEM: u8 = 2;

/// What one run's tries go by, all of its life.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Rules {
    /// The buttons of every press a step can make; random play picks from all but the last, START
    pub presses: Vec<u16>,
    pub odd_tries: bool,
    pub repeat_probability: f64,
    pub repeat_spread: f64,
    pub long_try_share: f64,
    pub long_try_factor: usize,
    pub patience: Patience,
    pub whereabouts: Whereabouts,
}

impl Rules {
    /// Presses for a try at even odds, each button held as briefly as a try ever holds them: saves rarely press what their line never needed.
    pub fn even_odds(&self, dice: &mut Dice, steps: usize) -> Vec<u8> {
        let buttons = self.presses.iter().filter(|&press| press & TURBO == 0 && *press != START).count() as u64;
        let mut presses = vec![dice.below(buttons) as u8];
        while presses.len() < steps {
            let last = presses[presses.len() - 1];
            presses.push(if dice.chance(self.repeat_probability - self.repeat_spread) { last } else { dice.below(buttons) as u8 });
        }
        presses
    }
}

pub struct Start {
    pub place: Place,
    pub position: Point,
    /// archive.rs's Save::before
    pub before: Option<Point>,
    /// The buttons' odds of its line, by dice.rs's table; None: even
    pub style: Option<Vec<i16>>,
    pub length: u64,
    pub state: Vec<u8>,
}

/// What the run has learned when a try begins.
#[derive(Default)]
pub struct Learned {
    pub hoard: Hoard,
    pub bosses: Vec<Boss>,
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

/// The spot she is on, whatever a boss's health there, and at which length of her line she came to it.
pub struct Stay {
    spot: Place,
    since: u64,
}

impl Stay {
    fn begun(place: Place, length: u64) -> Self {
        Stay { spot: place.without_health(), since: length }
    }

    fn step(&mut self, place: Place, length: u64) {
        if place.without_health() != self.spot {
            *self = Stay::begun(place, length);
        }
    }

    /// Whether she was there at that length already, and on no other spot since.
    pub fn holds(&self, place: Place, length: u64) -> bool {
        place.without_health() == self.spot && length >= self.since
    }
}

/// What a try came to.
pub struct Segment {
    pub finds: Vec<(Place, Vec<Find>)>,
    pub frames: u64,
    pub style: Vec<i16>,
    pub way: Way,
    /// Bytes that rose while the game froze for a pickup, and to what
    pub acquired: Vec<(u32, u8)>,
    /// Item bytes that changed without one
    pub in_play: Vec<u32>,
    /// world.rs's Tried::came
    pub came: Vec<Point>,
    /// world.rs's Tried::won
    pub won: Held,
    /// As it ended
    pub stay: Stay,
    pub presses: Vec<u8>,
}

/// A button at each step.
struct Presses {
    way: Way,
    stay: f64,
    /// Running sums of the buttons' weights
    odds: Vec<u64>,
    button: usize,
}

/// How a try draws its buttons.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub enum Way {
    Habits,
    EvenOdds,
    OneButtonHeld,
}

impl Presses {
    /// How many steps the try takes, and its presses: by its line's odds, but of a run with odd tries half by the other ways.
    fn drawn(rules: &Rules, style: &[i16], dice: &mut Dice) -> (usize, Self) {
        let stay = rules.repeat_probability - dice.share() * rules.repeat_spread;
        let steps = STEPS_PER_TRY * if dice.chance(rules.long_try_share) { rules.long_try_factor } else { 1 };
        let way = if rules.odd_tries { [Way::Habits, Way::Habits, Way::EvenOdds, Way::OneButtonHeld][dice.below(4) as usize] } else { Way::Habits };
        let odds = if way == Way::Habits { habit_odds(style) } else { (1..=style.len() as u64).collect() };
        let stay = if way == Way::OneButtonHeld { 1.0 } else { stay };
        let button = dice.drawn(&odds);
        (steps, Presses { way, stay, odds, button })
    }

    fn next(&mut self, dice: &mut Dice) -> usize {
        if !dice.chance(self.stay) {
            self.button = dice.drawn(&self.odds);
        }
        self.button
    }
}

/// The finds of one try, by place in the order they were first kept.
#[derive(Default)]
struct Finds {
    of: Vec<(Place, Vec<Find>)>,
    at: FxHashMap<Place, usize>,
}

impl Finds {
    /// Keeps find unless one of the try's beats it; those that it beats go. Whether the archive wants it is asked once, at the try's end: each question there has
    /// to wait for whoever writes.
    fn keep(&mut self, place: Place, visit: &Visit, find: impl FnOnce() -> Find) -> bool {
        let mine = self.at.get(&place).map(|&at| &mut self.of[at].1);
        if mine.iter().flat_map(|finds| finds.iter()).any(|rival| rival.visit().beats(visit)) {
            return false;
        }
        match mine {
            Some(finds) => {
                finds.retain(|old| !visit.beats(&old.visit()));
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
    let (Learned { hoard, bosses }, start_state) = (learned, &start.state);
    let Experience { news, waits_end } = experience;
    console.load(start_state)?;
    let bytes = |items: bool| hoard.0.iter().filter(move |entry| entry.kind == Kind::Item || !items).map(|entry| entry.byte as usize);
    news.begin(start_state, &[bytes(false).collect(), bytes(true).collect()]);
    let (mut pickups, mut items) = (Pickups::default(), ItemsInPlay::default());
    let mut held = hoard.held(news.memory());
    // A place tells one of its room's healths, in each try by dice which: a false one that lasts would hide the true one for good.
    let mut bosses = bosses.clone();
    dice.shuffle(&mut bosses);
    let mut came: Vec<Point> = start.place.room().into_iter().collect();
    let mut rooms = Rooms { now: start.place.room(), before: start.before };
    let mut stay = Stay::begun(start.place, start.length);
    let (at_start, mut won) = (held.clone(), vec![0; held.len()]);
    let mut refills = Refills { trusted: held.clone(), probe_frames: 0 };
    let buttons = rules.presses.len() - 1;
    let style = nudged(start.style.as_deref(), buttons, dice);
    let (steps, mut pressing) = Presses::drawn(rules, &style, dice);
    let mut camera = Camera::new(whereabouts, console, start_state, start.position);
    let mut finds = Finds::default();
    let (mut idle_steps, mut probe_frames) = (0, 0);
    let mut judged: Option<(Place, Held)> = None; // the last visit held against the others
    let mut at = start.place; // the place last stood at
    let mut presses = Vec::with_capacity(steps);
    let mut state = Vec::new();
    for step in 0..steps {
        let mut press = pressing.next(dice);
        if pickups.starts(patience, idle_steps, step as i64) {
            press = buttons;
            idle_steps = 0;
            let (leads_on, frames) = start_leads_on(console, patience, &state)?;
            probe_frames += frames;
            if leads_on {
                camera.lose();
            }
        }
        console.hold(rules.presses[press], FRAMES_PER_STEP);
        presses.push(press as u8);
        console.save(&mut state)?;
        news.step(&state);
        idle_steps = if news.same() { idle_steps + 1 } else { 0 };
        pickups.step(console, patience, &state, step as i64, news)?;
        items.step(console, patience, &state, step as i64, news.carrying(ITEM))?;
        let memory = news.memory();
        camera.step(console, &state);
        if news.touched() & HOARDED != 0 {
            held = hoard.held(memory);
        }
        let place = whereabouts.place(camera.position, camera.scroll, memory, &bosses);
        at = place;
        let length = start.length + step as u64 + 1;
        if let Some(room) = place.room().filter(|_| camera.sure()) {
            stay.step(place, length);
            rooms.enter(room);
            if !came.contains(&room) {
                came.push(room);
            }
        }
        if camera.sure() && !judged.as_ref().is_some_and(|(where_, what)| *where_ == place && *what == held) && refills.hold(console, patience, &state, &held, hoard)? {
            judged = Some((place, held.clone()));
            if place.room().is_some() {
                won.iter_mut().zip(held.iter().zip(&at_start)).filter(|(_, (now, before))| now > before).for_each(|(won, (now, before))| *won |= now & !before);
            }
            let visit = Visit { held: held.clone(), length };
            finds.keep(place, &visit, || Find { held: held.clone(), length: visit.length, position: camera.position, before: rooms.before, look: sprite_look(memory), state: state.clone() });
        }
    }
    pickups.end(console, patience, &state, steps as i64 - 1)?;
    let changed = (steps > 1).then(|| news.changed().len());
    let (is_beaten, frames) = beaten_at_end(console, patience, &state, at.room(), changed, waits_end)?;
    let end = if is_beaten {
        Some(Place::Beaten)
    } else if camera.is_lost() {
        probe_frames += patience.probe_frames();
        listens(console, patience, &state)?.then_some(Place::Lost)
    } else {
        None
    };
    if let Some(place) = end {
        let memory = news.memory();
        let find = Find { held: hoard.held(memory), length: start.length + steps as u64, position: camera.position, before: rooms.before, look: sprite_look(memory), state: state.clone() };
        finds.of.push((place, vec![find]));
    }
    Ok(Segment {
        finds: finds.of,
        frames: steps as u64 * u64::from(FRAMES_PER_STEP) + pickups.probe_frames + items.probe_frames + refills.probe_frames + probe_frames + frames,
        style,
        way: pressing.way,
        acquired: pickups.acquired,
        in_play: items.in_play.into_iter().collect(),
        came,
        won,
        stay,
        presses,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::dreams::Move;

    #[test]
    fn who_was_on_the_last_spot_all_along_from_a_step_on_has_stayed_since() {
        let place = |room, cell, health| Place::Scroll { room: [room, 0], cell: [cell, 0], health: Some((Move::down(1), health)) };
        let stay = |way: &[Place]| {
            let mut stay = Stay::begun(place(0, 0, 9), 10);
            (11..).zip(way).for_each(|(length, &at)| stay.step(at, length));
            stay
        };
        let [here, hurt, there, next_door] = [place(0, 0, 9), place(0, 0, 8), place(0, 1, 9), place(1, 0, 9)];
        assert!([&[][..], &[here, hurt, here]].iter().all(|way| stay(way).holds(here, 10)), "a boss's health is no other spot");
        assert!([there, next_door].iter().all(|&other| !stay(&[here, other]).holds(here, 10)));
        let went_and_came_back = stay(&[there, there, here, here]);
        assert!(!went_and_came_back.holds(here, 10) && !went_and_came_back.holds(there, 11));
        assert!(went_and_came_back.holds(here, 13) && went_and_came_back.holds(hurt, 14));
    }

    #[test]
    fn the_room_before_is_the_last_other_one_however_often_she_goes_there_and_back() {
        let before = |line: &[i64]| {
            let mut rooms = Rooms { now: Some([line[0], 0]), before: None };
            line.iter().for_each(|&room| rooms.enter([room, 0]));
            rooms.before.map(|room| room[0])
        };
        assert_eq!([&[1][..], &[1, 1], &[1, 2, 2], &[1, 2, 1], &[1, 2, 1, 3], &[1, 2, 3, 2]].map(before), [None, None, Some(1), Some(2), Some(1), Some(3)]);
    }
}
