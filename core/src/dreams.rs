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
const LOANS: u32 = 64; // tries of a room, each with about half of the wins its save lacks: a thing that a win does once in 16 tries is missed 1 time in 8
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

/// One room where wins were lent once.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Lending {
    pub room: Point,
    pub played: u64,
    /// The wins that, lent alone, do something the run never saw
    pub found: Vec<(Win, Found)>,
    pub frames: u64,
}

/// The rooms to ask, those played longest first: where the crowd has played, since they were last asked, for as long as asking will cost. That is
/// price, and what they cost until now as well, so dreaming takes at most about as much as playing. before: rooms, played and spent, asking by asking. played: the frames of the tries begun in each room.
pub fn due(before: impl Iterator<Item = (Point, u64, u64)>, price: u64, played: &FxHashMap<Point, u64>) -> Vec<Point> {
    let mut asked: FxHashMap<Point, (u64, u64)> = FxHashMap::default();
    for (room, then, frames) in before {
        let (played, spent) = asked.entry(room).or_default();
        (*played, *spent) = (then, *spent + frames);
    }
    let pays = |room: &Point, now: u64| {
        let (then, spent) = asked.get(room).copied().unwrap_or_default();
        now.saturating_sub(then) >= price + spent
    };
    let mut rooms: Vec<_> = played.iter().filter(|&(room, &now)| pays(room, now)).map(|(&room, &now)| (std::cmp::Reverse(now), room)).collect();
    rooms.sort_unstable();
    rooms.into_iter().map(|(_, room)| room).collect()
}

/// One room asked on one console for frames at most. A room with much to ask isn't done by then: another seed goes on elsewhere in it.
pub fn ask(console: &mut Console, rules: &Rules, learned: Learned, asked: &Asked, frames: u64, seed: i64) -> Dream {
    let mut still: Vec<u8> = learned.known.differed.iter().map(|differed| !differed).collect();
    learned.lasting.iter().for_each(|&byte| still[byte] = 255);
    let player = Player { console, rules, still, frames: 0, most: frames };
    let mut asking = Asking { player, dice: Dice::new(&[seed, asked.room[0], asked.room[1]]), most: learned.most, states: &asked.states };
    let mut named = BTreeMap::new();
    if !asked.states.is_empty() {
        asking.judge(&by_winnings(asking.player.console, learned.lasting, &asked.states), &mut named); // None: the frames were spent before all was asked; what was named by then counts
    }
    Dream { room: asked.room, played: asked.played, found: named.into_values().collect(), frames: asking.player.frames }
}

/// One room's saves lent wins they lack, bit by bit: does something in memory change for good that never did in the whole run, and not without the loan?
pub fn lend(console: &mut Console, rules: &Rules, known: &Known, wins: &[Win], asked: &Asked, frames: u64, seed: i64) -> Lending {
    let player = Player { console, rules, still: known.differed.iter().map(|differed| !differed).collect(), frames: 0, most: frames };
    let mut asking = Asking { player, dice: Dice::new(&[seed, asked.room[0], asked.room[1]]), most: &[], states: &asked.states };
    let mut found = BTreeMap::new();
    asking.lend(wins, &mut found);
    Lending { room: asked.room, played: asked.played, found: found.into_iter().filter_map(|(win, found)| Some((win, found?))).collect(), frames: asking.player.frames }
}

/// The saves by what they have won for good. A draw takes one of these groups first: where a boss's killers crowd the room, he would hardly be asked of
/// anybody he lives for.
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
}

impl Asking<'_> {
    /// Sets some of the bytes that only fall here low, those that stand higher in the save drawn; when they win, presses the same buttons with each low alone,
    /// and asks those that win too for sure. named: what came of it. None: the frames are spent.
    fn judge(&mut self, groups: &[Vec<usize>], named: &mut BTreeMap<usize, Found>) -> Option<()> {
        let falling = self.only_falling(groups)?;
        let mut given_up = FxHashSet::default(); // byte, and whether the copies were strong
        while !falling.is_empty() {
            let (group, state, strong) = self.someone(groups);
            let memory = self.player.memory_of(&state);
            let open = |&byte: &usize| {
                memory[byte] > 1 && !named.contains_key(&byte) && !given_up.contains(&(byte, strong)) && !(strong && self.is_supply(byte))
            };
            let mut low: Vec<usize> = falling.iter().copied().filter(open).collect();
            self.dice.shuffle(&mut low);
            low.truncate(TOGETHER);
            let seed = self.dice.throw() as i64;
            self.alone(&state, &low.iter().map(|&byte| set_low(byte)).collect::<Vec<_>>(), seed, |asking, low, won| {
                match asking.won_alone(low, &groups[group], strong, won)? {
                    Some(found) => { named.insert(low.0, found); }
                    None => { given_up.insert((low.0, strong)); }
                }
                Some(())
            })?;
        }
        Some(())
    }

    /// found: each win that did something once, and what came of asking it for sure. None: the frames are spent.
    fn lend(&mut self, wins: &[Win], found: &mut BTreeMap<Win, Option<Found>>) -> Option<()> {
        let memories: Vec<Vec<u8>> = self.states.iter().map(|state| self.player.memory_of(state)).collect();
        let lacks = |save: usize, (byte, bits): Win| memories[save][byte] & bits == 0;
        for _ in 0..LOANS {
            let save = self.dice.below(self.states.len() as u64) as usize;
            let mut lent: Vec<Mark> = wins.iter().filter(|&&win| lacks(save, win) && !found.contains_key(&win)).map(|&(byte, bits)| (byte, bits, bits)).collect();
            lent.retain(|_| self.dice.below(2) == 1);
            if lent.is_empty() {
                continue;
            }
            let (state, seed) = (&self.states[save], self.dice.throw() as i64);
            self.alone(state, &lent, seed, |asking, loan, won| {
                let win = (loan.0, loan.1);
                let lacking: Vec<usize> = (0..memories.len()).filter(|&save| lacks(save, win)).collect();
                let sure = asking.won_alone(loan, &lacking, false, won)?;
                found.insert(win, sure);
                Some(())
            })?;
        }
        Some(())
    }

    /// Where a try with all of set leaves something, tells of each that by itself does so by the same buttons, and what they don't leave without it.
    fn alone(&mut self, state: &[u8], set: &[Mark], seed: i64, mut tell: impl FnMut(&mut Self, Mark, &[Mark]) -> Option<()>) -> Option<()> {
        if self.player.left_by(state, set, seed)?.is_empty() {
            return Some(());
        }
        let untouched = self.player.left_by(state, &[], seed)?;
        for &one in set {
            let won = without(&self.player.left_by(state, &[one], seed)?, &untouched);
            if !won.is_empty() {
                tell(self, one, &won)?;
            }
        }
        Some(())
    }

    /// The bytes that in untouched tries of saves that won the same fell and never rose while she was in the room, as a health does. Where he is dead another
    /// monster can take his slot, and a rise there says nothing of him.
    fn only_falling(&mut self, groups: &[Vec<usize>]) -> Option<Vec<usize>> {
        let size = self.player.still.len();
        let mut seen = vec![(vec![false; size], vec![false; size]); groups.len()];
        for _ in 0..UNTOUCHED {
            let (group, state, _) = self.someone(groups);
            let (down, up) = self.player.untouched(&state, &mut self.dice)?;
            let (fell, rose) = &mut seen[group];
            for byte in 0..size {
                fell[byte] |= down[byte];
                rose[byte] |= up[byte];
            }
        }
        Some((0..size).filter(|&byte| seen.iter().any(|(fell, rose)| fell[byte] && !rose[byte])).collect())
    }

    /// What setting one leaves, if by itself it leaves some of won clearly more often than the same buttons do when nothing is set, asked of the saves it won for.
    fn won_alone(&mut self, one: Mark, saves: &[usize], strong: bool, won: &[Mark]) -> Option<Option<Found>> {
        let (mut always, mut wins, mut losses, mut last) = (won.to_vec(), 0, 0, 0);
        for tries in 1.. {
            let (state, seed) = (self.copy(saves, strong), self.dice.throw() as i64);
            let [low, untouched] = [&[one][..], &[]].map(|low| self.player.left_by(&state, low, seed));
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

    /// One of groups, a copy of a save of it, and whether that was made strong.
    fn someone(&mut self, groups: &[Vec<usize>]) -> (usize, Vec<u8>, bool) {
        let (group, strong) = (self.dice.below(groups.len() as u64) as usize, self.dice.below(2) == 1);
        (group, self.copy(&groups[group], strong), strong)
    }

    /// A copy of one of saves; a strong one has all the supplies any save holds: a boss behind a door that ate every shot falls to the strong alone.
    fn copy(&mut self, saves: &[usize], strong: bool) -> Vec<u8> {
        let state = &self.states[saves[self.dice.below(saves.len() as u64) as usize]];
        self.player.poked(state, if strong { self.most.to_vec() } else { Vec::new() })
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
                    rose[byte] |= is > was;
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
        assert_eq!(due([].into_iter(), A_PIECE, &played(A_PIECE)), [BESIDE, HERE]);
        let asked = || [(HERE, A_PIECE, 3 * A_PIECE)].into_iter();
        assert_eq!(due(asked(), A_PIECE, &played(5 * A_PIECE - 1)), [BESIDE]);
        assert_eq!(due(asked(), A_PIECE, &played(5 * A_PIECE)), [BESIDE, HERE]);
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
