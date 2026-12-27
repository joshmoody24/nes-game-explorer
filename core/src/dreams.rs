//! Dreams: which byte of a room, set low, lets somebody win? Asked in throwaway copies of the room's saves: set bytes to 1, press random buttons, and
//! see whether something in memory that never once changed in the whole run changes and stays. A boss whose health is 1 falls to a lucky shot, and
//! his death leaves such a mark. His health then becomes a level of the place (level), so that the crowd wears him down for real.
//! Whether it is a boss at all is only a guess: any byte counts that, set low, let somebody change something for good.
//! Only what was found leaves this module, never a state.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::hash::Hash;

use rustc_hash::{FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::dice::Dice;
use crate::listening::probe;
use crate::place::{Anchors, Camera, Point, SCREEN};
use crate::play::{Rules, FRAMES_PER_STEP};

// Measured in the rooms of Metroid's two bosses, nowhere else:
const STEPS: u32 = 200; // buttons a try presses
const LOOK: u32 = 75; // steps between looks at whether a change stays, some 5 s
const TOGETHER: usize = 32; // bytes set low at once: one health in a group this big still won about as often as alone
const UNTOUCHED: u32 = 100; // tries that show which bytes only fall
const PATIENCE: u32 = 40; // tries since its last win after which a byte is given up: one that wins 1 try in 11 gets by 49 times of 50
const WRONG: f64 = 0.01; // how often luck alone may name a byte that does nothing
const LOSSES: u32 = 7; // tries in which nothing low won and the byte low didn't, after which it is given up
/// The frames that asking a room costs, unless nothing falls there: a fifth shows which bytes do, the rest sets a hundred of them low a hundred times.
pub const A_PIECE: u64 = 512_000;
// By feel; at Kraid's and Ridley's rooms 124 of 125 false names went by both:
const NEAR: i64 = 2; // rooms
const OF_THE_PLACE: f64 = 0.5;

/// A byte, bits of it that nobody ever changed in play, and what they became.
pub type Mark = (usize, u8, u8);
/// A boss's health byte, and how much of it is left.
pub type Level = (usize, u8);

/// Which bits of memory were the same in every save the run kept: one byte can hold the deaths of several bosses, and must go on counting after the first.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Known {
    first: Vec<u8>,
    differed: Vec<u8>,
}

impl Known {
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
    /// Each supply's byte and the most of it any save holds
    pub most: &'a [(usize, u8)],
}

/// A room and the saves that stand in it.
pub struct Asked {
    pub room: Point,
    /// The frames of the tries begun there until now
    pub played: u64,
    pub states: Vec<Vec<u8>>,
}

/// One room asked once.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Dream {
    pub room: Point,
    pub played: u64,
    pub found: Vec<Found>,
    pub frames: u64,
}

/// A byte that wins by itself when set low.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Found {
    pub byte: usize,
    /// What every win left
    pub marks: Vec<Mark>,
    pub wins: u32,
    pub tries: u32,
}

/// The rooms to ask, those played longest first: where the crowd has played, since they were last asked, for as long as asking will cost. That is
/// A_PIECE, and what they cost until now as well, so dreaming takes at most about as much as playing. played: the frames of the tries begun in each room.
pub fn due(before: &[Dream], played: &FxHashMap<Point, u64>) -> Vec<Point> {
    let mut asked: FxHashMap<Point, (u64, u64)> = FxHashMap::default();
    for dream in before {
        let (played, spent) = asked.entry(dream.room).or_default();
        (*played, *spent) = (dream.played, *spent + dream.frames);
    }
    let pays = |room: &Point, now: u64| {
        let (then, spent) = asked.get(room).copied().unwrap_or_default();
        now.saturating_sub(then) >= A_PIECE + spent
    };
    let mut rooms: Vec<_> = played.iter().filter(|&(room, &now)| pays(room, now)).map(|(&room, &now)| (std::cmp::Reverse(now), room)).collect();
    rooms.sort_unstable();
    rooms.into_iter().map(|(_, room)| room).collect()
}

/// Trial: whose copy a dream takes.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Draw { BySet, Evenly, Either, InTurn, Door, Both }
/// Trial: what a copy gets. Today: all supplies at their most by a coin. Lent: things as backward's lend.rs does it (every other copy all, else a random half
/// beside its own), these marks set back. Coin: each thing by a coin, whoever's it is.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Lend { Today, Lent, Coin }
/// Trial: which bytes only fall: judged within each set, within one try, over all tries, or falling in more tries than rising.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Falls { InSet, InTry, InAll, InMore, InAllSet, InSure }
/// A bit somebody holds (bits, bits), or an amount (255, most)
pub type Thing = (usize, u8, u8);

#[derive(Clone, Copy)]
pub struct Trial<'a> {
    pub draw: Draw,
    pub lend: Lend,
    pub falls: Falls,
    /// Each byte that falls is set low by a coin, so that one that spoils it isn't always along
    pub half: bool,
    pub things: &'a [Thing],
    pub back: &'a [Mark],
    /// The states outside, where they are and the buttons that lead in, and which is whose
    pub before: &'a [(Vec<u8>, Point, Vec<u16>)],
    pub of: &'a [Option<usize>],
}

/// Trial: what came of the draws.
#[derive(Clone, Debug, Default, Serialize)]
pub struct Course { pub falling: usize, pub about_falls: bool, pub draws: u32, pub not_in: u32, pub walked: u64, pub about_low: u32, pub about_won: u32, pub asked_for_sure: u32, pub named_at: Option<u64>, pub rounds: u32, pub rises: Vec<(u8, u8)>, pub fell_rose: (u32, u32), pub both: u32, pub strict: usize }

pub fn ask(console: &mut Console, rules: &Rules, learned: Learned, asked: &Asked, frames: u64, seed: i64) -> Dream {
    let trial = Trial { draw: Draw::BySet, lend: Lend::Today, falls: Falls::InSet, half: false, things: &[], back: &[], before: &[], of: &[] };
    ask_as(console, rules, learned, asked, frames, seed, trial, 0).0
}

#[allow(clippy::too_many_arguments)]
pub fn ask_as(console: &mut Console, rules: &Rules, learned: Learned, asked: &Asked, frames: u64, seed: i64, trial: Trial, about: usize) -> (Dream, Course) {
    let mut still: Vec<u8> = learned.known.differed.iter().map(|differed| !differed).collect();
    learned.lasting.iter().for_each(|&byte| still[byte] = 255);
    let player = Player { console, rules, still, frames: 0, most: frames, from_zero: trial.falls == Falls::InAllSet, rises: BTreeSet::new() };
    let groups = by_winnings(player.console, learned.lasting, &asked.states);
    let mut asking = Asking { player, dice: Dice::new(&[seed, asked.room[0], asked.room[1]]), most: learned.most, states: &asked.states, room: asked.room, groups, trial, turn: Vec::new(), about, course: Course::default() };
    let mut named = BTreeMap::new();
    if !asked.states.is_empty() {
        asking.judge(&mut named);
    }
    asking.course.rises = asking.player.rises.iter().copied().collect();
    (Dream { room: asked.room, played: asked.played, found: named.into_values().collect(), frames: asking.player.frames }, asking.course)
}

fn by_winnings(console: &Console, lasting: &[usize], states: &[Vec<u8>]) -> Vec<Vec<usize>> {
    let mut groups: BTreeMap<Vec<u8>, Vec<usize>> = BTreeMap::new();
    for (save, state) in states.iter().enumerate() {
        groups.entry(console.bytes(state, lasting)).or_default().push(save);
    }
    groups.into_values().collect()
}

struct Asking<'a> {
    player: Player<'a>,
    dice: Dice,
    most: &'a [Level],
    states: &'a [Vec<u8>],
    room: Point,
    groups: Vec<Vec<usize>>,
    trial: Trial<'a>,
    turn: Vec<usize>,
    about: usize,
    course: Course,
}

#[derive(Clone)]
struct Copied { state: Vec<u8>, strong: bool, group: usize }

impl Asking<'_> {
    fn judge(&mut self, named: &mut BTreeMap<usize, Found>) -> Option<()> {
        let falling = self.only_falling()?;
        (self.course.falling, self.course.about_falls) = (falling.len(), falling.contains(&self.about));
        let mut given_up = FxHashSet::default(); // byte, and whether the copies were strong
        while !falling.is_empty() {
            let copied = self.someone()?;
            let (state, strong) = (&copied.state, copied.strong);
            let memory = self.player.memory_of(state);
            let open = |&byte: &usize| {
                memory[byte] > 1 && !named.contains_key(&byte) && !given_up.contains(&(byte, strong)) && !(strong && self.is_supply(byte))
            };
            let mut low: Vec<usize> = falling.iter().copied().filter(open).collect();
            if self.trial.half {
                let dice = &mut self.dice;
                low.retain(|_| dice.below(2) == 1);
            }
            self.dice.shuffle(&mut low);
            low.truncate(TOGETHER);
            let seed = self.dice.throw() as i64;
            let has = low.contains(&self.about);
            self.course.rounds += 1;
            self.course.about_low += u32::from(has);
            let left = self.player.left_by(state, &low, seed)?;
            if left.is_empty() {
                continue;
            }
            let untouched = self.player.left_by(state, &[], seed)?;
            if self.trial.falls != Falls::InSet && without(&left, &untouched).is_empty() {
                continue;
            }
            self.course.about_won += u32::from(has);
            for byte in low {
                let won = without(&self.player.left_by(state, &[byte], seed)?, &untouched);
                if won.is_empty() {
                    continue;
                }
                self.course.asked_for_sure += 1;
                match self.won_alone(byte, &copied, &won)? {
                    Some(found) => {
                        if byte == self.about {
                            self.course.named_at = Some(self.player.frames);
                        }
                        named.insert(byte, found);
                    }
                    None => { given_up.insert((byte, strong)); }
                }
            }
        }
        Some(())
    }

    fn only_falling(&mut self) -> Option<Vec<usize>> {
        let (size, falls) = (self.player.still.len(), self.trial.falls);
        let mut seen = vec![vec![(0u32, 0u32, false); size]; if falls == Falls::InSet { self.groups.len() } else { 1 }];
        let mut both = vec![0u32; size];
        for _ in 0..UNTOUCHED {
            let copied = self.someone()?;
            let (down, up) = self.player.untouched(&copied.state, &mut self.dice)?;
            both.iter_mut().zip(down.iter().zip(&up)).for_each(|(both, (&down, &up))| *both += u32::from(down && up));
            for (byte, (fell, rose, alone)) in seen[if falls == Falls::InSet { copied.group } else { 0 }].iter_mut().enumerate() {
                (*fell, *rose, *alone) = (*fell + u32::from(down[byte]), *rose + u32::from(up[byte]), *alone || down[byte] && !up[byte]);
            }
        }
        self.course.fell_rose = (seen[0][self.about].0, seen[0][self.about].1);
        self.course.both = both[self.about];
        self.course.strict = (0..size).filter(|&byte| seen[0][byte].0 > both[byte] + seen[0][byte].1).count();
        let only_falls = |&(fell, rose, alone): &(u32, u32, bool)| match falls {
            Falls::InSet | Falls::InAll | Falls::InAllSet => fell > 0 && rose == 0,
            Falls::InTry => alone,
            Falls::InMore => fell > rose,
            Falls::InSure => surely_more(fell, rose),
        };
        Some((0..size).filter(|&byte| seen.iter().any(|seen| only_falls(&seen[byte]))).collect())
    }

    fn won_alone(&mut self, byte: usize, copied: &Copied, won: &[Mark]) -> Option<Option<Found>> {
        let (mut always, mut wins, mut losses, mut last) = (won.to_vec(), 0, 0, 0);
        for tries in 1.. {
            // By sets: another save that won the same. Else this very copy, whose buttons alone are new
            let state = if self.trial.falls == Falls::InSet { self.of_group(copied.group, copied.strong) } else { copied.state.clone() };
            let seed = self.dice.throw() as i64;
            let [low, untouched] = [&[byte][..], &[]].map(|low| self.player.left_by(&state, low, seed));
            let (low, untouched) = (low?, untouched?);
            let ahead = without(&low, &untouched);
            if always.iter().any(|mark| ahead.contains(mark)) {
                always.retain(|mark| ahead.contains(mark));
                (wins, last) = (wins + 1, tries);
            }
            losses += u32::from(without(&untouched, &low).iter().any(|mark| won.contains(mark)));
            if surely_more(wins, losses) {
                return Some(Some(Found { byte, marks: always, wins, tries }));
            }
            if tries - last > PATIENCE || losses > LOSSES {
                break;
            }
        }
        Some(None)
    }

    fn of_group(&mut self, group: usize, strong: bool) -> Vec<u8> {
        let saves = &self.groups[group];
        let state = &self.states[saves[self.dice.below(saves.len() as u64) as usize]];
        self.player.poked(state, if strong { self.most.to_vec() } else { Vec::new() })
    }

    fn someone(&mut self) -> Option<Copied> {
        loop {
            self.player.pays(1)?;
            self.course.draws += 1;
            let by_set = self.trial.draw == Draw::BySet || self.trial.draw == Draw::Either && self.dice.below(2) == 1;
            let save = if by_set {
                let saves = &self.groups[self.dice.below(self.groups.len() as u64) as usize];
                saves[self.dice.below(saves.len() as u64) as usize]
            } else if self.trial.draw == Draw::InTurn {
                if self.turn.is_empty() {
                    self.turn = (0..self.states.len()).collect();
                    self.dice.shuffle(&mut self.turn);
                }
                self.turn.pop()?
            } else {
                self.dice.below(self.states.len() as u64) as usize
            };
            let group = self.groups.iter().position(|group| group.contains(&save)).expect("every save is of a group");
            let door = if self.trial.draw == Draw::Door || self.trial.draw == Draw::Both && self.dice.below(2) == 1 { Some(self.trial.of[save]) } else { None };
            let (state, buttons) = match door {
                None => (&self.states[save], None),
                Some(None) => continue, // its line began in the room
                Some(Some(door)) => { let (state, position, buttons) = &self.trial.before[door]; (state, Some((position, buttons))) }
            };
            let (values, strong) = self.loan(&self.player.memory_of(state));
            let copy = self.player.poked(state, values);
            let Some((position, buttons)) = buttons else { return Some(Copied { state: copy, strong, group }) };
            match self.player.walked(&copy, *position, buttons, self.room)? {
                (Some(state), frames) => { self.course.walked += frames; return Some(Copied { state, strong, group }) }
                (None, frames) => { self.course.walked += frames; self.course.not_in += 1; }
            }
        }
    }

    /// What to write into a copy, and whether its supplies are lent.
    fn loan(&mut self, memory: &[u8]) -> (Vec<Level>, bool) {
        if self.trial.lend == Lend::Today {
            let strong = self.dice.below(2) == 1;
            return (if strong { self.most.to_vec() } else { Vec::new() }, strong);
        }
        let (coin, all) = (self.trial.lend == Lend::Coin, self.dice.below(2) == 1);
        let mut values: BTreeMap<usize, u8> = BTreeMap::new();
        for &(byte, bits, most) in self.trial.things {
            let value = values.entry(byte).or_insert(memory[byte]);
            let gets = !coin && all || self.dice.below(2) == 1;
            *value = match (bits, gets) {
                (255, true) => (*value).max(most),
                (255, false) => *value,
                (_, true) => *value | bits,
                (_, false) if coin => *value & !bits,
                (_, false) => *value,
            };
        }
        if !coin {
            for &(byte, bits, now) in self.trial.back {
                let value = values.entry(byte).or_insert(memory[byte]);
                *value = *value & !bits | (!now & bits);
            }
        }
        (values.into_iter().collect(), true)
    }

    fn is_supply(&self, byte: usize) -> bool {
        self.most.iter().any(|&(supply, _)| supply == byte)
    }
}

/// Plays throwaway copies, for most frames.
struct Player<'a> {
    console: &'a mut Console,
    rules: &'a Rules,
    /// The bits that never changed in the whole run
    still: Vec<u8>,
    frames: u64,
    most: u64,
    from_zero: bool,
    rises: BTreeSet<(u8, u8)>,
}

impl Player<'_> {
    fn load(&mut self, state: &[u8]) {
        self.console.load(state).expect("a saved state of this game loads");
    }

    fn now(&self) -> Vec<u8> {
        self.console.now().expect("saving works")
    }

    fn memory_of(&self, state: &[u8]) -> Vec<u8> {
        self.console.whole_memory(state)
    }

    fn memory(&self) -> Vec<u8> {
        self.memory_of(&self.now())
    }

    fn press(&mut self, button: u16) {
        self.console.hold(button, FRAMES_PER_STEP);
        self.frames += u64::from(FRAMES_PER_STEP);
    }

    fn press_any(&mut self, steps: u32, dice: &mut Dice) {
        self.any_buttons(steps, dice).into_iter().for_each(|button| self.press(button));
    }

    /// The copy once these buttons have led it into room; None if they don't. And the frames it took.
    fn walked(&mut self, state: &[u8], position: Point, buttons: &[u16], room: Point) -> Option<(Option<Vec<u8>>, u64)> {
        let before = self.frames;
        self.pays(buttons.len() as u32)?;
        self.load(state);
        let rules = self.rules;
        let (mut camera, mut anchors) = (Camera::new(&rules.whereabouts, self.console, state, position), Anchors::default());
        let mut now = state.to_vec();
        for &button in buttons {
            self.press(button);
            now = self.now();
            camera.step(self.console, &now, &mut anchors);
        }
        let is_in = rules.whereabouts.place(camera.position, camera.scroll, &self.memory_of(&now), &[]).room() == Some(room);
        Some((is_in.then_some(now), self.frames - before))
    }

    fn pays(&self, steps: u32) -> Option<()> {
        (self.frames + u64::from(steps * FRAMES_PER_STEP) <= self.most).then_some(())
    }

    /// Buttons at even odds, each held as briefly as a try ever holds them.
    fn any_buttons(&self, steps: u32, dice: &mut Dice) -> Vec<u16> {
        let [buttons @ .., _start] = &self.rules.presses[..] else { return Vec::new() };
        let stay = self.rules.repeat_probability - self.rules.repeat_spread;
        let mut pressed: Vec<u16> = Vec::new();
        for _ in 0..steps {
            let held = pressed.last().copied().filter(|_| dice.chance(stay));
            pressed.push(held.unwrap_or_else(|| buttons[dice.below(buttons.len() as u64) as usize]));
        }
        pressed
    }

    /// Whether the game no longer answers to buttons: a game over, an ending.
    fn over(&mut self) -> bool {
        let patience = &self.rules.patience;
        self.frames += patience.probe_frames();
        let here = self.now();
        probe(self.console, patience, &here).expect("a copy plays").0 <= patience.frozen_diff
    }

    fn poked(&self, state: &[u8], values: impl IntoIterator<Item = Level>) -> Vec<u8> {
        let [own, cartridge] = self.console.memory_pieces();
        let mut copy = state.to_vec();
        for (byte, value) in values {
            copy[if byte < own.len() { own.start + byte } else { cartridge.start + byte - own.len() }] = value;
        }
        copy
    }

    /// Which bytes fell and which rose in an untouched try. None counts as fallen if she left the room: as the next one loads, its number and its walls fall too.
    /// None: the frames left don't pay for it.
    fn untouched(&mut self, state: &[u8], dice: &mut Dice) -> Option<(Vec<bool>, Vec<bool>)> {
        self.pays(1 + STEPS + LOOK)?;
        self.load(state);
        let rules = self.rules;
        let start = self.console.scroll(state);
        let mut camera = Camera::new(&rules.whereabouts, self.console, state, [0, 0]);
        let (from, mut anchors) = (camera.position, Anchors::default());
        self.press(0);
        let mut now = self.now();
        let mut stays = self.console.scroll(&now) == start; // not a save in the middle of coming in
        let mut before = self.memory_of(&now);
        let (mut fell, mut rose) = (vec![false; before.len()], vec![false; before.len()]);
        let waited = std::iter::repeat_n(0, LOOK as usize); // so that a scroll begun is seen
        for button in self.any_buttons(STEPS, dice).into_iter().chain(waited) {
            self.press(button);
            now = self.now();
            camera.step(self.console, &now, &mut anchors);
            stays &= camera.sure && (0..2).all(|k| 2 * (camera.position[k] - from[k]).abs() < SCREEN[k]);
            let memory = self.memory_of(&now);
            if stays {
                for (byte, (was, is)) in before.iter().zip(&memory).enumerate() {
                    fell[byte] |= is < was && *was > 1; // so that 1 is low for it
                    rose[byte] |= is > was && !(self.from_zero && *was == 0);
                    if byte == 1035 && is > was { self.rises.insert((*was, *is)); }
                }
            }
            before = memory;
        }
        let end = self.console.scroll(&now);
        let flipped = (0..2).any(|k| (end[k] - start[k] - camera.position[k] + from[k]).rem_euclid(2 * SCREEN[k]) != 0); // no move to the camera, but a game over's screen can come so
        if !stays || flipped {
            fell.fill(false);
        }
        Some((fell, rose))
    }

    /// What changed for good, though in still it never had, in a try from state with the bytes of low set to 1; without what setting them does by itself, no
    /// button pressed. The same seed, the same buttons. None: the frames left don't pay for it.
    fn left_by(&mut self, state: &[u8], low: &[usize], seed: i64) -> Option<Vec<Mark>> {
        self.pays(2 * (STEPS + 2 * LOOK) + 2 * self.rules.patience.frozen_steps)?;
        let (start, dice) = (self.poked(state, low.iter().map(|&byte| (byte, 1))), &mut Dice::new(&[seed]));
        self.load(&start);
        self.press_any(STEPS, dice);
        let memory = self.memory();
        let mut new: Vec<u8> = self.memory_of(state).iter().zip(&memory).zip(&self.still).map(|((was, is), still)| (was ^ is) & still).collect();
        low.iter().for_each(|&byte| new[byte] = 0);
        for _ in 0..2 {
            if new.iter().all(|&bits| bits == 0) {
                return Some(Vec::new());
            }
            self.press_any(LOOK, dice);
            keep_bits(&mut new, &memory, &self.memory(), |differ| !differ);
        }
        if new.iter().all(|&bits| bits == 0) || self.over() {
            return Some(Vec::new());
        }
        self.load(&start);
        (0..STEPS + 2 * LOOK).for_each(|_| self.press(0));
        keep_bits(&mut new, &memory, &self.memory(), |differ| differ);
        Some(new.iter().enumerate().filter(|(_, &bits)| bits != 0).map(|(byte, &bits)| (byte, bits, memory[byte] & bits)).collect())
    }
}

fn keep_bits(bits: &mut [u8], memory: &[u8], other: &[u8], which: fn(u8) -> u8) {
    bits.iter_mut().zip(memory.iter().zip(other)).for_each(|(bits, (a, b))| *bits &= which(a ^ b));
}

fn without(marks: &[Mark], others: &[Mark]) -> Vec<Mark> {
    marks.iter().copied().filter(|mark| !others.contains(mark)).collect()
}

/// Whether a fair coin would fall up so often against down in fewer than WRONG of all cases.
fn surely_more(ups: u32, downs: u32) -> bool {
    let tosses = ups + downs;
    let ways = |k: u32| (0..k).fold(1.0, |ways, i| ways * f64::from(tosses - i) / f64::from(i + 1));
    (0..=downs).map(ways).sum::<f64>() < WRONG * 2f64.powi(tosses as i32)
}

fn lacks(marks: &[Mark], memory: impl Fn(usize) -> u8) -> bool {
    marks.iter().any(|&(byte, bits, now)| memory(byte) & bits != now)
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Boss {
    pub room: Point,
    /// The byte
    pub health: usize,
    pub death: Vec<Mark>,
}

/// The bosses that a run's dreams name, all of them, in the order they were dreamt. A room's come in the order they count for a save (level): as they were
/// first named, the likelier to win first among those of one asking. A later asking puts none before them: a place tells one health, and what the saves
/// kept by another had won would count for nothing. Of bytes that leave the same the first stands for all.
pub fn bosses(dreams: &[Dream]) -> Vec<Boss> {
    let rooms = rooms_by_mark(dreams);
    let mut leaves: Vec<((Point, usize), BTreeSet<Mark>)> = Vec::new();
    for dream in dreams {
        let mut found: Vec<&Found> = dream.found.iter().collect();
        found.sort_by_key(|found| (found.tries, found.byte));
        for found in found {
            let its: BTreeSet<Mark> = found.marks.iter().copied().filter(|mark| rooms[mark].contains(&dream.room)).collect();
            match leaves.iter_mut().find(|(who, _)| *who == (dream.room, found.byte)) {
                Some((_, marks)) => marks.extend(its),
                None if !its.is_empty() => leaves.push(((dream.room, found.byte), its)),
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

/// In a room of bosses, the health left of the first who lives for the save with this memory. One at most: a place for each pair of two healths would be thousands.
pub fn level(bosses: &[Boss], room: Point, memory: &[u8]) -> Option<Level> {
    let boss = bosses.iter().find(|boss| boss.room == room && lacks(&boss.death, |byte| memory[byte]))?;
    Some((boss.health, memory[boss.health]))
}

/// Whether a save's level is by a byte that is no boss's health in its room any more: else what a false name kept would stay for good. A byte that only lost
/// its turn keeps its saves: they may be the furthest along with him, or his killers.
pub fn outdated(bosses: &[Boss], room: Point, level: Option<Level>) -> bool {
    level.is_some_and(|(byte, _)| !bosses.iter().any(|boss| (boss.room, boss.health) == (room, byte)))
}

/// The saves furthest along with each of bosses, most in all: half of each one's share to those that won what he leaves, half to those against whom he has
/// little health, as many for each amount from the least up. For games keep a health in a slot: the least may be another monster's, or his before he is
/// there. saves: the most productive first, with where they are kept.
pub fn furthest<Id: Copy + Eq + Hash>(bosses: &[Boss], saves: &[(Id, Point, Option<Level>)], won: impl Fn(Id, &Boss) -> bool, most: usize) -> FxHashSet<Id> {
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
        let winners = saves.iter().map(|&(save, ..)| save).filter(|&save| won(save, boss));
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
    const HEALTH: usize = 7;
    const OTHER: usize = 8;
    const FLAGS: usize = 9;
    const KRAID: Mark = (FLAGS, 1, 1);
    const RIDLEY: Mark = (FLAGS, 2, 2);

    fn dream(room: Point, byte: usize, mark: Mark) -> Dream {
        Dream { room, played: 0, found: vec![Found { byte, marks: vec![mark], wins: 7, tries: 40 }], frames: 0 }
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
        let spared = |most, winner| furthest(&boss, &saves, |save: u64, _| Some(save) == winner, most).into_iter().collect::<BTreeSet<_>>();
        assert_eq!(spared(6, None), BTreeSet::from([0, 27, 25]));
        assert_eq!(spared(14, None), BTreeSet::from([0, 27, 25, 28, 20, 1, 26]));
        assert_eq!(spared(6, Some(24)), BTreeSet::from([0, 27, 25, 24]));
        assert!(furthest(&[], &saves, |_, _| true, 6).is_empty());
    }

    #[test]
    fn a_room_is_asked_once_it_was_played_for_as_long_as_asking_costs() {
        let played = |here| FxHashMap::from_iter([(HERE, here), (FAR, A_PIECE - 1), (BESIDE, 9 * A_PIECE)]);
        assert_eq!(due(&[], &played(A_PIECE)), [BESIDE, HERE]);
        let asked = Dream { room: HERE, played: A_PIECE, found: vec![], frames: 3 * A_PIECE };
        assert_eq!(due(std::slice::from_ref(&asked), &played(5 * A_PIECE - 1)), [BESIDE]);
        assert_eq!(due(&[asked], &played(5 * A_PIECE)), [BESIDE, HERE]);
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
