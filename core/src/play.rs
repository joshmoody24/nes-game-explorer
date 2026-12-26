//! One try: random buttons from a save, and what that found.
#![forbid(unsafe_code)]
use std::collections::VecDeque;

use anyhow::Result;
use rustc_hash::FxHashMap;
use serde::Deserialize;

use crate::console::{Console, START, TURBO};
use crate::dice::{habit_odds, nudged, Dice};
use crate::counts::{Held, Hoard, Kind};
use crate::dreams::{left, Level};
use crate::keep::Visit;
use crate::listening::{beaten_at_end, ItemsInPlay, Patience, Pickups, Refills, WaitsEnd};
use crate::news::Steps;
use crate::place::{sprite_look, Anchors, Camera, Place, Point, Whereabouts};
use crate::sign::Sign;

pub const FRAMES_PER_STEP: u32 = 4;
pub const STEPS_PER_TRY: usize = 50;
const OUTLIVED: u32 = 180; // frames
const HOARDED: u8 = 1; // the marks of bytes the try asks its news about
const ITEM: u8 = 2;

/// What one run's tries go by, all of its life.
#[derive(Deserialize)]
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
    pub game_over: Sign,
    pub milestones: Vec<(String, Sign)>,
    pub alive: Sign,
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

/// Presses by the piece whose (byte, value) memory holds (the last has none), for each button that may be held meanwhile (skills.pressed).
type Skill = Vec<(Option<(usize, u8)>, Vec<Vec<usize>>)>;

pub struct Start {
    pub place: Place,
    pub position: Point,
    /// The buttons' odds of its line, by dice.rs's table; None: even
    pub style: Option<Vec<i16>>,
    pub length: u64,
    pub state: Vec<u8>,
}

/// What the run has learned when a try begins.
#[derive(Default)]
pub struct Learned {
    pub hoard: Hoard,
    pub skills: Vec<Skill>,
    /// The milestones some try has reached already
    pub reached: Vec<String>,
}

/// What a worker's tries share.
pub struct Experience {
    news: Steps,
    waits_end: WaitsEnd,
    pub anchors: Anchors,
}

impl Experience {
    pub fn new(console: &Console) -> Self {
        Experience { news: Steps::new(console), waits_end: WaitsEnd::default(), anchors: Anchors::default() }
    }

    /// A room that once only paused may by now be where the game ends.
    pub fn new_round(&mut self) {
        self.waits_end.clear();
    }
}

pub struct Find {
    pub visit: Visit,
    pub position: Point,
    pub look: i64,
    pub state: Vec<u8>,
}

/// What a try came to.
pub struct Segment {
    pub finds: Vec<(Place, Vec<Find>)>,
    pub frames: u64,
    pub died: bool,
    pub style: Vec<i16>,
    pub anchors: Vec<(u32, Option<Point>)>,
    /// Bytes that rose while the game froze for a pickup, and to what
    pub acquired: Vec<(u32, u8)>,
    /// Item bytes that changed without one
    pub in_play: Vec<u32>,
    /// Milestones the try reached, that she outlived
    pub reached: Vec<String>,
    /// log.rs's Tried::came
    pub came: Vec<(Point, Vec<u8>)>,
    pub presses: Vec<u8>,
}

/// A button at each step.
struct Presses<'a> {
    stay: f64,
    /// Running sums of the buttons' weights
    odds: Vec<u64>,
    skills: &'a [Skill],
    button: usize,
    skill: Option<&'a Skill>,
    due: VecDeque<usize>,
}

#[derive(Clone, Copy, PartialEq)]
enum Way {
    Habits,
    EvenOdds,
    OneButtonHeld,
    Skills,
}

impl<'a> Presses<'a> {
    /// How many steps the try takes, and its presses: half of the tries by their line's odds, the other half by the ways the run adds.
    fn drawn(rules: &Rules, style: &[i16], skills: &'a [Skill], dice: &mut Dice) -> (usize, Self) {
        let stay = rules.repeat_probability - dice.share() * rules.repeat_spread;
        let steps = STEPS_PER_TRY * if dice.chance(rules.long_try_share) { rules.long_try_factor } else { 1 };
        let mut others = if rules.odd_tries { vec![Way::EvenOdds, Way::OneButtonHeld] } else { vec![] };
        others.extend((!skills.is_empty()).then_some(Way::Skills));
        let ways = others.len();
        let way = if ways == 0 { Way::Habits } else { [vec![Way::Habits; others.len()], others].concat()[dice.below(2 * ways as u64) as usize] };
        let skills = if way == Way::Skills { skills } else { &[] };
        let odds = if way == Way::Habits { habit_odds(style) } else { (1..=style.len() as u64).collect() };
        let stay = if way == Way::OneButtonHeld { 1.0 } else { stay };
        let mut presses = Presses { stay, odds, skills, button: 0, skill: None, due: VecDeque::new() };
        presses.draw(dice);
        (steps, presses)
    }

    fn draw(&mut self, dice: &mut Dice) {
        self.button = dice.drawn(&self.odds);
        self.skill = (!self.skills.is_empty() && dice.chance(0.5)).then(|| &self.skills[dice.below(self.skills.len() as u64) as usize]);
    }

    fn next(&mut self, memory: &[u8], dice: &mut Dice) -> usize {
        if let Some(press) = self.due.pop_front() {
            return press;
        }
        if !dice.chance(self.stay) {
            self.draw(dice);
        }
        let Some(skill) = self.skill else { return self.button };
        let piece = skill.iter().find(|(when, _)| when.is_none_or(|(byte, value)| memory[byte] == value));
        self.due.extend(&piece.expect("a skill's last piece has no condition").1[self.button]);
        self.due.pop_front().expect("a piece has steps")
    }
}

/// The finds of one try, by place in the order they were first kept.
#[derive(Default)]
struct Finds {
    of: Vec<(Place, Vec<Find>)>,
    at: FxHashMap<Place, usize>,
}

impl Finds {
    /// Keeps find unless a save known there, or one the try kept, beats it; the try's own that it beats go.
    fn keep(&mut self, known: &[Visit], place: Place, visit: &Visit, find: impl FnOnce() -> Find) {
        let mine = self.at.get(&place).map(|&at| &mut self.of[at].1);
        if known.iter().any(|rival| rival.beats(visit)) || mine.iter().flat_map(|finds| finds.iter()).any(|rival| rival.visit.beats(visit)) {
            return;
        }
        match mine {
            Some(finds) => {
                finds.retain(|old| !visit.beats(&old.visit));
                finds.push(find());
            }
            None => {
                self.at.insert(place, self.of.len());
                self.of.push((place, vec![find()]));
            }
        }
    }
}

/// Which of milestones, true in state, still are after 3 s without buttons, and she alive.
pub fn outlived(console: &mut Console, rules: &Rules, state: &[u8], milestones: &[&(String, Sign)]) -> Result<Vec<String>> {
    console.load(state)?;
    console.hold(0, OUTLIVED);
    let memory = console.whole_memory(&console.now()?);
    let lives = rules.alive.holds(&memory) && !rules.game_over.holds(&memory);
    Ok(milestones.iter().filter(|(_, sign)| lives && sign.holds(&memory)).map(|(name, _)| name.clone()).collect())
}

pub fn explore(console: &mut Console, rules: &Rules, known: impl Fn(&Place, &[Level]) -> Vec<Visit>, experience: &mut Experience, learned: &Learned, start: &Start, dice: &mut Dice) -> Result<Segment> {
    let (patience, whereabouts) = (&rules.patience, &rules.whereabouts);
    let (Learned { hoard, skills, reached }, start_state) = (learned, &start.state);
    let Experience { news, waits_end, anchors } = experience;
    console.load(start_state)?;
    let bytes = |items: bool| hoard.entries.iter().filter(move |entry| entry.kind == Kind::Item || !items).map(|entry| entry.byte as usize);
    news.begin(start_state, &[bytes(false).collect(), bytes(true).collect()]);
    let (mut pickups, mut items) = (Pickups::default(), ItemsInPlay::default());
    let mut held = hoard.held(news.memory());
    let mut came: Vec<(Point, Vec<u8>)> = start.place.room().map(|room| (room, hoard.levels(&held))).into_iter().collect();
    let mut refills = Refills { trusted: held.clone(), probe_frames: 0 };
    let buttons = rules.presses.len() - 1;
    let style = nudged(start.style.as_deref(), buttons, dice);
    let (steps, mut pressing) = Presses::drawn(rules, &style, skills, dice);
    let mut camera = Camera::new(whereabouts, console, start_state, start.position);
    let mut finds = Finds::default();
    let (mut idle_steps, mut died) = (0, false);
    let mut judged: Option<(Place, Held, Vec<Level>)> = None; // the last visit held against the known ones
    let (mut at, mut there) = ((start.place, Vec::new()), Vec::new()); // the place last stood at with what was left of its bosses, and the known visits like it
    let mut presses = Vec::with_capacity(steps);
    let mut state = Vec::new();
    for step in 0..steps {
        let mut press = pressing.next(news.memory(), dice);
        if pickups.starts(patience, idle_steps, step as i64) {
            press = buttons;
            camera.lose();
            idle_steps = 0;
        }
        console.hold(rules.presses[press], FRAMES_PER_STEP);
        presses.push(press as u8);
        console.save(&mut state)?;
        news.step(&state);
        idle_steps = if news.same() { idle_steps + 1 } else { 0 };
        pickups.step(console, patience, &state, step as i64, news)?;
        items.step(console, patience, &state, step as i64, news.carrying(ITEM))?;
        let memory = news.memory();
        died = died || rules.game_over.holds(memory);
        camera.step(console, &state, anchors);
        if news.touched() & HOARDED != 0 {
            held = hoard.held(memory);
        }
        let place = whereabouts.place(camera.position, camera.scroll, memory);
        let left = place.room().map_or_else(Vec::new, |room| left(&hoard.bosses, room, memory));
        if step == 0 || (place, &left) != (at.0, &at.1) {
            (at, there) = ((place, left.clone()), known(&place, &left));
        }
        if let Some(room) = place.room().filter(|room| camera.sure && !died && came.iter().all(|(known, _)| known != room)) {
            came.push((room, hoard.levels(&held)));
        }
        if camera.sure && !judged.as_ref().is_some_and(|(where_, what, of)| *where_ == place && *what == held && *of == left) && refills.hold(console, patience, &state, &held, hoard)? {
            judged = Some((place, held.clone(), left.clone()));
            let visit = Visit { held: held.clone(), left, length: start.length + step as u64 + 1 };
            finds.keep(&there, place, &visit, || Find { visit: visit.clone(), position: camera.position, look: sprite_look(memory), state: state.clone() });
        }
    }
    pickups.end(console, patience, &state, steps as i64 - 1)?;
    let changed = (steps > 1).then(|| news.changed().len());
    let (won, frames) = beaten_at_end(console, patience, &state, at.0.room(), changed, died, waits_end)?;
    if won {
        let memory = news.memory();
        let find = Find { visit: Visit { held: hoard.held(memory), left: Vec::new(), length: start.length + steps as u64 }, position: camera.position, look: sprite_look(memory), state: state.clone() };
        finds.of.push((Place::Beaten, vec![find]));
    }
    let ahead: Vec<_> = rules.milestones.iter().filter(|(name, sign)| !reached.contains(name) && sign.holds(news.memory())).collect();
    let (reached, stood) = if ahead.is_empty() { (Vec::new(), 0) } else { (outlived(console, rules, &state, &ahead)?, OUTLIVED) };
    Ok(Segment {
        finds: finds.of,
        frames: steps as u64 * u64::from(FRAMES_PER_STEP) + pickups.probe_frames + items.probe_frames + refills.probe_frames + frames + u64::from(stood),
        died,
        style,
        anchors: camera.new_anchors,
        acquired: pickups.acquired,
        in_play: items.in_play.into_iter().collect(),
        reached,
        came,
        presses,
    })
}
