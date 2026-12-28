//! Dreams: a copy of one of a room's saves holds what any save holds, she presses random buttons, and whatever happens is asked further. A new room or a lasting
//! change: with how little of it do the same buttons still do that (lend.rs)? A number that moved: what if that went on happening? The step that moved it is played
//! again on what it made of it, and so on, whichever way it goes. Where that step does something new after what it had done before, she plays on from there, and we see
//! whether something that never once changed in the whole run changes and stays: a barrier hit often enough is gone. The dream goes on from there and asks the same
//! again, so a room behind two barriers takes both of them gone. The number becomes a level of the place (level), so that the crowd takes it further for real; that
//! it is worth it is only a guess. Only what was found leaves this module, never a state.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::hash::{BuildHasher, Hash};
use std::rc::Rc;

use rustc_hash::{FxBuildHasher, FxHashMap, FxHashSet};
use serde::{Deserialize, Deserializer, Serialize};

use crate::console::Console;
use crate::dice::Dice;
use crate::lend::{self, End, Lender, Line, Thing};
use crate::listening::probe;
use crate::place::{Camera, Point, Whereabouts};
use crate::play::{Rules, FRAMES_PER_STEP};

pub const TRIES: usize = 16; // of an asking, and again from each win: few, so that each room soon has its first. What they begin is asked to its end
const STEPS: u32 = 200; // that a number moved on has to do something
pub(crate) const LOOK: u32 = 75; // steps between looks at whether a change stays, some 5 s
const WRONG: f64 = 0.01; // how often luck alone may name a byte that does nothing
pub(crate) const A_TRY: u64 = (lend::STEPS * FRAMES_PER_STEP) as u64; // frames
/// The frames of an asking in which nothing lasting comes: half of them ask about numbers
pub const AN_ASKING: u64 = 2 * TRIES as u64 * A_TRY;
// By feel; at Kraid's and Ridley's rooms 124 of 125 false names went by both:
const NEAR: i64 = 2; // rooms
const OF_THE_PLACE: f64 = 0.5;
const SELDOM: u32 = 20; // second askings: of ten, Metroid's bosses, barrier and most red doors held in 1 to 10, and 114 other names that didn't count in none

/// A byte, bits of it that nobody ever changed in play, and what they became.
pub type Mark = (usize, u8, u8);
/// Numbers that win something, and what their wins leave.
pub type Leaves = BTreeMap<Move, Vec<Mark>>;
/// A bit of a byte that somebody won and kept.
pub type Win = (usize, u8);
/// A byte and which way it goes.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
#[serde(from = "i64", into = "i64")]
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

/// One that falls is its byte alone, as files had it when all were taken to fall; one that rises is what no byte is: less than 0.
impl From<i64> for Move {
    fn from(written: i64) -> Self {
        let rises = written < 0;
        Move { byte: if rises { !written } else { written } as usize, rises }
    }
}

impl From<Move> for i64 {
    fn from(Move { byte, rises }: Move) -> Self {
        if rises { !(byte as i64) } else { byte as i64 }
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
    /// All that some save holds (goals::to_lend)
    pub things: &'a [Thing],
    /// Where somebody stood
    pub rooms: &'a FxHashSet<Point>,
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
#[derive(Clone)]
pub struct Origin {
    pub state: Vec<u8>,
    pub position: Point,
    /// The buttons that lead from there into the room; none: it is in the room
    pub way_in: Vec<u16>,
}

#[derive(Clone)]
pub struct Asked {
    pub room: Point,
    /// Of as many saves as may be, for each begins as many tries as any other
    pub origins: Vec<Origin>,
    /// That earlier askings of the room gave
    pub names: Leaves,
}

/// One room asked once.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)] // files from before there was one way of dreaming tell less of some
pub struct Dream {
    pub room: Point,
    /// Each room once
    pub ends: Vec<End>,
    pub found: Vec<Found>,
    /// Of what an earlier asking or try had named
    pub again: Vec<Again>,
    /// How many times she played on, each time holding all there is; None: an asking of before that lent nothing
    pub tries: Option<u64>,
    /// With all that was asked of what happened in them
    pub frames: u64,
    pub seed: i64,
}

/// Those that lent something and set a number low in one asking said so in `both`.
pub fn read_of_any_time<'de, D: Deserializer<'de>>(from: D) -> Result<Vec<Dream>, D::Error> {
    #[derive(Deserialize)]
    struct Any {
        #[serde(flatten)]
        dream: Dream,
        #[serde(default)]
        both: bool,
    }
    let dreams = Vec::<Any>::deserialize(from)?.into_iter();
    Ok(dreams.map(|Any { dream, both }| if both { dream.of_before() } else { dream }).collect())
}

impl Dream {
    /// A lending of before told of no tries: its frames, whatever they went to, count as tries, and she came with the last.
    pub fn of_before(mut self) -> Dream {
        let tries = self.frames.div_ceil(A_TRY).max(1);
        self.ends.iter_mut().for_each(|end| end.at = tries);
        Dream { tries: Some(tries), ..self }
    }

    pub fn came_to(&self, end: Point) -> Option<&End> {
        self.ends.iter().find(|came| came.room == end)
    }

    /// The frames of its tries until one came there, or of all.
    pub fn frames_until(&self, end: Point) -> u64 {
        A_TRY * self.came_to(end).map(|came| came.at).or(self.tries).unwrap_or(0)
    }
}

/// How often a name held when it was asked again, and how often not; never either if its number didn't move, or she held already what it leaves.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Again {
    pub number: Move,
    pub held: u32,
    pub failed: u32,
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

/// One room asked once, on one console.
pub fn ask(console: &mut Console, rules: &Rules, learned: Learned, asked: &Asked, seed: i64) -> Dream {
    let mut lender = Lender::new(Player::new(console, rules, learned.still()), learned.known.never_changed(), learned.rooms, learned.things);
    let (mut moves, mut dice) = (Moves { names: asked.names.clone(), again: asked.names.keys().map(|&name| (name, [0, 0])).collect(), ..Moves::default() }, Dice::new(&[seed, asked.room[0], asked.room[1]]));
    let origins: Vec<Rc<Origin>> = asked.origins.iter().cloned().map(Rc::new).collect();
    let mut origins = origins.iter().cycle();
    let mut to_try = vec![None; TRIES]; // from the line that won something, or None: from any
    while let Some(winner) = to_try.pop() {
        let Some(origin) = origins.next() else { break };
        let buttons = lender.player.any_buttons(lend::STEPS, &mut dice);
        let Some(line) = winner.or_else(|| lender.one_to_go_on(&mut dice)).or_else(|| lender.copy(origin, asked.room, &mut dice)) else { continue };
        let mut watched = Watched::new(asked.room, &line);
        lender.follow(line.clone(), buttons.clone(), |console, camera, now| watched.see(console, rules, camera, now));
        if let Some(won) = moves.ask(&mut lender.player, &watched, &buttons, learned.things, &mut dice).filter(|won| lender.is_news(&won.things)) {
            to_try.extend(vec![Some(lender.after(&line, &buttons, &won, asked.room)); TRIES]);
        }
    }
    let Lender { player, tries, ends, .. } = lender;
    let again = moves.again.into_iter().map(|(number, [held, failed])| Again { number, held, failed }).collect();
    Dream { room: asked.room, ends, found: moves.found.into_values().collect(), again, tries: Some(tries), frames: player.frames, seed }
}

/// A try, step by step.
pub(crate) struct Watched {
    room: Point,
    /// At the start and after each step
    moments: Vec<Moment>,
}

#[derive(Clone)]
struct Moment {
    state: Vec<u8>,
    position: Point,
    /// Whether she was in the room for sure
    here: bool,
}

/// A step that won something once a number was moved on before it.
pub(crate) struct Won {
    pub step: usize,
    /// The bits that this left; of a number with a name those that it is known to leave, for goals know nothing of others
    pub things: Vec<Thing>,
    /// What the step made of it
    pub now: Vec<u8>,
    pub now_at: Point,
}

impl Watched {
    pub fn new(room: Point, line: &Line) -> Self {
        Watched { room, moments: vec![Moment { state: line.now.clone(), position: line.now_at, here: line.room == Some(room) }] }
    }

    pub fn see(&mut self, console: &Console, rules: &Rules, camera: &Camera, now: &[u8]) {
        self.moments.push(self.moment(console, &rules.whereabouts, camera, now));
    }

    fn moment(&self, console: &Console, whereabouts: &Whereabouts, camera: &Camera, now: &[u8]) -> Moment {
        let place = whereabouts.place(camera.position, camera.scroll, &console.whole_memory(now), &[]);
        Moment { state: now.to_vec(), position: camera.position, here: camera.sure() && place.room() == Some(self.room) }
    }

    /// The step once a number was moved on before it. The picture may not have scrolled as far as in the try: by the try's position she would be a room off.
    fn moved_on(&self, console: &Console, whereabouts: &Whereabouts, step: usize, now: &[u8]) -> Moment {
        let before = &self.moments[step];
        let mut camera = Camera::new(whereabouts, console, &before.state, before.position);
        camera.step(console, now);
        self.moment(console, whereabouts, &camera, now)
    }

    /// Of each byte the steps that moved it up, and those that moved it down. Not while another room comes in: that moves everything.
    fn moved(&self, console: &Console) -> BTreeMap<Move, Vec<usize>> {
        let mut moved: BTreeMap<Move, Vec<usize>> = BTreeMap::new();
        for (step, pair) in self.moments.windows(2).enumerate().filter(|(_, pair)| pair.iter().all(|moment| moment.here)) {
            let [before, after] = [0, 1].map(|k| console.whole_memory(&pair[k].state));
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
    /// Given so far, by this asking or one before
    names: Leaves,
    pub found: BTreeMap<Move, Found>,
    again: BTreeMap<Move, [u32; 2]>,
    asked: FxHashMap<Move, u32>,
    /// In how many tries each came
    seen: FxHashMap<Move, u32>,
    /// Frames that asking cost where nothing came of it
    in_vain: u64,
}

impl Moves {
    /// Asks about numbers that moved in the try, up and down by turns, whoever was asked least first, of those what has a name, then the ones that seldom move, for the others will come again, until one wins something or asking in vain has cost as much as all else. Never about a supply: she has the most of it;
    /// nor about a name whose wins leave what she holds: she can win nothing there, which says nothing against the name.
    pub fn ask(&mut self, player: &mut Player, watched: &Watched, buttons: &[u16], things: &[Thing], dice: &mut Dice) -> Option<Won> {
        let stack = player.console.stack(&watched.moments[0].state);
        let memory = player.memory_of(&watched.moments[0].state);
        let is_supply = |byte: usize| things.iter().any(|thing| thing.is_amount() && thing.byte == byte);
        let mut moved: Vec<(Move, Vec<usize>)> = watched.moved(player.console).into_iter().collect();
        moved.retain(|(way, _)| self.names.get(way).is_none_or(|leaves| can_win(leaves, &memory)));
        moved.retain(|(way, _)| !stack.contains(&way.byte) && !is_supply(way.byte) && self.again.get(way).is_none_or(|[held, _]| *held == 0));
        dice.shuffle(&mut moved);
        moved.iter().for_each(|(way, _)| *self.seen.entry(*way).or_default() += 1);
        moved.sort_by_key(|(way, _)| (self.asked.get(way).copied(), !self.names.contains_key(way), self.seen[way]));
        for (way, steps) in moved {
            if 2 * self.in_vain >= player.frames {
                break;
            }
            let step = steps[dice.below(steps.len() as u64) as usize];
            let before = player.frames;
            *self.asked.entry(way).or_default() += 1;
            let found = player.goes_on(&Step { try_from: &watched.moments[0].state, try_length: buttons.len() as u32, before: &watched.moments[step].state, button: buttons[step] }, way, dice);
            if self.names.contains_key(&way) {
                self.again.entry(way).or_default()[usize::from(found.is_none())] += 1;
            }
            let Some((found, now)) = found else {
                self.in_vain += player.frames - before;
                continue;
            };
            let of_the_name = |mark: &&Mark| self.names.get(&way).is_none_or(|leaves| leaves.contains(mark));
            let things: Vec<Thing> = found.marks.iter().filter(of_the_name).flat_map(lend::things).collect();
            self.names.entry(way).or_insert_with(|| found.marks.clone());
            self.found.entry(way).and_modify(|before| before.marks.extend(without(&found.marks, &before.marks))).or_insert(found);
            let now = watched.moved_on(player.console, &player.rules.whereabouts, step, &now);
            if !things.is_empty() && now.here {
                return Some(Won { step, things, now: now.state, now_at: now.position });
            }
        }
        None
    }
}

/// Plays throwaway copies.
pub(crate) struct Player<'a> {
    pub console: &'a mut Console,
    pub rules: &'a Rules,
    /// The bits that never changed in the whole run
    pub still: Vec<u8>,
    pub frames: u64,
}

impl<'a> Player<'a> {
    pub fn new(console: &'a mut Console, rules: &'a Rules, still: Vec<u8>) -> Self {
        Player { console, rules, still, frames: 0 }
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

    /// Whether the game no longer answers to buttons: a game over, an ending.
    pub fn over(&mut self) -> bool {
        let patience = &self.rules.patience;
        self.frames += patience.probe_frames();
        let here = self.now();
        probe(self.console, patience, &here).expect("a copy plays").0 <= patience.frozen_diff
    }

    /// Which of these bits stay as they are after for some 10 s of any buttons; None: she doesn't outlive that.
    pub fn outlives(&mut self, mut bits: Vec<u8>, after: &[u8], dice: &mut Dice) -> Option<Vec<u8>> {
        for _ in 0..2 {
            self.press_any(LOOK, dice);
            self.memory().iter().zip(after).zip(&mut bits).for_each(|((now, then), bits)| *bits &= !(now ^ then));
        }
        (!self.over()).then_some(bits)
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
    fn goes_on(&mut self, step: &Step, way: Move, dice: &mut Dice) -> Option<(Found, Vec<u8>)> {
        let mut lost = 0;
        for (number, then) in self.turns(step, way.byte) {
            match self.surely_won(step, (way, number, then), dice) {
                Ok(found) => return Some((found, self.after(&self.poked(step.before, [(way.byte, number)]), step.button))),
                Err(losses) => lost += losses,
            }
            if surely_more(lost, 0) {
                break; // what wins now and then at each of many turns took whole dreams
            }
        }
        None
    }

    /// The numbers on the way that the step goes with this byte where, after doing what it did before, it does something new, and what it makes of them. Empty on a
    /// way that comes to more things than one comes often, as a room's number does: nothing is counted there.
    fn turns(&mut self, step: &Step, byte: usize) -> Vec<(u8, u8)> {
        let mut number = self.memory_of(step.before)[byte];
        let mut way: Vec<(u8, u8, u64)> = Vec::new();
        while way.iter().all(|&(was, ..)| was != number) {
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
            return Vec::new();
        }
        let mut told = FxHashSet::default();
        let is_new: Vec<bool> = way.iter().map(|&(.., does)| told.insert(does)).collect();
        (1..way.len()).filter(|&turn| is_new[turn] && !is_new[turn - 1]).map(|turn| (way[turn].0, way[turn].1)).collect()
    }

    /// Or how often it lost by the time it was not sure to win.
    fn surely_won(&mut self, step: &Step, (way, number, then): (Move, u8, u8), dice: &mut Dice) -> Result<Found, u32> {
        let byte = way.byte;
        let after = self.after(step.before, step.button);
        let there = self.poked(step.before, [(byte, number)]);
        let (moved_there, only_there) = (self.after(&there, step.button), self.poked(&after, [(byte, then)]));
        let (mut always, mut wins, mut losses): (Option<Vec<Mark>>, u32, u32) = (None, 0, 0);
        while !surely_more(wins, losses) {
            let seed = dice.throw() as i64;
            let mut left = self.left_by(step.before, &moved_there, seed);
            left.retain(|mark| mark.0 != byte && always.as_ref().is_none_or(|always| always.contains(mark)));
            for other in [&after, &only_there] {
                if !left.is_empty() {
                    left = without(&left, &self.left_by(step.before, other, seed));
                }
            }
            if left.is_empty() || wins == 0 && self.comes_by_itself(step, byte) {
                losses += 1;
            } else {
                (always, wins) = (Some(left), wins + 1);
            }
            if losses > wins.min(1) {
                return Err(losses);
            }
        }
        Ok(Found { number: way, marks: always.unwrap_or_default(), wins, tries: wins + losses })
    }

    /// Whether the byte goes from the same number to the same though nothing is pressed from where the try began on: then it is a clock.
    fn comes_by_itself(&mut self, step: &Step, byte: usize) -> bool {
        let its = [step.before.to_vec(), self.after(step.before, step.button)].map(|state| self.memory_of(&state)[byte]);
        self.load(step.try_from);
        let mut number = self.memory()[byte];
        (0..step.try_length).any(|_| {
            self.press(0);
            [std::mem::replace(&mut number, self.memory()[byte]), number] == its
        })
    }

    fn after(&mut self, state: &[u8], button: u16) -> Vec<u8> {
        self.load(state);
        self.press(button);
        self.now()
    }

    /// What changed for good since before, though in still it never had, in a try from state. The same seed, the same buttons.
    fn left_by(&mut self, before: &[u8], state: &[u8], seed: i64) -> Vec<Mark> {
        let dice = &mut Dice::new(&[seed]);
        self.load(state);
        self.press_any(STEPS, dice);
        let memory = self.memory();
        let new: Vec<u8> = self.memory_of(before).iter().zip(&memory).zip(&self.still).map(|((was, is), still)| (was ^ is) & still).collect();
        if new.iter().all(|&bits| bits == 0) {
            return Vec::new();
        }
        let new = self.outlives(new, &memory, dice).unwrap_or_default();
        new.iter().enumerate().filter(|(_, &bits)| bits != 0).map(|(byte, &bits)| (byte, bits, memory[byte] & bits)).collect()
    }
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

/// Whether she who holds this memory could still win something: she lacks some of what the wins of a number leave, or nobody knows what that is.
fn can_win(leaves: &[Mark], memory: &[u8]) -> bool {
    leaves.is_empty() || leaves.iter().any(|&(byte, bits, now)| memory[byte] & bits != now)
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Boss {
    pub room: Point,
    pub health: Move,
    /// All that his wins leave: worth holding
    pub death: Vec<Mark>,
    /// What of it tells who killed him; not in the file: it follows from the dreams and the tally
    #[serde(skip)]
    pub signs: Vec<Mark>,
}

/// What came of asking a name again.
#[derive(Clone, Copy, Default)]
struct Answers {
    dreams: u32,
    held: u32,
    failed: u32,
}

impl Answers {
    fn is_surely_seldom(self) -> bool {
        surely_more(self.failed / SELDOM, self.held)
    }

    fn holds(self) -> bool {
        self.held > 0 && !self.is_surely_seldom()
    }

    fn is_open(self) -> bool {
        !self.is_surely_seldom() && !surely_more(self.held, self.failed / SELDOM)
    }
}

fn answers(dreams: &[Dream]) -> FxHashMap<(Point, Move), Answers> {
    let mut all: FxHashMap<(Point, Move), Answers> = FxHashMap::default();
    for dream in dreams {
        dream.found.iter().for_each(|found| { all.entry((dream.room, found.number)).or_default(); });
        for again in &dream.again {
            let Answers { dreams, held, failed } = all.entry((dream.room, again.number)).or_default();
            (*dreams, *held, *failed) = (*dreams + 1, *held + again.held, *failed + again.failed);
        }
    }
    all
}

/// The rooms of the names that don't surely hold nor surely fail, what the fewest dreams asked again first.
pub fn in_doubt(dreams: &[Dream]) -> Vec<Point> {
    let mut open: Vec<(u32, Point, Move)> = answers(dreams).into_iter().filter(|(_, answers)| answers.is_open()).map(|((room, name), answers)| (answers.dreams, room, name)).collect();
    open.sort_unstable();
    let mut rooms = FxHashSet::default();
    open.into_iter().map(|(_, room, _)| room).filter(|&room| rooms.insert(room)).collect()
}

/// The names that dreams ever gave in each room, and what their wins leave: all that any of them left, for one that held some of it already leaves only the rest.
fn leaves(dreams: &[Dream]) -> FxHashMap<Point, Leaves> {
    let rooms = rooms_by_mark(dreams);
    let mut names: FxHashMap<Point, Leaves> = FxHashMap::default();
    for (room, found) in dreams.iter().flat_map(|dream| dream.found.iter().map(|found| (dream.room, found))) {
        let marks: Vec<Mark> = found.marks.iter().copied().filter(|mark| rooms[mark].contains(&room)).collect();
        let leaves = names.entry(room).or_default().entry(found.number).or_default();
        leaves.extend(without(&marks, leaves));
    }
    names
}

/// What tells who won, of all that the wins leave: no byte that counts something, unless there is no other, for each win leaves another number, and nobody can hold two.
fn signs(left: &[Mark], counts: impl Fn(usize) -> bool) -> Vec<Mark> {
    let flags: Vec<Mark> = left.iter().copied().filter(|mark| !counts(mark.0)).collect();
    if flags.is_empty() { left.to_vec() } else { flags }
}

/// The names that dreams ever gave in each room, and what tells who won there.
pub fn names(dreams: &[Dream], counts: impl Fn(usize) -> bool) -> FxHashMap<Point, Leaves> {
    let mut names = leaves(dreams);
    names.values_mut().flat_map(BTreeMap::values_mut).for_each(|left| *left = signs(left, &counts));
    names
}

/// The bosses that a run's dreams name, as they were first named, the likelier to win first among those of one asking. Among thousands of numbers some win by
/// luck: a name counts once it held when asked again, until that is surely SELDOM. Others hold in every room alike, as a clock's does.
pub fn bosses(dreams: &[Dream], counts: impl Fn(usize) -> bool) -> Vec<Boss> {
    let (answers, leaves) = (answers(dreams), leaves(dreams));
    let mut bosses: Vec<Boss> = Vec::new();
    for dream in dreams {
        let mut found: Vec<&Found> = dream.found.iter().filter(|found| answers[&(dream.room, found.number)].holds()).collect();
        found.sort_by_key(|found| (found.tries, found.number));
        for number in found.into_iter().map(|found| found.number) {
            let death = &leaves[&dream.room][&number];
            if !death.is_empty() && !bosses.iter().any(|boss| (boss.room, boss.health) == (dream.room, number)) {
                bosses.push(Boss { room: dream.room, health: number, death: death.clone(), signs: signs(death, &counts) });
            }
        }
    }
    bosses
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
    let boss = bosses.iter().find(|boss| boss.room == room && can_win(&boss.signs, memory))?;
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
    use crate::console::{START, UP};

    fn bosses(dreams: &[Dream]) -> Vec<Boss> {
        super::bosses(dreams, |_| false)
    }

    const HERE: Point = [1, 0];
    const BESIDE: Point = [1, 1];
    const FAR: Point = [5, 5];
    const HEALTH: Move = Move::down(7);
    const OTHER: Move = Move::down(8);
    const FLAGS: usize = 9;
    const KRAID: Mark = (FLAGS, 1, 1);
    const RIDLEY: Mark = (FLAGS, 2, 2);

    fn dream(room: Point, number: Move, mark: Mark) -> Dream {
        Dream { room, found: vec![Found { number, marks: vec![mark], wins: 7, tries: 40 }], again: vec![Again { number, held: 1, failed: 0 }], ..Dream::default() }
    }

    fn rooms(bosses: &[Boss]) -> Vec<Point> {
        bosses.iter().map(|boss| boss.room).collect()
    }

    /// The level in HERE of a save with the health at 3 and OTHER at 4 whose FLAGS byte holds each of these.
    fn levels(dreams: &[Dream], flags: &[u8]) -> Vec<Option<Level>> {
        let bosses = bosses(dreams);
        flags.iter().map(|&flag| level(&bosses, HERE, &[0, 0, 0, 0, 0, 0, 0, 3, 4, flag])).collect()
    }

    /// Up from tiny/'s first room, whose picture scrolls 16 px in each of these steps.
    #[test]
    fn who_goes_on_from_a_number_stands_where_its_picture_is_and_not_in_another_room_or_where_it_jumped() {
        let [core, rom] = ["QUICKNES_CORE", "TINY_ROM"].map(|name| std::env::var_os(name).expect("run in the flake's shell"));
        let mut console = Console::open(core.as_ref(), rom.as_ref(), None).unwrap();
        let whereabouts = serde_json::from_str(r#"{"cut": 64, "settle_steps": 4, "player": {"bytes": [771, 772], "scrolled": [true, false]}, "cell": 16}"#).unwrap();
        for (buttons, frames) in [(0, 90), (START, 5), (0, 20), (UP, 70)] {
            console.hold(buttons, frames);
        }
        let states: Vec<Vec<u8>> = (0..12).map(|_| { console.hold(0, 4); console.now().unwrap() }).collect();
        let moment = |state: &Vec<u8>, position| Moment { state: state.clone(), position, here: true };
        let from = |room| Watched { room, moments: vec![moment(&states[0], [0, 100]), moment(&states[2], [0, 68])] };
        let held_up = |room| from(room).moved_on(&console, &whereabouts, 0, &states[1]);
        assert_eq!((held_up([0, 0]).position, held_up([0, 0]).here, held_up([0, -1]).here), ([0, 84], true, false));
        assert!(held_up([0, 0]).state == states[1]);
        assert!([[0, 0], [0, -1]].iter().all(|&room| !from(room).moved_on(&console, &whereabouts, 0, &states[9]).here));
    }

    /// Kraid dead in one line and Ridley in another switched both off for everybody.
    #[test]
    fn a_boss_counts_for_each_save_he_still_lives_for() {
        let asked = [dream(HERE, HEALTH, KRAID), dream(BESIDE, OTHER, RIDLEY)];
        assert_eq!(levels(&asked, &[0, 1, 2, 3]), [Some((HEALTH, 3)), None, Some((HEALTH, 3)), None]);
        assert_eq!(rooms(&bosses(&asked)), [HERE, BESIDE]);
        assert!(can_win(&[], &[]), "nobody knows what that leaves");
    }

    #[test]
    fn two_bosses_of_a_room_count_one_after_the_other_as_first_named() {
        let asked = [dream(HERE, HEALTH, KRAID), dream(HERE, OTHER, RIDLEY), dream(HERE, OTHER, RIDLEY)];
        assert_eq!(levels(&asked, &[0, 1, 3]), [Some((HEALTH, 3)), Some((OTHER, 4)), None]);
    }

    #[test]
    fn a_name_counts_once_it_held_when_asked_again_until_it_surely_holds_seldom() {
        let asked = |held, failed| Dream { again: vec![Again { number: HEALTH, held, failed }], ..Dream::default() };
        let named = Dream { again: Vec::new(), ..dream([0, 0], HEALTH, KRAID) };
        let are = |again: &[Dream]| bosses(&[&[named.clone(), named.clone()], again].concat()).len();
        assert_eq!([are(&[]), are(&[asked(0, 9)]), are(&[asked(0, 9), asked(1, 0)])], [0, 0, 1], "named by luck twice is still unasked");
        assert_eq!([9, 10].map(|times| are(&[asked(1, SELDOM * times)])), [1, 0]);
        assert_eq!(rooms(&bosses(&[dream(HERE, HEALTH, KRAID), Dream { room: FAR, ..named.clone() }])), [HERE], "what it does in one room says nothing of another");
    }

    #[test]
    fn a_name_is_in_doubt_until_it_surely_holds_or_surely_doesnt_and_what_was_asked_again_least_goes_first() {
        let named = |room, held, failed| Dream { again: vec![Again { number: HEALTH, held, failed }], ..dream(room, HEALTH, KRAID) };
        let unasked = |room| Dream { again: Vec::new(), ..dream(room, HEALTH, KRAID) };
        assert_eq!(in_doubt(&[named(HERE, 0, 0), named(HERE, 1, 9), named(FAR, 0, 9), unasked(BESIDE)]), [BESIDE, FAR, HERE]);
        assert!(in_doubt(&[named(HERE, 7, 19), named(FAR, 0, 7 * SELDOM)]).is_empty());
    }

    #[test]
    fn a_boss_leaves_whatever_his_number_left_at_any_time() {
        assert_eq!(bosses(&[dream(HERE, HEALTH, KRAID), dream(HERE, HEALTH, RIDLEY)]), [Boss { room: HERE, health: HEALTH, death: vec![KRAID, RIDLEY], signs: vec![KRAID, RIDLEY] }]);
    }

    #[test]
    fn a_count_that_each_win_raises_is_no_sign_of_his_death_unless_there_is_nothing_else() {
        const ROOM_FOR_MISSILES: usize = 8;
        let won = |marks: &[Mark]| Dream { found: vec![Found { number: HEALTH, marks: marks.to_vec(), wins: 7, tries: 40 }], ..dream(HERE, HEALTH, KRAID) };
        let killed = [won(&[(ROOM_FOR_MISSILES, 85, 80), KRAID]), won(&[(ROOM_FOR_MISSILES, 127, 101), KRAID])];
        let copies_held_his_kill = won(&[(ROOM_FOR_MISSILES, 203, 139)]);
        let signs = |dreams: &[Dream]| super::bosses(dreams, |byte| byte == ROOM_FOR_MISSILES).remove(0).signs;
        assert_eq!([signs(&killed[..1]), signs(&killed), signs(&[killed[0].clone(), copies_held_his_kill.clone()])], [[KRAID], [KRAID], [KRAID]]);
        assert_eq!(names(&killed, |byte| byte == ROOM_FOR_MISSILES)[&HERE], Leaves::from([(HEALTH, vec![KRAID])]), "what he is asked again with");
        assert_eq!(signs(&[copies_held_his_kill]), [(ROOM_FOR_MISSILES, 203, 139)]);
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
