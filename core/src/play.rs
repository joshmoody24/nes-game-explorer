//! One try: random buttons from a save, and what that found.
#![forbid(unsafe_code)]
use std::collections::VecDeque;

use anyhow::Result;
use rustc_hash::FxHashMap;
use serde::Deserialize;

use crate::console::{Console, START, TURBO};
use crate::dice::{habit_odds, nudged, Dice};
use crate::counts::{Held, Hoard, Kind};
use crate::dreams::Boss;
use crate::keep::Visit;
use crate::listening::{beaten_at_end, ItemsInPlay, Patience, Pickups, Refills, WaitsEnd};
use crate::news::Steps;
use crate::place::{sprite_look, Anchors, Camera, Place, Point, Whereabouts};
use crate::sign::Sign;

pub const FRAMES_PER_STEP: u32 = 4;
pub const STEPS_PER_TRY: usize = 50;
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
    pub bosses: Vec<Boss>,
    pub skills: Vec<Skill>,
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
    pub held: Held,
    pub length: u64,
    pub position: Point,
    pub look: i64,
    pub state: Vec<u8>,
}

pub struct Reached {
    pub name: String,
    pub step: usize,
    /// For how many steps
    pub held: usize,
    /// Whether it still was at the try's end
    pub lasted: bool,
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
    pub milestones: Vec<Reached>,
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

pub fn explore(console: &mut Console, rules: &Rules, known: impl Fn(&Place) -> Vec<Visit>, experience: &mut Experience, learned: &Learned, start: &Start, dice: &mut Dice) -> Result<Segment> {
    let (patience, whereabouts) = (&rules.patience, &rules.whereabouts);
    let (Learned { hoard, skills, bosses }, start_state) = (learned, &start.state);
    let Experience { news, waits_end, anchors } = experience;
    console.load(start_state)?;
    let bytes = |items: bool| hoard.0.iter().filter(move |entry| entry.kind == Kind::Item || !items).map(|entry| entry.byte as usize);
    news.begin(start_state, &[bytes(false).collect(), bytes(true).collect()]);
    let (mut pickups, mut items) = (Pickups::default(), ItemsInPlay::default());
    let mut held = hoard.held(news.memory());
    let mut refills = Refills { trusted: held.clone(), probe_frames: 0 };
    let mut unmet: Vec<Unmet> = rules.milestones.iter().filter(|(_, sign)| !sign.holds(news.memory()))
        .map(|(name, sign)| Unmet { name, sign, holding: None, broken: None }).collect();
    let buttons = rules.presses.len() - 1;
    let style = nudged(start.style.as_deref(), buttons, dice);
    let (steps, mut pressing) = Presses::drawn(rules, &style, skills, dice);
    let mut camera = Camera::new(whereabouts, console, start_state, start.position);
    let mut finds = Finds::default();
    let (mut idle_steps, mut died) = (0, false);
    let mut judged: Option<(Place, Held)> = None; // the last visit held against the known ones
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
        unmet.iter_mut().for_each(|milestone| milestone.step(memory, step, &state));
        died = died || rules.game_over.holds(memory);
        camera.step(console, &state, anchors);
        if news.touched() & HOARDED != 0 {
            held = hoard.held(memory);
        }
        let place = whereabouts.place(camera.position, camera.scroll, memory, bosses);
        if step == 0 || place != at {
            (at, there) = (place, known(&place));
        }
        if camera.sure && !judged.as_ref().is_some_and(|(where_, what)| *where_ == place && *what == held) && refills.hold(console, patience, &state, &held, hoard)? {
            judged = Some((place, held.clone()));
            let visit = Visit { held: held.clone(), length: start.length + step as u64 + 1 };
            finds.keep(&there, place, &visit, || Find { held: held.clone(), length: visit.length, position: camera.position, look: sprite_look(memory), state: state.clone() });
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
        died,
        style,
        anchors: camera.new_anchors,
        acquired: pickups.acquired,
        in_play: items.in_play.into_iter().collect(),
        milestones: unmet.into_iter().filter_map(|milestone| milestone.end(steps)).collect(),
        presses,
    })
}

/// Something seen on a walk, told by its frame.
pub enum Seen<'a> {
    Step { room: Option<Point>, memory: &'a [u8] },
    Died,
    TryOver,
}

/// Tries end to end: each goes on where the one before ended, whatever it came to, and nothing is kept. Says how many frames it took.
pub fn walk(console: &mut Console, rules: &Rules, experience: &mut Experience, start: &Start, tries: usize, dice: &mut Dice, mut tell: impl FnMut(u64, Seen)) -> Result<u64> {
    let (patience, whereabouts) = (&rules.patience, &rules.whereabouts);
    let Experience { news, anchors, .. } = experience;
    let buttons = rules.presses.len() - 1;
    let mut state = start.state.clone();
    let mut style = start.style.clone();
    let mut camera = Camera::new(whereabouts, console, &state, start.position);
    let (mut frames, mut dead) = (0, false);
    for _ in 0..tries {
        console.load(&state)?;
        news.begin(&state, &[vec![], vec![]]);
        let mut pickups = Pickups::default();
        let nudged = nudged(style.as_deref(), buttons, dice);
        let (steps, mut pressing) = Presses::drawn(rules, &nudged, &[], dice);
        let mut idle_steps = 0;
        for step in 0..steps {
            let mut press = pressing.next(news.memory(), dice);
            if pickups.starts(patience, idle_steps, step as i64) {
                press = buttons;
                camera.lose();
                idle_steps = 0;
            }
            console.hold(rules.presses[press], FRAMES_PER_STEP);
            console.save(&mut state)?;
            frames += u64::from(FRAMES_PER_STEP);
            news.step(&state);
            idle_steps = if news.same() { idle_steps + 1 } else { 0 };
            pickups.step(console, patience, &state, step as i64, news)?;
            let over = rules.game_over.holds(news.memory());
            if over && !dead {
                tell(frames, Seen::Died);
            }
            dead = over;
            camera.step(console, &state, anchors);
            let room = if camera.sure { whereabouts.place(camera.position, camera.scroll, news.memory(), &[]).room() } else { None };
            tell(frames, Seen::Step { room, memory: news.memory() });
        }
        frames += pickups.probe_frames;
        style = Some(nudged);
        tell(frames, Seen::TryOver);
    }
    Ok(frames)
}
