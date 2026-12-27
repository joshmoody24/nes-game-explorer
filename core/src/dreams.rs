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
use crate::lend::{holding, loan, End, Thing};
use crate::listening::probe;
use crate::place::{Camera, Point, SCREEN};
use crate::play::{Rules, FRAMES_PER_STEP};

// Measured in the rooms of Metroid's two bosses, nowhere else:
pub(crate) const STEPS: u32 = 200; // buttons a try presses: with 350, as lend.rs has, Metroid's healths were named half as often in as many frames
pub(crate) const LOOK: u32 = 75; // steps between looks at whether a change stays, some 5 s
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
/// A bit of a byte that somebody won and kept.
pub type Win = (usize, u8);
/// A boss's health byte, and how much of it is left.
pub type Level = (usize, u8);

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
    /// Whether things were lent and numbers set low in one asking (both.rs); the next two are empty otherwise
    pub both: bool,
    /// What it won with nothing set low
    pub left: Vec<Mark>,
    pub ends: Vec<End>,
    pub found: Vec<Found>,
    pub frames: u64,
    pub seed: i64,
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

/// The rooms in the order to ask them: least dreamt in first, of those the longest played. Dreams miss by bad luck, so a room mustn't wait long for its next.
pub fn least_dreamt<'a>(mut rooms: Vec<Point>, before: impl IntoIterator<Item = &'a Dream>, played: &FxHashMap<Point, u64>) -> Vec<Point> {
    let mut spent: FxHashMap<Point, u64> = FxHashMap::default();
    before.into_iter().for_each(|dream| *spent.entry(dream.room).or_default() += dream.frames);
    rooms.sort_by_key(|room| (spent.get(room).copied(), std::cmp::Reverse(played.get(room).copied()), *room));
    rooms
}

/// One room asked on one console for frames at most. A room with much to ask isn't done by then: another seed goes on elsewhere in it.
pub fn ask(console: &mut Console, rules: &Rules, learned: Learned, asked: &Asked, frames: u64, seed: i64) -> Dream {
    let player = Player::new(console, rules, learned.still(), frames);
    let is_supply = |byte: usize| learned.things.iter().any(|thing| thing.byte == byte && thing.is_amount());
    let deaths = learned.bosses.iter().filter(|boss| boss.room == asked.room).flat_map(|boss| &boss.death);
    let undone = deaths.filter(|mark| !is_supply(mark.0)).map(|&(byte, bits, now)| (byte, bits, !now & bits)).collect();
    let mut asking = Asking { player, dice: Dice::new(&[seed, asked.room[0], asked.room[1]]), things: learned.things, undone, asked };
    let mut judged = Judged::default();
    if !asked.origins.is_empty() {
        asking.judge(&mut judged); // None: the frames were spent before all was asked; what was named by then counts
    }
    Dream { room: asked.room, found: judged.named.into_values().collect(), frames: asking.player.frames, seed, ..Dream::default() }
}

/// Bytes asked about, and what came of it.
#[derive(Default)]
pub(crate) struct Judged {
    pub named: BTreeMap<usize, Found>,
    given_up: FxHashSet<usize>,
}

impl Judged {
    pub fn is_open(&self, byte: usize) -> bool {
        !self.named.contains_key(&byte) && !self.given_up.contains(&byte)
    }
}

struct Asking<'a> {
    player: Player<'a>,
    dice: Dice,
    things: &'a [Thing],
    /// What his death leaves, as it was before
    undone: Vec<Mark>,
    asked: &'a Asked,
}

impl Asking<'_> {
    /// Asks of the bytes that mostly fall here until the frames are spent: then None.
    fn judge(&mut self, judged: &mut Judged) -> Option<()> {
        let falling = self.falling()?;
        while !falling.is_empty() {
            let state = self.someone()?;
            self.player.weaken(&state, &falling, judged, &mut self.dice)?;
        }
        Some(())
    }

    fn falling(&mut self) -> Option<Vec<usize>> {
        let mut balance = vec![0; self.player.still.len()];
        for _ in 0..UNTOUCHED {
            let state = self.someone()?;
            weigh(&mut balance, self.player.untouched(&state, &mut self.dice)?);
        }
        Some(falling(&balance, self.things))
    }

    /// A copy of one of the origins, lent things and led into the room.
    fn someone(&mut self) -> Option<Vec<u8>> {
        loop {
            self.player.pays(1)?;
            let origin = &self.asked.origins[self.dice.below(self.asked.origins.len() as u64) as usize];
            let memory = self.player.memory_of(&origin.state);
            let lent = self.player.poked(&origin.state, holding(self.things, &memory, &loan(self.things, &memory, &mut self.dice)));
            let copy = self.player.poked(&lent, with_bits(&self.player.memory_of(&lent), &self.undone));
            if let Some(state) = self.player.led_in(copy, origin, self.asked.room)? {
                return Some(state);
            }
        }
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
    fn led_in(&mut self, copy: Vec<u8>, origin: &Origin, room: Point) -> Option<Option<Vec<u8>>> {
        if origin.way_in.is_empty() {
            return Some(Some(copy));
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
        Some(is_in.then_some(now))
    }

    /// Whether the game no longer answers to buttons: a game over, an ending.
    pub fn over(&mut self) -> bool {
        let patience = &self.rules.patience;
        self.frames += patience.probe_frames();
        let here = self.now();
        probe(self.console, patience, &here).expect("a copy plays").0 <= patience.frozen_diff
    }

    /// Whether the game no longer answers a little after these bits were set in state: at once, Metroid still did.
    fn is_deaf(&mut self, state: &[u8], set: &[Mark]) -> bool {
        self.load(&self.poked(state, with_bits(&self.memory_of(state), set)));
        (0..self.rules.patience.frozen_steps).for_each(|_| self.press(0));
        self.over()
    }

    pub fn poked(&self, state: &[u8], values: impl IntoIterator<Item = Level>) -> Vec<u8> {
        let [own, cartridge] = self.console.memory_pieces();
        let mut copy = state.to_vec();
        for (byte, value) in values {
            copy[if byte < own.len() { own.start + byte } else { cartridge.start + byte - own.len() }] = value;
        }
        copy
    }

    /// Sets some of the falling bytes low, those that stand higher in the state; when they win, presses the same buttons with each low alone, and asks
    /// those that win too for sure. None: the frames are spent.
    pub fn weaken(&mut self, state: &[u8], falling: &[usize], judged: &mut Judged, dice: &mut Dice) -> Option<()> {
        let (memory, stack) = (self.memory_of(state), self.console.stack(state));
        let mut low: Vec<usize> = falling.iter().copied().filter(|&byte| memory[byte] > 1 && !stack.contains(&byte) && judged.is_open(byte)).collect();
        dice.shuffle(&mut low);
        low.truncate(TOGETHER.min(low.len().div_ceil(2))); // never all: one that spoils a win when low would spoil every try
        let low: Vec<Mark> = low.into_iter().map(set_low).collect();
        self.pays((2 + low.len() as u32) * 3 * self.rules.patience.frozen_steps)?;
        let halting = self.halting(state, &low);
        if !halting.is_empty() {
            judged.given_up.extend(halting);
            return Some(());
        }
        let seed = dice.throw() as i64;
        self.alone(state, &low, seed, |player, low, won| {
            match player.won_alone(low, state, won, dice)? {
                Some(found) => { judged.named.insert(low.0, found); }
                None => { judged.given_up.insert(low.0); }
            }
            Some(())
        })
    }

    /// Which of these by itself stops the game from answering, as a copy of one of the console's own registers can: no try with it low could win.
    fn halting(&mut self, state: &[u8], set: &[Mark]) -> Vec<usize> {
        if !self.is_deaf(state, set) || self.is_deaf(state, &[]) {
            return Vec::new();
        }
        set.iter().filter(|&&one| self.is_deaf(state, &[one])).map(|one| one.0).collect()
    }

    /// Where a try with all of set leaves something, tells of each that by itself does so by the same buttons, and what they don't leave without it.
    fn alone(&mut self, state: &[u8], set: &[Mark], seed: i64, mut tell: impl FnMut(&mut Self, Mark, &[Mark]) -> Option<()>) -> Option<()> {
        let left = self.left_by(state, set, seed)?;
        let untouched = if left.is_empty() { Vec::new() } else { self.left_by(state, &[], seed)? };
        if without(&left, &untouched).is_empty() {
            return Some(()); // who is lent much leaves marks with nothing set
        }
        for &one in set {
            let won = without(&self.left_by(state, &[one], seed)?, &untouched);
            if !won.is_empty() {
                tell(self, one, &won)?;
            }
        }
        Some(())
    }

    /// What setting one leaves, if by itself it leaves some of won clearly more often than the same buttons do when nothing is set, asked of the copy it won for.
    fn won_alone(&mut self, one: Mark, state: &[u8], won: &[Mark], dice: &mut Dice) -> Option<Option<Found>> {
        let (mut always, mut wins, mut losses, mut last) = (won.to_vec(), 0, 0, 0);
        for tries in 1.. {
            let seed = dice.throw() as i64;
            let [low, untouched] = [&[one][..], &[]].map(|low| self.left_by(state, low, seed));
            let (low, untouched) = (low?, untouched?);
            let ahead = without(&low, &untouched);
            if always.iter().any(|mark| ahead.contains(mark)) {
                always.retain(|mark| ahead.contains(mark));
                (wins, last) = (wins + 1, tries);
            }
            losses += u32::from(without(&untouched, &low).iter().any(|mark| won.contains(mark)));
            if surely_more(wins, losses) {
                return Some(Some(Found { byte: one.0, marks: always, wins, tries }));
            }
            if tries - last > PATIENCE || losses > LOSSES {
                break;
            }
        }
        Some(None)
    }

    /// Which bytes fell and which rose in an untouched try. None: the frames left don't pay for it.
    fn untouched(&mut self, state: &[u8], dice: &mut Dice) -> Option<(Vec<bool>, Vec<bool>)> {
        self.pays(1 + STEPS + LOOK)?;
        self.load(state);
        let mut camera = Camera::new(&self.rules.whereabouts, self.console, state, [0, 0]);
        self.press(0);
        let now = self.now();
        let mut falls = Falls::new(self.console, state, &now, camera.position);
        let waited = std::iter::repeat_n(0, LOOK as usize); // so that a scroll begun is seen
        for button in self.any_buttons(STEPS, dice).into_iter().chain(waited) {
            self.press(button);
            let now = self.now();
            camera.step(self.console, &now);
            falls.follow(&camera);
            falls.count(self.memory_of(&now));
        }
        Some(falls.told(&camera))
    }

    /// What changed for good, though in still it never had, in a try from state with these bits set; without them, and without what setting them does by itself, no
    /// button pressed. The same seed, the same buttons. None: the frames left don't pay for it.
    fn left_by(&mut self, state: &[u8], set: &[Mark], seed: i64) -> Option<Vec<Mark>> {
        self.pays(2 * (STEPS + 2 * LOOK) + 2 * self.rules.patience.frozen_steps)?;
        let (start, dice) = (self.poked(state, with_bits(&self.memory_of(state), set)), &mut Dice::new(&[seed]));
        self.load(&start);
        self.press_any(STEPS, dice);
        let memory = self.memory();
        let mut new: Vec<u8> = self.memory_of(state).iter().zip(&memory).zip(&self.still).map(|((was, is), still)| (was ^ is) & still).collect();
        set.iter().for_each(|&(byte, bits, _)| new[byte] &= !bits);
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

/// Which bytes fall and which rise in a try while she is in the room where it began. None counts as fallen if she left it: as the next one loads, its
/// number and its walls fall too.
pub(crate) struct Falls {
    /// The picture's scroll at the start, and where she was
    start: Point,
    from: Point,
    stays: bool,
    before: Vec<u8>,
    fell: Vec<bool>,
    rose: Vec<bool>,
}

impl Falls {
    /// now: state after a step without a button.
    pub fn new(console: &Console, state: &[u8], now: &[u8], from: Point) -> Self {
        let (start, before) = (console.scroll(state), console.whole_memory(now));
        let stays = console.scroll(now) == start; // not a save in the middle of coming in
        Falls { start, from, stays, fell: vec![false; before.len()], rose: vec![false; before.len()], before }
    }

    pub fn follow(&mut self, camera: &Camera) {
        self.stays &= camera.sure() && (0..2).all(|k| 2 * (camera.position[k] - self.from[k]).abs() < SCREEN[k]);
    }

    pub fn count(&mut self, memory: Vec<u8>) {
        if self.stays {
            for (byte, (was, is)) in self.before.iter().zip(&memory).enumerate() {
                self.fell[byte] |= is < was && *was > 1; // so that 1 is low for it
                self.rose[byte] |= is > was;
            }
        }
        self.before = memory;
    }

    /// camera: at the try's end.
    pub fn told(&mut self, camera: &Camera) -> (Vec<bool>, Vec<bool>) {
        let moved = |k: usize| camera.scroll[k] - self.start[k] - camera.position[k] + self.from[k];
        let flipped = (0..2).any(|k| moved(k).rem_euclid(2 * SCREEN[k]) != 0); // no move to the camera, but a game over's screen can come so
        if !self.stays || flipped {
            self.fell.fill(false);
        }
        (std::mem::take(&mut self.fell), std::mem::take(&mut self.rose))
    }
}

/// Adds a try to how many more times each byte only fell than it rose: a rise alone says little, for another monster can hold the same byte.
pub(crate) fn weigh(balance: &mut [i32], (fell, rose): (Vec<bool>, Vec<bool>)) {
    balance.iter_mut().zip(fell.into_iter().zip(rose)).for_each(|(balance, (fell, rose))| *balance += i32::from(fell && !rose) - i32::from(rose));
}

/// The bytes that fall as a health does, by weigh. Never a supply: she has the most of it.
pub(crate) fn falling(balance: &[i32], things: &[Thing]) -> Vec<usize> {
    let is_supply = |byte: usize| things.iter().any(|thing| thing.is_amount() && thing.byte == byte);
    (0..balance.len()).filter(|&byte| balance[byte] > 0 && !is_supply(byte)).collect()
}

fn set_low(byte: usize) -> Mark {
    (byte, 255, 1)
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

pub fn lacks(marks: &[Mark], memory: impl Fn(usize) -> u8) -> bool {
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
        Dream { room, found: vec![Found { byte, marks: vec![mark], wins: 7, tries: 40 }], ..Dream::default() }
    }

    #[test]
    fn a_byte_that_halts_the_game_when_low_is_found_among_others() {
        let [core, tiny] = ["QUICKNES_CORE", "TINY_ROM"].map(|name| std::path::PathBuf::from(std::env::var_os(name).expect("run in the flake's shell")));
        let mut console = Console::open(&core, &tiny, None).unwrap();
        [(0, 200), (crate::console::START, 8), (0, 200)].into_iter().for_each(|(buttons, frames)| console.hold(buttons, frames));
        let nobody = crate::player::Player { bytes: vec![], scrolled: [true, true] };
        let rules: Rules = serde_json::from_value(crate::game::settings(nobody, true, false, 1)["rules"].take()).unwrap();
        let state = console.now().unwrap();
        let halting = console.stack(&state).start; // where the code goes back to
        let mut player = Player::new(&mut console, &rules, vec![], A_PIECE);
        assert_eq!(player.halting(&state, &[5, halting, 6].map(set_low)), [halting]);
        const NONE: [usize; 0] = [];
        assert_eq!(player.halting(&state, &[5, 6].map(set_low)), NONE);
        let halted = player.poked(&state, [(halting, 1)]);
        assert_eq!(player.halting(&halted, &[5, 6].map(set_low)), NONE, "nor is one to blame for a game that heeds nothing without it");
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
    fn the_room_least_dreamt_in_is_next_and_of_those_the_longest_played() {
        let dreamt = |room, frames| Dream { room, frames, ..Dream::default() };
        let played = FxHashMap::from_iter([(HERE, 9), (FAR, 1), (BESIDE, 2)]);
        let order = |before: &[Dream]| least_dreamt(vec![HERE, FAR, BESIDE], before, &played);
        assert_eq!(order(&[]), [HERE, BESIDE, FAR]);
        assert_eq!(order(&[dreamt(HERE, 5), dreamt(BESIDE, 3), dreamt(BESIDE, 3)]), [FAR, HERE, BESIDE]);
    }

    #[test]
    fn a_loan_leaves_the_rest_of_its_byte_as_it_was() {
        assert_eq!(with_bits(&[4, 9], &[(0, 1, 1), (0, 2, 2), set_low(1)]), BTreeMap::from([(0, 7), (1, 1)]));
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
