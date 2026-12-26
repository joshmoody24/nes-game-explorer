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
const PASSES: usize = 60; // times each byte is set low
const UNTOUCHED: u32 = 100; // tries that show which bytes only fall; and tries since its last win after which a byte is given up
const WINS: u32 = 7; // the unchanged copy winning none, luck brings that many in 1 of 128
/// Frames that asking a room costs if few bytes fall there and none wins.
const A_ROOM: u64 = (UNTOUCHED as u64 + PASSES as u64) * (STEPS * FRAMES_PER_STEP) as u64;
/// Frames that a room gets at a time: enough to see which bytes fall and to set its few low in every pass, or its thousand in some.
pub const A_PIECE: u64 = 4 * A_ROOM;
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

/// The rooms to ask, those played longest first: where the crowd has played, since they were last asked, for as long as asking will cost. That is at
/// first A_ROOM, then what they cost until now as well, so dreaming takes at most about as much as playing. played: the frames of the tries begun in each room.
pub fn due(before: &[Dream], played: &FxHashMap<Point, u64>) -> Vec<Point> {
    let mut asked: FxHashMap<Point, (u64, u64)> = FxHashMap::default();
    for dream in before {
        let (played, spent) = asked.entry(dream.room).or_default();
        (*played, *spent) = (dream.played, *spent + dream.frames);
    }
    let pays = |room: &Point, now: u64| {
        let (then, spent) = asked.get(room).copied().unwrap_or_default();
        now.saturating_sub(then) >= A_ROOM + spent
    };
    let mut rooms: Vec<_> = played.iter().filter(|&(room, &now)| pays(room, now)).map(|(&room, &now)| (std::cmp::Reverse(now), room)).collect();
    rooms.sort_unstable();
    rooms.into_iter().map(|(_, room)| room).collect()
}

/// One room asked on one console for frames at most. A room with much to ask isn't done by then: another seed goes on elsewhere in it.
pub fn ask(console: &mut Console, rules: &Rules, learned: Learned, asked: &Asked, frames: u64, seed: i64) -> Dream {
    let mut still: Vec<u8> = learned.known.differed.iter().map(|differed| !differed).collect();
    learned.lasting.iter().for_each(|&byte| still[byte] = 255);
    let player = Player { console, rules, frames: 0, most: frames };
    let mut asking = Asking { player, dice: Dice::new(&[seed, asked.room[0], asked.room[1]]), still, most: learned.most, states: &asked.states };
    let mut judged = BTreeMap::new();
    if !asked.states.is_empty() {
        asking.judge(&who_lacks(asking.player.console, learned.lasting, &asked.states), &mut judged); // None: the frames were spent before all was asked; what was judged by then counts
    }
    Dream { room: asked.room, played: asked.played, found: judged.into_values().flatten().collect(), frames: asking.player.frames }
}

/// The saves to draw from: all, and for each lasting bit that only some of them have, those that lack it. Who won something for good can't win it again,
/// and where his killers crowd the room a boss would hardly be asked of anybody he lives for.
fn who_lacks(console: &Console, lasting: &[usize], states: &[Vec<u8>]) -> Vec<Vec<usize>> {
    let held: Vec<Vec<u8>> = states.iter().map(|state| console.bytes(state, lasting)).collect();
    let bits = (0..lasting.len()).flat_map(|byte| (0..8).map(move |bit| (byte, 1 << bit)));
    let lacking = bits.map(|(byte, bit)| (0..held.len()).filter(|&save| held[save][byte] & bit == 0).collect::<Vec<_>>());
    std::iter::once((0..states.len()).collect()).chain(lacking.filter(|saves| !saves.is_empty() && saves.len() < states.len())).collect()
}

/// A part of things of which nothing can go: does(part) says whether that part will do, and all of things do. By halves, so a few asks for each thing left.
fn least_part(things: &[usize], does: &mut impl FnMut(&[usize]) -> Option<bool>) -> Option<Vec<usize>> {
    fn beside(kept: &[usize], things: &[usize], does: &mut impl FnMut(&[usize]) -> Option<bool>) -> Option<Vec<usize>> {
        if things.len() == 1 {
            return Some(things.to_vec());
        }
        let needed = |kept: &[usize], others: &[usize], things, does: &mut _| {
            let with = [kept, others].concat();
            if ask_unless_empty(&with, does)? { Some(Vec::new()) } else { beside(&with, things, does) }
        };
        let (first, second) = things.split_at(things.len() / 2);
        let of_second = needed(kept, first, second, does)?;
        let of_first = needed(kept, &of_second, first, does)?;
        Some([of_first, of_second].concat())
    }
    fn ask_unless_empty(part: &[usize], does: &mut impl FnMut(&[usize]) -> Option<bool>) -> Option<bool> {
        if part.is_empty() { Some(false) } else { does(part) }
    }
    if things.is_empty() { Some(Vec::new()) } else { beside(&[], things, does) }
}

struct Asking<'a> {
    player: Player<'a>,
    dice: Dice,
    still: Vec<u8>,
    most: &'a [Level],
    states: &'a [Vec<u8>],
}

impl Asking<'_> {
    /// Sets the bytes that only fall here low, a group at a time, and asks each that a win needs by itself. judged: what came of it, by the byte and whether
    /// she was strong. None: the frames are spent.
    fn judge(&mut self, groups: &[Vec<usize>], judged: &mut BTreeMap<(usize, bool), Option<Found>>) -> Option<()> {
        let mut falling = self.only_falling(groups);
        for _ in 0..PASSES {
            self.dice.shuffle(&mut falling);
            for together in falling.chunks(TOGETHER) {
                let (state, strong) = self.someone(groups);
                let low: Vec<usize> = together.iter().copied().filter(|&byte| !judged.contains_key(&(byte, strong)) && !(strong && self.is_supply(byte))).collect();
                let seed = self.dice.throw() as i64;
                let won = self.player.left_by(&state, &low, seed, &self.still)?;
                if won.is_empty() {
                    continue;
                }
                let (player, still) = (&mut self.player, &self.still);
                for byte in least_part(&low, &mut |part| Some(player.left_by(&state, part, seed, still)?.iter().any(|mark| won.contains(mark))))? {
                    let found = self.won_alone(byte, strong, &won)?;
                    judged.insert((byte, strong), found);
                }
            }
        }
        Some(())
    }

    /// The bytes that in untouched tries fell and never rose while she was in the room, as a health does. What changes in them is no longer still.
    fn only_falling(&mut self, groups: &[Vec<usize>]) -> Vec<usize> {
        let (mut fell, mut rose) = (vec![false; self.still.len()], vec![false; self.still.len()]);
        for _ in 0..UNTOUCHED {
            let (state, _) = self.someone(groups);
            let (down, up) = self.player.untouched(&state, &mut self.dice);
            let (was, is) = (self.player.memory_of(&state), self.player.memory());
            for byte in 0..self.still.len() {
                fell[byte] |= down[byte];
                rose[byte] |= up[byte];
                self.still[byte] &= !(was[byte] ^ is[byte]);
            }
        }
        (0..self.still.len()).filter(|&byte| fell[byte] && !rose[byte]).collect()
    }

    /// byte, if it wins by itself, asked of saves that lack what it won.
    fn won_alone(&mut self, byte: usize, strong: bool, won: &[Mark]) -> Option<Option<Found>> {
        let lacking: Vec<usize> = (0..self.states.len()).filter(|&save| lacks(won, |byte| self.player.console.byte(&self.states[save], byte))).collect();
        let (mut marks, mut wins, mut last) = (None::<Vec<Mark>>, 0, 0);
        for tries in 1.. {
            if tries - last > UNTOUCHED {
                break;
            }
            let (state, seed) = (self.copy(&lacking, strong), self.dice.throw() as i64);
            let left = self.player.left_by(&state, &[byte], seed, &self.still)?;
            if left.is_empty() {
                continue;
            }
            (wins, last) = (wins + 1, tries);
            let always = marks.map_or_else(|| left.clone(), |marks| marks.into_iter().filter(|mark| left.contains(mark)).collect());
            if wins == WINS {
                return Some((!always.is_empty()).then_some(Found { byte, marks: always, wins, tries }));
            }
            marks = Some(always);
        }
        Some(None)
    }

    /// A copy of a save of one of groups, and whether it was made strong.
    fn someone(&mut self, groups: &[Vec<usize>]) -> (Vec<u8>, bool) {
        let (group, strong) = (&groups[self.dice.below(groups.len() as u64) as usize], self.dice.below(2) == 1);
        (self.copy(group, strong), strong)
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

    fn wait(&mut self, steps: u32) {
        (0..steps).for_each(|_| self.press(0));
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

    /// Whether the frames left pay for a question more.
    fn pays(&self) -> bool {
        let a_try = u64::from((STEPS + 2 * LOOK) * FRAMES_PER_STEP);
        self.frames + 2 * a_try + self.rules.patience.probe_frames() <= self.most
    }

    /// Which bytes fell and which rose in an untouched try. None counts as fallen if she left the room: as the next one loads, its number and its walls fall too.
    fn untouched(&mut self, state: &[u8], dice: &mut Dice) -> (Vec<bool>, Vec<bool>) {
        self.load(state);
        let rules = self.rules;
        let start = self.console.scroll(state);
        let mut camera = Camera::new(&rules.whereabouts, self.console, state, [0, 0]);
        let (from, mut anchors) = (camera.position, Anchors::default());
        self.press(0);
        let (mut now, mut stays) = (self.now(), true);
        stays &= self.console.scroll(&now) == start; // not a save in the middle of coming in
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
        (fell, rose)
    }

    /// What changed for good, though in still it never had, in a try from state with the bytes of low set to 1; without what the same copy left alone comes to.
    /// The same seed, the same try. None: the frames left don't pay for it.
    fn left_by(&mut self, state: &[u8], low: &[usize], seed: i64, still: &[u8]) -> Option<Vec<Mark>> {
        if !self.pays() {
            return None;
        }
        let (start, dice) = (self.poked(state, low.iter().map(|&byte| (byte, 1))), &mut Dice::new(&[seed]));
        self.load(&start);
        self.press_any(STEPS, dice);
        let memory = self.memory();
        let mut new: Vec<u8> = self.memory_of(state).iter().zip(&memory).zip(still).map(|((was, is), still)| (was ^ is) & still).collect();
        low.iter().for_each(|&byte| new[byte] = 0);
        let without = |new: &mut [u8], now: Vec<u8>, stays: fn(u8) -> u8| new.iter_mut().zip(now.iter().zip(&memory)).for_each(|(new, (now, was))| *new &= stays(now ^ was));
        for _ in 0..2 {
            if new.iter().all(|&bits| bits == 0) {
                return Some(Vec::new());
            }
            self.press_any(LOOK, dice);
            without(&mut new, self.memory(), |differs| !differs);
        }
        if new.iter().all(|&bits| bits == 0) || self.over() {
            return Some(Vec::new());
        }
        self.load(&start);
        self.wait(STEPS + 2 * LOOK);
        without(&mut new, self.memory(), |differs| differs);
        Some(new.iter().enumerate().filter(|(_, &bits)| bits != 0).map(|(byte, &bits)| (byte, bits, memory[byte] & bits)).collect())
    }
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
        let played = |here| FxHashMap::from_iter([(HERE, here), (FAR, A_ROOM - 1), (BESIDE, 9 * A_ROOM)]);
        assert_eq!(due(&[], &played(A_ROOM)), [BESIDE, HERE]);
        let asked = Dream { room: HERE, played: A_ROOM, found: vec![], frames: 3 * A_ROOM };
        assert_eq!(due(std::slice::from_ref(&asked), &played(5 * A_ROOM - 1)), [BESIDE]);
        assert_eq!(due(&[asked], &played(5 * A_ROOM)), [BESIDE, HERE]);
    }

    #[test]
    fn the_least_part_is_all_that_is_needed_and_no_more() {
        let things: Vec<usize> = (0..32).collect();
        for needed in [vec![5], vec![0, 31], vec![3, 4, 17]] {
            let mut asks = 0;
            let mut does = |part: &[usize]| { asks += 1; Some(needed.iter().all(|thing| part.contains(thing))) };
            assert_eq!(least_part(&things, &mut does), Some(needed.clone()));
            assert!(asks <= 14 * needed.len(), "{asks}");
        }
        assert_eq!(least_part(&things, &mut |_| None), None);
    }

    #[test]
    fn a_bit_that_differed_once_never_counts_again() {
        let mut known = Known::default();
        [[5, 1], [5, 2], [5, 1]].iter().for_each(|memory| known.see(memory));
        assert_eq!(known.differed, [0, 3]);
    }
}
