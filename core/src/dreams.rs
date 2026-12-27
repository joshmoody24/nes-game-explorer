//! Dreams: what if that which just happened to a number went on happening? Asked in throwaway copies of a room's saves: press random buttons, and of the
//! numbers that moved take one. The step that moved it is played again on what it made of it, and so on, whichever way it goes. Where that step does
//! something new after what it had done before, she plays on from there, and we see whether something in memory that never once changed in the whole run changes and
//! stays: a boss at his last shot dies, a barrier hit often enough is gone. The number then becomes a level of the place (level), so that the crowd takes it
//! further for real. Whether it is a boss at all is only a guess.
//! Only what was found leaves this module, never a state.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::hash::{BuildHasher, Hash};

use rustc_hash::{FxBuildHasher, FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::dice::Dice;
use crate::lend::{holding, loan, End, Thing};
use crate::listening::probe;
use crate::place::{Camera, Point};
use crate::play::{Rules, FRAMES_PER_STEP};

const STEPS: u32 = 200; // buttons a try presses: with 350, as lend.rs has, Metroid's healths were named half as often in as many frames
pub(crate) const LOOK: u32 = 75; // steps between looks at whether a change stays, some 5 s
const WRONG: f64 = 0.01; // how often luck alone may name a byte that does nothing
/// The frames that asking a room costs.
pub const A_PIECE: u64 = 512_000;
// By feel; at Kraid's and Ridley's rooms 124 of 125 false names went by both:
const NEAR: i64 = 2; // rooms
const OF_THE_PLACE: f64 = 0.5;

/// A byte, bits of it that nobody ever changed in play, and what they became.
pub type Mark = (usize, u8, u8);
/// A bit of a byte that somebody won and kept.
pub type Win = (usize, u8);
/// A byte and which way it goes.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(from = "Written", into = "(usize, bool)")]
pub struct Move {
    pub byte: usize,
    pub rises: bool,
}

impl Move {
    pub const fn down(byte: usize) -> Self {
        Move { byte, rises: false }
    }

    /// How far a byte of this value is from the end of the way.
    fn left(self, value: u8) -> u8 {
        if self.rises { !value } else { value }
    }
}

impl fmt::Display for Move {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "{} {}", self.byte, if self.rises { "up" } else { "down" })
    }
}

/// Files from before numbers could rise hold the byte alone.
#[derive(Deserialize)]
#[serde(untagged)]
enum Written {
    Falls(usize),
    Goes(usize, bool),
}

impl From<Written> for Move {
    fn from(written: Written) -> Self {
        match written {
            Written::Falls(byte) => Move::down(byte),
            Written::Goes(byte, rises) => Move { byte, rises },
        }
    }
}

impl From<Move> for (usize, bool) {
    fn from(Move { byte, rises }: Move) -> Self {
        (byte, rises)
    }
}

/// A number that is worth moving on, and how far it still is from its end.
pub type Level = (Move, u8);

/// Which bits of memory were the same in every save the run kept: one byte can hold the deaths of several bosses, and must go on counting after the first.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Known {
    first: Vec<u8>,
    differed: Vec<u8>,
}

impl Known {
    /// Its bits
    pub fn never_changed(&self) -> Vec<u8> {
        self.differed.iter().map(|differed| !differed).collect()
    }

    pub fn see(&mut self, memory: &[u8]) {
        if self.first.is_empty() {
            (self.first, self.differed) = (memory.to_vec(), vec![0; memory.len()]);
        }
        for (differed, (first, now)) in self.differed.iter_mut().zip(self.first.iter().zip(memory)) {
            *differed |= first ^ now;
        }
    }
}

/// What the run has learned when it dreams.
#[derive(Clone, Copy)]
pub struct Learned<'a> {
    pub known: &'a Known,
    /// Bytes that rise and never fall. All their bits count as unchanged, or one living killer hides a boss from those he lives for
    pub lasting: &'a [usize],
    /// All that some save holds (goals::to_lend): every copy is lent it or half of it
    pub things: &'a [Thing],
    /// What his death leaves is taken back in the copies: he is there again for whoever comes in by the door
    pub bosses: &'a [Boss],
}

impl Learned<'_> {
    /// Bits whose change is a win
    pub(crate) fn still(&self) -> Vec<u8> {
        let mut still = self.known.never_changed();
        self.lasting.iter().for_each(|&byte| still[byte] = 255);
        still
    }
}

/// Where a try in a room begins.
pub struct Origin {
    pub state: Vec<u8>,
    pub position: Point,
    /// The buttons that lead from there into the room; none: it is in the room
    pub way_in: Vec<u16>,
}

pub struct Asked {
    pub room: Point,
    pub origins: Vec<Origin>,
}

/// One room asked once.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Dream {
    pub room: Point,
    /// Whether things were lent and numbers asked about in one asking (both.rs); the next two are empty otherwise
    pub both: bool,
    /// What it won with no number changed
    pub left: Vec<Mark>,
    pub ends: Vec<End>,
    pub found: Vec<Found>,
    pub frames: u64,
    pub seed: i64,
}

/// A number that wins something if its move goes on.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Found {
    #[serde(alias = "byte")]
    pub number: Move,
    /// What every win left
    pub marks: Vec<Mark>,
    pub wins: u32,
    pub tries: u32,
}

/// The rooms in the order to ask them: least dreamt in first, of those the longest played. Dreams miss by bad luck, so a room mustn't wait long for its next.
pub fn least_dreamt<'a>(mut rooms: Vec<Point>, before: impl IntoIterator<Item = &'a Dream>, played: &FxHashMap<Point, u64>) -> Vec<Point> {
    let mut spent: FxHashMap<Point, u64> = FxHashMap::default();
    before.into_iter().for_each(|dream| *spent.entry(dream.room).or_default() += dream.frames);
    rooms.sort_by_key(|room| (spent.get(room).copied(), std::cmp::Reverse(played.get(room).copied()), *room));
    rooms
}

/// One room asked on one console for frames at most.
pub fn ask(console: &mut Console, rules: &Rules, learned: Learned, asked: &Asked, frames: u64, seed: i64) -> Dream {
    let player = Player::new(console, rules, learned.still(), frames);
    let is_supply = |byte: usize| learned.things.iter().any(|thing| thing.byte == byte && thing.is_amount());
    let deaths = learned.bosses.iter().filter(|boss| boss.room == asked.room).flat_map(|boss| &boss.death);
    let undone = deaths.filter(|mark| !is_supply(mark.0)).map(|&(byte, bits, now)| (byte, bits, !now & bits)).collect();
    let mut asking = Asking { player, dice: Dice::new(&[seed, asked.room[0], asked.room[1]]), things: learned.things, undone, asked, moves: Moves::default() };
    while !asked.origins.is_empty() && asking.dream().is_some() {}
    let Asking { player, moves, .. } = asking;
    Dream { room: asked.room, found: moves.named.into_values().collect(), frames: player.frames, seed, ..Dream::default() }
}

struct Asking<'a> {
    player: Player<'a>,
    dice: Dice,
    things: &'a [Thing],
    /// What his death leaves, as it was before
    undone: Vec<Mark>,
    asked: &'a Asked,
    moves: Moves,
}

impl Asking<'_> {
    /// None: the frames are spent, as below.
    fn dream(&mut self) -> Option<()> {
        let (state, position) = self.someone()?;
        let buttons = self.player.any_buttons(STEPS, &mut self.dice);
        self.player.pays(STEPS)?;
        self.player.load(&state);
        let mut camera = Camera::new(&self.player.rules.whereabouts, self.player.console, &state, position);
        let mut watched = Watched::new(self.asked.room, state);
        for &button in &buttons {
            self.player.press(button);
            let now = self.player.now();
            camera.step(self.player.console, &now);
            watched.see(self.player.console, self.player.rules, &camera, &now);
        }
        self.moves.ask(&mut self.player, &watched, &buttons, self.things, &mut self.dice)
    }

    /// A copy of one of the origins, lent things and led into the room, and where it stands.
    fn someone(&mut self) -> Option<(Vec<u8>, Point)> {
        loop {
            self.player.pays(1)?;
            let origin = &self.asked.origins[self.dice.below(self.asked.origins.len() as u64) as usize];
            let memory = self.player.memory_of(&origin.state);
            let lent = self.player.poked(&origin.state, holding(self.things, &memory, &loan(self.things, &memory, &mut self.dice)));
            let copy = self.player.poked(&lent, with_bits(&self.player.memory_of(&lent), &self.undone));
            if let Some(led) = self.player.led_in(copy, origin, self.asked.room)? {
                return Some(led);
            }
        }
    }
}

/// A try, step by step.
pub(crate) struct Watched {
    room: Point,
    /// The state at the start and after each step, and whether she was in the room for sure
    states: Vec<(Vec<u8>, bool)>,
}

impl Watched {
    pub fn new(room: Point, start: Vec<u8>) -> Self {
        Watched { room, states: vec![(start, true)] }
    }

    pub fn see(&mut self, console: &Console, rules: &Rules, camera: &Camera, now: &[u8]) {
        let place = rules.whereabouts.place(camera.position, camera.scroll, &console.whole_memory(now), &[]);
        self.states.push((now.to_vec(), camera.sure() && place.room() == Some(self.room)));
    }

    /// Of each byte the steps that moved it up, and those that moved it down. Not while another room comes in: that moves everything.
    fn moved(&self, console: &Console) -> BTreeMap<Move, Vec<usize>> {
        let mut moved: BTreeMap<Move, Vec<usize>> = BTreeMap::new();
        for (step, pair) in self.states.windows(2).enumerate().filter(|(_, pair)| pair.iter().all(|(_, here)| *here)) {
            let [before, after] = [0, 1].map(|k| console.whole_memory(&pair[k].0));
            (0..before.len()).filter(|&byte| before[byte] != after[byte]).for_each(|byte| moved.entry(Move { byte, rises: after[byte] > before[byte] }).or_default().push(step));
        }
        moved
    }
}

/// A step of a try.
struct Step<'a> {
    try_from: &'a [u8],
    try_length: u32,
    before: &'a [u8],
    button: u16,
}

/// The numbers asked about, and what came of it.
#[derive(Default)]
pub(crate) struct Moves {
    pub named: BTreeMap<Move, Found>,
    asked: FxHashMap<Move, u32>,
    /// In how many tries each came
    seen: FxHashMap<Move, u32>,
    /// Frames spent on asking
    spent: u64,
}

impl Moves {
    /// Asks about numbers that moved in the try, up and down by turns, whoever was asked least first, of those the ones that seldom move, for the others will come again, until asking has cost as much as all else. Never about a supply: she has the most of it.
    pub fn ask(&mut self, player: &mut Player, watched: &Watched, buttons: &[u16], things: &[Thing], dice: &mut Dice) -> Option<()> {
        let stack = player.console.stack(&watched.states[0].0);
        let is_supply = |byte: usize| things.iter().any(|thing| thing.is_amount() && thing.byte == byte);
        let mut moved: Vec<(Move, Vec<usize>)> = watched.moved(player.console).into_iter().collect();
        moved.retain(|(way, _)| !stack.contains(&way.byte) && !is_supply(way.byte) && !self.named.contains_key(way));
        dice.shuffle(&mut moved);
        moved.iter().for_each(|(way, _)| *self.seen.entry(*way).or_default() += 1);
        moved.sort_by_key(|(way, _)| (self.asked.get(way).copied(), self.seen[way]));
        for (way, steps) in moved {
            if 2 * self.spent >= player.frames {
                break;
            }
            let step = steps[dice.below(steps.len() as u64) as usize];
            let before = player.frames;
            *self.asked.entry(way).or_default() += 1;
            if let Some(found) = player.goes_on(&Step { try_from: &watched.states[0].0, try_length: buttons.len() as u32, before: &watched.states[step].0, button: buttons[step] }, way, dice)? {
                self.named.insert(way, found);
            }
            self.spent += player.frames - before;
        }
        Some(())
    }
}

/// Plays throwaway copies, for most frames.
pub(crate) struct Player<'a> {
    pub console: &'a mut Console,
    pub rules: &'a Rules,
    /// The bits that never changed in the whole run
    pub still: Vec<u8>,
    pub frames: u64,
    most: u64,
}

impl<'a> Player<'a> {
    pub fn new(console: &'a mut Console, rules: &'a Rules, still: Vec<u8>, most: u64) -> Self {
        Player { console, rules, still, frames: 0, most }
    }

    pub fn load(&mut self, state: &[u8]) {
        self.console.load(state).expect("a saved state of this game loads");
    }

    pub fn now(&self) -> Vec<u8> {
        self.console.now().expect("saving works")
    }

    pub fn memory_of(&self, state: &[u8]) -> Vec<u8> {
        self.console.whole_memory(state)
    }

    pub fn memory(&self) -> Vec<u8> {
        self.memory_of(&self.now())
    }

    pub fn press(&mut self, button: u16) {
        self.console.hold(button, FRAMES_PER_STEP);
        self.frames += u64::from(FRAMES_PER_STEP);
    }

    pub fn press_any(&mut self, steps: u32, dice: &mut Dice) {
        self.any_buttons(steps, dice).into_iter().for_each(|button| self.press(button));
    }

    pub fn pays(&self, steps: u32) -> Option<()> {
        (self.frames + u64::from(steps * FRAMES_PER_STEP) <= self.most).then_some(())
    }

    /// Buttons at even odds, each held as briefly as a try ever holds them.
    pub fn any_buttons(&self, steps: u32, dice: &mut Dice) -> Vec<u16> {
        let [buttons @ .., _start] = &self.rules.presses[..] else { return Vec::new() };
        let stay = self.rules.repeat_probability - self.rules.repeat_spread;
        let mut pressed: Vec<u16> = Vec::new();
        for _ in 0..steps {
            let held = pressed.last().copied().filter(|_| dice.chance(stay));
            pressed.push(held.unwrap_or_else(|| buttons[dice.below(buttons.len() as u64) as usize]));
        }
        pressed
    }

    /// The copy after origin's way in; None in Some: other things or other luck led it elsewhere.
    fn led_in(&mut self, copy: Vec<u8>, origin: &Origin, room: Point) -> Option<Option<(Vec<u8>, Point)>> {
        if origin.way_in.is_empty() {
            return Some(Some((copy, origin.position)));
        }
        self.pays(origin.way_in.len() as u32)?;
        let whereabouts = &self.rules.whereabouts;
        let (mut camera, mut now) = (Camera::new(whereabouts, self.console, &copy, origin.position), copy);
        self.load(&now);
        for &button in &origin.way_in {
            self.press(button);
            now = self.now();
            camera.step(self.console, &now);
        }
        let is_in = whereabouts.place(camera.position, camera.scroll, &self.memory_of(&now), &[]).room() == Some(room);
        Some(is_in.then_some((now, camera.position)))
    }

    /// Whether the game no longer answers to buttons: a game over, an ending.
    pub fn over(&mut self) -> bool {
        let patience = &self.rules.patience;
        self.frames += patience.probe_frames();
        let here = self.now();
        probe(self.console, patience, &here).expect("a copy plays").0 <= patience.frozen_diff
    }

    pub fn poked(&self, state: &[u8], values: impl IntoIterator<Item = (usize, u8)>) -> Vec<u8> {
        let [own, cartridge] = self.console.memory_pieces();
        let mut copy = state.to_vec();
        for (byte, value) in values {
            copy[if byte < own.len() { own.start + byte } else { cartridge.start + byte - own.len() }] = value;
        }
        copy
    }

    /// What comes of it if the step's move of this byte goes on and on: found if it surely leaves something for good that neither the step as it was nor the number by itself does.
    fn goes_on(&mut self, step: &Step, way: Move, dice: &mut Dice) -> Option<Option<Found>> {
        let mut lost = 0;
        for (number, then) in self.turns(step, way.byte)? {
            match self.surely_won(step, (way, number, then), dice)? {
                Ok(found) => return Some(Some(found)),
                Err(losses) => lost += losses,
            }
            if surely_more(lost, 0) {
                break; // what wins now and then at each of many turns took whole dreams
            }
        }
        Some(None)
    }

    /// The numbers on the way that the step goes with this byte where, after doing what it did before, it does something new, and what it makes of them. None on a
    /// way that comes to more things than one comes often, as a room's number does: nothing is counted there.
    fn turns(&mut self, step: &Step, byte: usize) -> Option<Vec<(u8, u8)>> {
        let mut number = self.memory_of(step.before)[byte];
        let mut way: Vec<(u8, u8, u64)> = Vec::new();
        while way.iter().all(|&(was, ..)| was != number) {
            self.pays(1)?;
            self.load(&self.poked(step.before, [(byte, number)]));
            self.press(step.button);
            let mut memory = self.memory();
            let then = std::mem::take(&mut memory[byte]);
            way.push((number, then, FxBuildHasher.hash_one(&memory)));
            number = then;
        }
        let mut times: BTreeMap<u64, usize> = BTreeMap::new();
        way.iter().filter(|(number, then, _)| number != then).for_each(|&(.., does)| *times.entry(does).or_default() += 1);
        if times.values().max() < Some(&times.len()) {
            return Some(Vec::new());
        }
        let mut told = FxHashSet::default();
        let is_new: Vec<bool> = way.iter().map(|&(.., does)| told.insert(does)).collect();
        Some((1..way.len()).filter(|&turn| is_new[turn] && !is_new[turn - 1]).map(|turn| (way[turn].0, way[turn].1)).collect())
    }

    /// Or how often it lost by the time it was not sure to win.
    fn surely_won(&mut self, step: &Step, (way, number, then): (Move, u8, u8), dice: &mut Dice) -> Option<Result<Found, u32>> {
        let byte = way.byte;
        let after = self.after(step.before, step.button);
        let there = self.poked(step.before, [(byte, number)]);
        let (moved_there, only_there) = (self.after(&there, step.button), self.poked(&after, [(byte, then)]));
        let (mut always, mut wins, mut losses): (Option<Vec<Mark>>, u32, u32) = (None, 0, 0);
        while !surely_more(wins, losses) {
            let seed = dice.throw() as i64;
            let mut left = self.left_by(step.before, &moved_there, seed)?;
            left.retain(|mark| mark.0 != byte && always.as_ref().is_none_or(|always| always.contains(mark)));
            for other in [&after, &only_there] {
                if !left.is_empty() {
                    left = without(&left, &self.left_by(step.before, other, seed)?);
                }
            }
            if left.is_empty() || wins == 0 && self.comes_by_itself(step, byte)? {
                losses += 1;
            } else {
                (always, wins) = (Some(left), wins + 1);
            }
            if losses > wins.min(1) {
                return Some(Err(losses));
            }
        }
        Some(Ok(Found { number: way, marks: always.unwrap_or_default(), wins, tries: wins + losses }))
    }

    /// Whether the byte goes from the same number to the same though nothing is pressed from where the try began on: then it is a clock.
    fn comes_by_itself(&mut self, step: &Step, byte: usize) -> Option<bool> {
        self.pays(step.try_length + 1)?;
        let its = [step.before.to_vec(), self.after(step.before, step.button)].map(|state| self.memory_of(&state)[byte]);
        self.load(step.try_from);
        let mut number = self.memory()[byte];
        Some((0..step.try_length).any(|_| {
            self.press(0);
            [std::mem::replace(&mut number, self.memory()[byte]), number] == its
        }))
    }

    fn after(&mut self, state: &[u8], button: u16) -> Vec<u8> {
        self.load(state);
        self.press(button);
        self.now()
    }

    /// What changed for good since before, though in still it never had, in a try from state. The same seed, the same buttons. None: the frames left don't pay for it.
    fn left_by(&mut self, before: &[u8], state: &[u8], seed: i64) -> Option<Vec<Mark>> {
        self.pays(STEPS + 2 * LOOK + 2 * self.rules.patience.frozen_steps)?;
        let dice = &mut Dice::new(&[seed]);
        self.load(state);
        self.press_any(STEPS, dice);
        let memory = self.memory();
        let mut new: Vec<u8> = self.memory_of(before).iter().zip(&memory).zip(&self.still).map(|((was, is), still)| (was ^ is) & still).collect();
        for _ in 0..2 {
            if new.iter().all(|&bits| bits == 0) {
                return Some(Vec::new());
            }
            self.press_any(LOOK, dice);
            keep_bits(&mut new, &memory, &self.memory());
        }
        if new.iter().all(|&bits| bits == 0) || self.over() {
            return Some(Vec::new());
        }
        Some(new.iter().enumerate().filter(|(_, &bits)| bits != 0).map(|(byte, &bits)| (byte, bits, memory[byte] & bits)).collect())
    }
}

/// Each byte of marks as it is once they are true.
fn with_bits(memory: &[u8], marks: &[Mark]) -> BTreeMap<usize, u8> {
    let mut bytes = BTreeMap::new();
    for &(byte, bits, now) in marks {
        let value = bytes.entry(byte).or_insert(memory[byte]);
        *value = *value & !bits | now;
    }
    bytes
}

fn keep_bits(bits: &mut [u8], memory: &[u8], other: &[u8]) {
    bits.iter_mut().zip(memory.iter().zip(other)).for_each(|(bits, (a, b))| *bits &= !(a ^ b));
}

fn without(marks: &[Mark], others: &[Mark]) -> Vec<Mark> {
    marks.iter().copied().filter(|mark| !others.contains(mark)).collect()
}

/// Whether a fair coin would fall up so often against down in fewer than WRONG of all cases.
pub(crate) fn surely_more(ups: u32, downs: u32) -> bool {
    let tosses = ups + downs;
    let ways = |k: u32| (0..k).fold(1.0, |ways, i| ways * f64::from(tosses - i) / f64::from(i + 1));
    (0..=downs).map(ways).sum::<f64>() < WRONG * 2f64.powi(tosses as i32)
}

pub fn lacks(marks: &[Mark], memory: impl Fn(usize) -> u8) -> bool {
    marks.iter().any(|&(byte, bits, now)| memory(byte) & bits != now)
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Boss {
    pub room: Point,
    pub health: Move,
    pub death: Vec<Mark>,
}

/// The bosses that a run's dreams name, all of them, as they were first named, the likelier to win first among those of one asking. Of bytes that leave the
/// same the first stands for all.
pub fn bosses(dreams: &[Dream]) -> Vec<Boss> {
    let rooms = rooms_by_mark(dreams);
    let mut leaves: Vec<((Point, Move), BTreeSet<Mark>)> = Vec::new();
    for dream in dreams {
        let mut found: Vec<&Found> = dream.found.iter().collect();
        found.sort_by_key(|found| (found.tries, found.number));
        for found in found {
            let its: BTreeSet<Mark> = found.marks.iter().copied().filter(|mark| rooms[mark].contains(&dream.room)).collect();
            match leaves.iter_mut().find(|(who, _)| *who == (dream.room, found.number)) {
                Some((_, marks)) => marks.extend(its),
                None if !its.is_empty() => leaves.push(((dream.room, found.number), its)),
                None => {}
            }
        }
    }
    let mut stood_for: FxHashMap<Point, BTreeSet<Mark>> = FxHashMap::default();
    let named = leaves.into_iter().map(|((room, health), marks)| {
        let others = stood_for.entry(room).or_default();
        let death: Vec<Mark> = marks.difference(others).copied().collect();
        others.extend(&death);
        Boss { room, health, death }
    });
    named.filter(|boss| !boss.death.is_empty()).collect()
}

/// The rooms where a mark is an event of the place: not named far from there in both more askings and more rooms than in and beside it. What setting bytes
/// does anywhere is no event of a place. Rooms count too because two bosses can raise one counter, and one is asked more often than the other; askings
/// because one false name far away must cost a boss nothing.
fn rooms_by_mark(dreams: &[Dream]) -> FxHashMap<Mark, BTreeSet<Point>> {
    let mut askings: FxHashMap<Mark, BTreeMap<Point, usize>> = FxHashMap::default();
    for dream in dreams {
        for mark in dream.found.iter().flat_map(|found| &found.marks).copied().collect::<BTreeSet<_>>() {
            *askings.entry(mark).or_default().entry(dream.room).or_default() += 1;
        }
    }
    let most = |part: usize, all: usize| part as f64 >= OF_THE_PLACE * all as f64;
    let is_of = |room: &Point, askings: &BTreeMap<Point, usize>| {
        let beside: Vec<usize> = askings.iter().filter(|(other, _)| (0..2).all(|k| (room[k] - other[k]).abs() < NEAR)).map(|(_, &times)| times).collect();
        most(beside.iter().sum(), askings.values().sum()) || most(beside.len(), askings.len())
    };
    askings.into_iter().map(|(mark, askings)| (mark, askings.keys().copied().filter(|room| is_of(room, &askings)).collect())).collect()
}

/// In a room of bosses, how far it is to the end of the first who lives for the save with this memory. One at most: a place for each pair of two healths would be
/// thousands. So each try draws who is first (play.rs).
pub fn level(bosses: &[Boss], room: Point, memory: &[u8]) -> Option<Level> {
    let boss = bosses.iter().find(|boss| boss.room == room && lacks(&boss.death, |byte| memory[byte]))?;
    Some((boss.health, boss.health.left(memory[boss.health.byte])))
}

/// Whether a save's level is by a byte that is no boss's health in its room any more: else what a false name kept would stay for good. A byte that only lost
/// its turn keeps its saves: they may be the furthest along with him, or his killers.
pub fn outdated(bosses: &[Boss], room: Point, level: Option<Level>) -> bool {
    level.is_some_and(|(byte, _)| !bosses.iter().any(|boss| (boss.room, boss.health) == (room, byte)))
}

/// The saves furthest along with each of bosses, most in all: half of each one's share to those that won what he leaves, half to those nearest his end,
/// as many for each distance from the least up. For games keep a health in a slot: the least may be another monster's, or his before he is
/// there. saves: the most productive first, with where they are kept.
pub fn furthest<Id: Copy + Eq + Hash, Won: Fn(Id) -> bool>(bosses: &[Boss], saves: &[(Id, Point, Option<Level>)], won: impl Fn(&Boss) -> Won, most: usize) -> FxHashSet<Id> {
    let share = most / (2 * bosses.len()).max(1);
    let of = |boss: &Boss| {
        let mut against: BTreeMap<u8, Vec<Id>> = BTreeMap::new();
        for &(save, room, level) in saves {
            if let Some((_, left)) = level.filter(|&(byte, _)| (room, byte) == (boss.room, boss.health)) {
                against.entry(left).or_default().push(save);
            }
        }
        let turns = against.values().map(Vec::len).max().unwrap_or(0);
        let in_turn = (0..turns).flat_map(|turn| against.values().filter_map(move |saves| saves.get(turn).copied()));
        let has_won = won(boss);
        let winners = saves.iter().map(|&(save, ..)| save).filter(|&save| has_won(save));
        winners.take(share).chain(in_turn.take(share)).collect::<Vec<_>>()
    };
    bosses.iter().flat_map(of).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    const HERE: Point = [1, 0];
    const BESIDE: Point = [1, 1];
    const FAR: Point = [5, 5];
    const HEALTH: Move = Move::down(7);
    const OTHER: Move = Move::down(8);
    const FLAGS: usize = 9;
    const KRAID: Mark = (FLAGS, 1, 1);
    const RIDLEY: Mark = (FLAGS, 2, 2);

    fn dream(room: Point, number: Move, mark: Mark) -> Dream {
        Dream { room, found: vec![Found { number, marks: vec![mark], wins: 7, tries: 40 }], ..Dream::default() }
    }

    fn rooms(bosses: &[Boss]) -> Vec<Point> {
        bosses.iter().map(|boss| boss.room).collect()
    }

    /// The level in HERE of a save with the health at 3 and OTHER at 4 whose FLAGS byte holds each of these.
    fn levels(dreams: &[Dream], flags: &[u8]) -> Vec<Option<Level>> {
        let bosses = bosses(dreams);
        flags.iter().map(|&flag| level(&bosses, HERE, &[0, 0, 0, 0, 0, 0, 0, 3, 4, flag])).collect()
    }

    /// Kraid dead in one line and Ridley in another switched both off for everybody.
    #[test]
    fn a_boss_counts_for_each_save_he_still_lives_for() {
        let asked = [dream(HERE, HEALTH, KRAID), dream(BESIDE, OTHER, RIDLEY)];
        assert_eq!(levels(&asked, &[0, 1, 2, 3]), [Some((HEALTH, 3)), None, Some((HEALTH, 3)), None]);
        assert_eq!(rooms(&bosses(&asked)), [HERE, BESIDE]);
    }

    #[test]
    fn two_bosses_of_a_room_count_one_after_the_other_as_first_named() {
        let asked = [dream(HERE, HEALTH, KRAID), dream(HERE, OTHER, RIDLEY), dream(HERE, OTHER, RIDLEY)];
        assert_eq!(levels(&asked, &[0, 1, 3]), [Some((HEALTH, 3)), Some((OTHER, 4)), None]);
    }

    #[test]
    fn bytes_that_leave_the_same_are_one_boss() {
        assert_eq!(bosses(&[dream(HERE, HEALTH, KRAID), dream(HERE, OTHER, KRAID)]), [Boss { room: HERE, health: HEALTH, death: vec![KRAID] }]);
    }

    #[test]
    fn what_rooms_everywhere_name_alike_is_no_event_of_any() {
        assert_eq!(bosses(&[[0, 0], [5, 0], [10, 0]].map(|room| dream(room, HEALTH, KRAID))), []);
        assert_eq!(rooms(&bosses(&[dream(HERE, HEALTH, KRAID), dream(BESIDE, HEALTH, KRAID)])), [HERE, BESIDE]);
    }

    #[test]
    fn a_false_name_far_away_costs_a_boss_nothing_nor_does_another_boss_asked_more_often() {
        let false_names = [dream([15, 0], OTHER, KRAID), dream([25, 0], OTHER, KRAID)];
        assert_eq!(rooms(&bosses(&[&[dream(HERE, HEALTH, KRAID), dream(HERE, HEALTH, KRAID)], &false_names[..]].concat())), [HERE]);
        assert_eq!(rooms(&bosses(&[vec![dream(HERE, HEALTH, KRAID)], vec![dream(FAR, HEALTH, KRAID); 5]].concat())), [HERE, FAR]);
        let two_rooms_off = [HERE[0] + 2, HERE[1]];
        assert_eq!(rooms(&bosses(&[vec![dream(HERE, HEALTH, KRAID), dream(FAR, HEALTH, KRAID)], vec![dream(two_rooms_off, HEALTH, KRAID); 5]].concat())), [two_rooms_off]);
    }

    #[test]
    fn only_a_byte_no_longer_named_in_the_room_takes_its_saves_along() {
        let named = bosses(&[dream(HERE, OTHER, KRAID), dream(HERE, HEALTH, RIDLEY)]);
        assert!(!outdated(&named, HERE, Some((HEALTH, 1))) && !outdated(&named, FAR, None));
        assert!(outdated(&named, FAR, Some((HEALTH, 1))) && outdated(&[], HERE, Some((HEALTH, 1))));
    }

    /// Beside Kraid's health stood hundreds of saves with 0, he not in the slot yet or another monster.
    #[test]
    fn a_slot_shared_with_another_monster_doesnt_push_out_who_fights_him() {
        let boss = bosses(&[dream(HERE, HEALTH, KRAID)]);
        let healths = [vec![0; 20], vec![96; 5], vec![7, 7, 3, 50]].concat();
        let saves: Vec<_> = (0..).zip(&healths).map(|(save, &left)| (save, HERE, Some((HEALTH, left)))).collect();
        let spared = |most, winner| furthest(&boss, &saves, |_| move |save: u64| Some(save) == winner, most).into_iter().collect::<BTreeSet<_>>();
        assert_eq!(spared(6, None), BTreeSet::from([0, 27, 25]));
        assert_eq!(spared(14, None), BTreeSet::from([0, 27, 25, 28, 20, 1, 26]));
        assert_eq!(spared(6, Some(24)), BTreeSet::from([0, 27, 25, 24]));
        assert!(furthest(&[], &saves, |_| |_| true, 6).is_empty());
    }

    #[test]
    fn the_room_least_dreamt_in_is_next_and_of_those_the_longest_played() {
        let dreamt = |room, frames| Dream { room, frames, ..Dream::default() };
        let played = FxHashMap::from_iter([(HERE, 9), (FAR, 1), (BESIDE, 2)]);
        let order = |before: &[Dream]| least_dreamt(vec![HERE, FAR, BESIDE], before, &played);
        assert_eq!(order(&[]), [HERE, BESIDE, FAR]);
        assert_eq!(order(&[dreamt(HERE, 5), dreamt(BESIDE, 3), dreamt(BESIDE, 3)]), [FAR, HERE, BESIDE]);
    }

    #[test]
    fn a_number_that_rises_is_further_along_the_higher_it_is() {
        let hits = Move { byte: 7, rises: true };
        let named = bosses(&[dream(HERE, hits, KRAID)]);
        let at = |value| level(&named, HERE, &[0, 0, 0, 0, 0, 0, 0, value, 0, 0]);
        let saves: Vec<_> = (0..=9).map(|value| (value, HERE, at(value))).collect();
        assert_eq!(furthest(&named, &saves, |_| |_| false, 6), FxHashSet::from_iter([9, 8, 7]));
        assert_eq!(at(255), Some((hits, 0)));
    }

    #[test]
    fn a_byte_alone_in_an_old_file_falls_and_a_number_keeps_its_way() {
        let read = |bytes: Vec<u8>| rmp_serde::from_slice::<Level>(&bytes).unwrap();
        let rising = (Move { byte: 1035, rises: true }, 7u8);
        assert_eq!(read(rmp_serde::to_vec_named(&(1035usize, 7u8)).unwrap()), (Move::down(1035), 7));
        assert_eq!(read(rmp_serde::to_vec_named(&rising).unwrap()), rising);
    }

    #[test]
    fn a_loan_leaves_the_rest_of_its_byte_as_it_was() {
        assert_eq!(with_bits(&[4, 9], &[(0, 1, 1), (0, 2, 2), (1, 9, 0)]), BTreeMap::from([(0, 7), (1, 0)]));
    }

    #[test]
    fn seven_wins_to_none_are_sure_and_seven_to_two_are_luck() {
        assert_eq!([(6, 0), (7, 0), (9, 1), (10, 1), (7, 2), (0, 7)].map(|(ups, downs)| surely_more(ups, downs)), [false, true, false, true, false, false]);
    }

    #[test]
    fn a_bit_that_differed_once_never_counts_again() {
        let mut known = Known::default();
        [[5, 1], [5, 2], [5, 1]].iter().for_each(|memory| known.see(memory));
        assert_eq!(known.differed, [0, 3]);
    }
}
