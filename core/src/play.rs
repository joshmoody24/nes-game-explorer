//! One try: random buttons from a save, and what that found (explorers.explore says why each rule is as it is).
#![forbid(unsafe_code)]
use std::collections::VecDeque;

use anyhow::Result;
use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::dice::{habit_odds, nudged, Dice};
use crate::keep::{Known, Visit};
use crate::listening::{beaten_at_end, ItemsInPlay, Patience, Pickups, Refills, WaitsEnd};
use crate::news::Steps;
use crate::place::{position_of, sprite_look, Anchors, Camera, Place, Point, Whereabouts};
use crate::sign::Sign;

pub const FRAMES_PER_STEP: u32 = 4;
const STEPS_PER_TRY: usize = 50;
const HOARDED: u8 = 1; // the marks of bytes the try asks its news about
const ITEM: u8 = 2;

/// What one run's tries go by, all of its life.
#[derive(Deserialize)]
pub struct Rules {
    /// The buttons of every press a step can make; random play picks from all but the last, START
    pub presses: Vec<u16>,
    odd_tries: bool,
    pub repeat_probability: f64,
    pub repeat_spread: f64,
    long_try_share: f64,
    long_try_factor: usize,
    pub patience: Patience,
    pub whereabouts: Whereabouts,
    game_over: Sign,
    milestones: Vec<(String, Sign)>,
    /// Bytes whose every change is noted, for graders
    watched: Vec<usize>,
}

/// The bytes worth hoarding (hoard.py).
#[derive(Deserialize)]
pub struct Hoard(Vec<Hoarded>);

#[derive(Deserialize)]
struct Hoarded {
    byte: usize,
    mask: u8,
    scale: f64,
    item: bool,
    proven: bool,
}

impl Hoard {
    pub fn held(&self, memory: &[u8]) -> Vec<f64> {
        self.0.iter().map(|entry| f64::from(memory[entry.byte] & entry.mask) / entry.scale).collect()
    }

    pub fn proven(&self) -> impl Iterator<Item = usize> + '_ {
        self.0.iter().enumerate().filter(|(_, entry)| entry.proven).map(|(k, _)| k)
    }
}

/// Presses by the piece whose (byte, value) memory holds (the last has none), for each button that may be held meanwhile (skills.pressed).
type Skill = Vec<(Option<(usize, u8)>, Vec<Vec<usize>>)>;

#[derive(Deserialize)]
pub struct Start {
    pub place: Place,
    pub position: Option<Point>,
    /// The buttons' odds of its line, by dice.rs's table; None: even
    pub style: Option<Vec<i16>>,
    pub length: u64,
    #[serde(skip)]
    pub state: Vec<u8>,
}

/// What the run has learned when a try begins.
#[derive(Deserialize)]
pub struct Learned {
    hoard: Hoard,
    skills: Vec<Skill>,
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
}

#[derive(Serialize)]
pub struct Find {
    pub held: Vec<f64>,
    pub length: u64,
    pub position: Point,
    pub look: i64,
    #[serde(skip)]
    pub state: Vec<u8>,
}

#[derive(Serialize)]
pub struct Reached {
    name: String,
    step: usize,
    /// For how many steps
    held: usize,
    /// Whether it still was at the try's end
    lasted: bool,
    #[serde(skip)]
    pub state: Vec<u8>,
}

/// explorers.Segment.
#[derive(Serialize)]
pub struct Segment {
    pub finds: Vec<(Place, Vec<Find>)>,
    frames: u64,
    gaps: Vec<usize>,
    died: bool,
    style: Vec<i16>,
    anchors: Vec<(u32, Option<Point>)>,
    respawned_at: Option<i64>,
    acquired: Vec<(u32, u8)>,
    in_play: Vec<u32>,
    pub milestones: Vec<Reached>,
    #[serde(skip)]
    pub presses: Vec<u8>,
    /// The watched bytes at the start and after each step that changed one
    #[serde(skip)]
    pub watched: Vec<u8>,
    #[serde(skip)]
    pub last: Vec<u8>,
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
    fn keep(&mut self, known: &[Visit], place: Place, visit: &Visit, find: impl FnOnce() -> Find) -> bool {
        let mine = self.at.get(&place).map(|&at| &mut self.of[at].1);
        let of = |find: &Find| Visit { held: find.held.clone(), length: find.length };
        if known.iter().any(|rival| rival.beats(visit)) || mine.iter().flat_map(|finds| finds.iter()).any(|rival| of(rival).beats(visit)) {
            return false;
        }
        match mine {
            Some(finds) => {
                finds.retain(|old| !visit.beats(&of(old)));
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

/// A milestone not met when the try began: since when it holds, and the longest it held before it turned false.
struct Unmet<'a> {
    name: &'a str,
    sign: &'a Sign,
    holding: Option<(usize, Vec<u8>)>,
    broken: Option<Reached>,
}

impl Unmet<'_> {
    fn step(&mut self, memory: &[u8], step: usize, state: &[u8]) {
        if self.sign.holds(memory) {
            self.holding.get_or_insert_with(|| (step, state.to_vec()));
        } else if let Some((since, state)) = self.holding.take() {
            if self.broken.as_ref().is_none_or(|before| step - since > before.held) {
                self.broken = Some(Reached { name: self.name.into(), step: since, held: step - since, lasted: false, state });
            }
        }
    }

    fn end(self, steps: usize) -> Option<Reached> {
        let lasting = self.holding.map(|(since, state)| Reached { name: self.name.into(), step: since, held: steps - since, lasted: true, state });
        lasting.or(self.broken)
    }
}

pub fn explore(console: &mut Console, rules: &Rules, known: &Known, experience: &mut Experience, learned: &Learned, start: &Start, dice: &mut Dice) -> Result<Segment> {
    let (patience, whereabouts) = (&rules.patience, &rules.whereabouts);
    let (Learned { hoard, skills }, start_state) = (learned, &start.state);
    let Experience { news, waits_end, anchors } = experience;
    console.load(start_state)?;
    let bytes = |items: bool| hoard.0.iter().filter(move |entry| entry.item || !items).map(|entry| entry.byte);
    news.begin(start_state, &[bytes(false).collect(), bytes(true).collect()]);
    let (mut pickups, mut items) = (Pickups::default(), ItemsInPlay::default());
    let mut held = hoard.held(news.memory());
    let mut refills = Refills { trusted: held.clone(), probe_frames: 0 };
    let mut watched: Vec<u8> = rules.watched.iter().map(|&byte| news.memory()[byte]).collect();
    let mut unmet: Vec<Unmet> = rules.milestones.iter().filter(|(_, sign)| !sign.holds(news.memory()))
        .map(|(name, sign)| Unmet { name, sign, holding: None, broken: None }).collect();
    let buttons = rules.presses.len() - 1;
    let style = nudged(start.style.as_deref(), buttons, dice);
    let (steps, mut pressing) = Presses::drawn(rules, &style, skills, dice);
    let position = start.position.unwrap_or_else(|| position_of(&start.place, console.scroll(start_state)));
    let mut camera = Camera::new(whereabouts, console, start_state, position);
    let mut finds = Finds::default();
    let (mut gaps, mut stale, mut idle_steps, mut died) = (Vec::new(), 0, 0, false);
    let mut judged: Option<(Place, Vec<f64>)> = None; // the last visit held against the known ones
    let (mut at, mut there) = (start.place, Vec::new()); // the place last stood at, and its known visits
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
        let before = watched.len() - rules.watched.len();
        if rules.watched.iter().zip(&watched[before..]).any(|(&byte, &was)| memory[byte] != was) {
            watched.extend(rules.watched.iter().map(|&byte| memory[byte]));
        }
        unmet.iter_mut().for_each(|milestone| milestone.step(memory, step, &state));
        died = died || rules.game_over.holds(memory);
        camera.step(console, &state, anchors);
        if news.touched() & HOARDED != 0 {
            held = hoard.held(memory);
        }
        let place = whereabouts.place(camera.position, camera.scroll, memory);
        if step == 0 || place != at {
            (at, there) = (place, known.at(&place)?);
        }
        let new = there.is_empty() && !finds.at.contains_key(&place);
        if camera.sure && !judged.as_ref().is_some_and(|(where_, what)| *where_ == place && *what == held) && refills.hold(console, patience, &state, &held, hoard)? {
            judged = Some((place, held.clone()));
            let visit = Visit { held: held.clone(), length: start.length + step as u64 + 1 };
            finds.keep(&there, place, &visit, || Find { held: held.clone(), length: visit.length, position: camera.position, look: sprite_look(memory), state: state.clone() });
        }
        stale += 1;
        if new {
            gaps.push(stale);
            stale = 0;
        }
    }
    pickups.end(console, patience, &state, steps as i64 - 1)?;
    let changed = (steps > 1).then(|| news.changed().len());
    let (won, frames) = beaten_at_end(console, patience, &state, at.room(), changed, died, waits_end)?;
    if won {
        let memory = news.memory();
        let find = Find { held: hoard.held(memory), length: start.length + steps as u64, position: camera.position, look: sprite_look(memory), state: state.clone() };
        finds.of.push((Place::Beaten, vec![find]));
    }
    Ok(Segment {
        finds: finds.of,
        frames: steps as u64 * u64::from(FRAMES_PER_STEP) + pickups.probe_frames + items.probe_frames + refills.probe_frames + frames,
        gaps,
        died,
        style,
        anchors: camera.new_anchors,
        respawned_at: camera.respawned_at,
        acquired: pickups.acquired,
        in_play: items.in_play.into_iter().collect(),
        milestones: unmet.into_iter().filter_map(|milestone| milestone.end(steps)).collect(),
        presses,
        watched,
        last: state,
    })
}
