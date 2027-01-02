//! Dreams: play in a world of its own (lend.rs), where copies of a room's saves hold what any save holds, or once she got on from there through a room nobody stood in, part of it by
//! dice: many dreams together tell what that takes (loans.rs). A number that moved: what if that went on happening? The step that moved it is played again on what it made of it, and so on, whichever way it goes. Where
//! that step does something new after what it had done before, she plays on from there, and we see whether something that never once changed in the whole run changes and stays: a
//! barrier hit often enough is gone. The number becomes a level of the place (still_to_go), so that the crowd takes it further for real, and dreams too; that it is worth it is only a
//! guess. Only what was found leaves this module, never a state.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet};
use std::fmt;
use std::hash::BuildHasher;
use std::iter::repeat_n;
use std::rc::Rc;

use anyhow::Result;
use rustc_hash::{FxBuildHasher, FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::dice::Dice;
use crate::game::{buttons, PRESSES};
use crate::lend::{self, End, OwnWorld, Thing};
use crate::listening::{listens, WaitsEnd, PROBE_FRAMES};
use crate::loans::{Loan, ENOUGH};
use crate::packed::Packer;
use crate::place::{Camera, Point};
use crate::play::{self, briefly_held, FRAMES_PER_STEP};
use crate::player::Whereabouts;

pub const ORIGINS: usize = 16;
const STEPS: u32 = 200; // that a number moved on has to do something
pub(crate) const LOOK: u32 = 75; // steps between looks at whether a change stays, some 5 s
pub(crate) const WRONG: f64 = 0.01; // how often luck alone may name a byte that does nothing: when it is found, and at each number of its way that it is asked again at
pub const COIN: f64 = 0.5; // luck wins as often as it loses
pub const NO_LUCK: usize = 3; // dreams: what fewer have in common, or told, may be luck
pub(crate) const A_TRY: u64 = 350 * FRAMES_PER_STEP as u64; // frames. Of 24 ways behind Metroid's statues once they were lent, 21 took more than 200 steps
pub const SHORTEST: u64 = ORIGINS as u64 * A_TRY; // few, so that each room soon has its first
const PATIENCE: u64 = 3; // times as long as half of those took that got on: at a hard wall 12 of 14 did within that
const AT_ONCE: u64 = 3; // dreams of a front that are lent all there is: once one got on, those after it go by dice
const LATELY: u64 = 80_000_000; // frames: longer than a round of play, which at 200,000 places takes 50M
// By feel; at Kraid's and Ridley's rooms 124 of 125 false names went by both:
const NEAR: i64 = 2; // rooms
const OF_THE_PLACE: f64 = 0.5;

/// A byte, bits of it that nobody ever changed in play, and what they became.
pub type Mark = (usize, u8, u8);
/// Numbers that win something, and what their wins leave.
pub type Leaves = BTreeMap<Move, Vec<Mark>>;
/// What can be won and kept: a bit of a byte, or more of a whole one (255).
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

    /// How far on a step brought it. The one that wins may set it anew, for the time a door stands open: then it came one further than it was.
    fn came_to(self, was: u8, now: u8) -> u8 {
        if self.left(now) > self.left(was) { self.left(self.left(was).saturating_sub(1)) } else { now }
    }
}

impl fmt::Display for Move {
    fn fmt(&self, f: &mut fmt::Formatter) -> fmt::Result {
        write!(f, "{} {}", self.byte, if self.rises { "up" } else { "down" })
    }
}

/// One that falls is its byte alone; one that rises is what no byte is: less than 0.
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

/// What the run has learned when it dreams.
#[derive(Clone, Copy)]
pub struct Learned<'a> {
    /// Tally::never_changed
    pub never_changed: &'a [u8],
    /// Bytes that rise and never fall. All their bits count as unchanged, or one save that won hides from all others that something can be won
    pub lasting: &'a [usize],
    /// All there is to lend (goals::to_lend)
    pub things: &'a [Thing],
    /// Where somebody stood
    pub rooms: &'a FxHashSet<Point>,
    pub play: &'a play::Learned,
}

impl Learned<'_> {
    /// Bits whose change is a win
    pub(crate) fn still(&self) -> Vec<u8> {
        let mut still = self.never_changed.to_vec();
        self.lasting.iter().for_each(|&byte| still[byte] = 255);
        still
    }
}

/// Where a try in a room begins. S: its state, packed or not
#[derive(Clone)]
pub struct Origin<S = Vec<u8>> {
    pub state: S,
    pub position: Point,
    /// The presses that lead from there into the room; none: it is in the room
    pub way_in: Vec<u8>,
}

/// What to ask a room.
#[derive(Clone)]
pub struct Asked<S = Vec<u8>> {
    pub room: Point,
    /// Of as many saves as may be, for each begins as many tries as any other
    pub origins: Vec<Origin<S>>,
    /// That earlier askings of the room gave
    pub names: Leaves,
    /// What she is lent, drawn by dice (loans::draw). None: all there is
    pub drawn: Option<Vec<Loan>>,
    /// Dream::is_of_front
    pub is_of_front: bool,
    /// The frames played by now
    pub at: u64,
    /// At most; past SHORTEST it ends as soon as she came somewhere
    pub frames: u64,
    pub seed: i64,
}

impl<S> Asked<S> {
    pub fn with_states<T>(&self, mut change: impl FnMut(&S) -> Result<T>) -> Result<Asked<T>> {
        let origins = self.origins.iter().map(|Origin { state, position, way_in }| Ok(Origin { state: change(state)?, position: *position, way_in: way_in.clone() })).collect::<Result<_>>()?;
        Ok(Asked { room: self.room, origins, names: self.names.clone(), drawn: self.drawn.clone(), is_of_front: self.is_of_front, at: self.at, frames: self.frames, seed: self.seed })
    }
}

/// One room asked once.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Dream {
    pub room: Point,
    /// The frames played by then; 0: dreams of before Dec 31, 2026, don't say
    #[serde(default)]
    pub asked_at: u64,
    /// Each room once
    #[serde(default, rename = "got_on")]
    pub ends: Vec<End>,
    /// What dreams of before Jan 2, 2027, tell instead: new rooms she came into, whether she got on from there or not
    /// TODO by Jan 16, 2027: runs that hold such dreams are still played on. Goes, with Entered and World::ways_of_old, once none is.
    #[serde(default, rename = "ends")]
    pub came_into: Vec<Entered>,
    pub found: Vec<Found>,
    /// Of what an earlier asking or try had named
    pub again: Vec<Again>,
    /// Whether what she was lent was drawn by dice; otherwise it was all there was. What it was, only the counts of all tell (loans.rs)
    #[serde(default)]
    pub drawn: bool,
    /// Whether it was one of those that the fronts share (more_of)
    #[serde(default)]
    pub is_of_front: bool,
    /// How much she played on, in steps of A_TRY; None: it lent nothing, as runs begun before Dec 27, 2026, tell of some
    pub tries: Option<u64>,
    /// With all that was asked of what happened in them
    pub frames: u64,
    pub seed: i64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Entered {
    pub room: Point,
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
    pub number: Move,
    /// What every win left
    pub marks: Vec<Mark>,
    pub wins: u32,
    pub tries: u32,
    /// The value it had come to when it won; None: dreams of before Dec 29, 2026, don't say
    #[serde(default)]
    pub at: Option<u8>,
    /// And before the step that won; None: dreams of before Dec 31, 2026, don't say
    #[serde(default)]
    pub before: Option<u8>,
    /// And as that try of the dream began; None: as above
    #[serde(default)]
    pub began: Option<u8>,
}

/// What an asking tells of a room.
#[derive(PartialEq, Eq, Hash)]
enum Told {
    LeadsTo(Point),
    Wins(Move),
}

/// The rooms whose answer could be another by now: nobody asked yet, or there is more to lend since then, where that counts; or what the last asking told may be luck, so that comes again
/// at once, in the same round; or more than twice as much was played as by the last asking, counted from when the room last told something that wasn't sure before, or was first asked.
/// So a no is asked ever more seldom, but always once more. is_sure: whether it is known what a way takes; None: it is none.
/// may_count: World's
pub fn to_ask(rooms: &[Point], before: &[Dream], is_sure: impl Fn(Point, Point) -> Option<bool>, may_count: impl Fn(Move) -> bool, more_to_lend_since: impl Fn(Point) -> u64, played: u64) -> Vec<Point> {
    let mut told: FxHashMap<(Point, Told), usize> = FxHashMap::default();
    let mut askings: FxHashMap<Point, (u64, bool, &Dream)> = FxHashMap::default(); // since when its answer is waited for, whether the last left something unsure, and the last
    for dream in before {
        let leads = dream.ends.iter().filter_map(|end| Some(((dream.room, Told::LeadsTo(end.room)), is_sure(dream.room, end.room)?)));
        let tells = leads.chain(dream.found.iter().filter(|found| may_count(found.number)).map(|found| ((dream.room, Told::Wins(found.number)), false)));
        let (mut is_news, mut is_unsure) = (false, false);
        for (what, is_sure) in tells {
            let is_way = matches!(what.1, Told::LeadsTo(_));
            let times = told.entry(what).or_default();
            *times += 1;
            (is_news, is_unsure) = (is_news || *times <= NO_LUCK, is_unsure || !is_sure && (is_way || *times < NO_LUCK));
        }
        let since = askings.get(&dream.room).filter(|(.., last)| !is_news && last.asked_at > 0 && dream.asked_at > 0).map_or(dream.asked_at, |(since, ..)| *since);
        askings.insert(dream.room, (since, is_unsure, dream));
    }
    let is_due = |(since, is_unsure, last): &(u64, bool, &Dream)| *is_unsure || last.asked_at < more_to_lend_since(last.room) || played - since > 2 * (last.asked_at - since);
    let mut due: Vec<Point> = rooms.iter().copied().filter(|room| askings.get(room).is_none_or(is_due)).collect();
    due.sort_by_key(|room| Reverse(askings.get(room).map_or(u64::MAX, |(.., last)| last.frames))); // or all threads would wait for a long one that came last
    due
}

/// The next few dreams of the fronts, and of how many frames each, until they took as many as the tries begun there did. Nobody knows whether more dreams help or longer ones, so both grow
/// alike. Once some got on, those tell how long it takes, and no dream goes on for much longer. is_by_dice: whether what dreams of that room are lent is drawn.
/// Of the frames played lately all fronts together may take a quarter, or she would hardly play: whoever took some of it, also if it is no front any more. First come those that go by dice,
/// for only many such dreams together tell what a way takes; the others share what these leave. Among either the second may take half as much as the first, the third a third, and so on: with
/// half as much for each next one, the sixth got no dream. Who has had all of hers has no turn, or those behind her would wait for nobody.
/// These frames are played; what is asked about them comes on top, and counts the next time.
pub fn more_of(fronts: &[Point], before: &[Dream], is_by_dice: impl Fn(Point) -> bool, played_in: impl Fn(Point) -> u64, played: u64) -> Vec<(Point, u64)> {
    let lacks = |&room: &Point| {
        let its = || before.iter().filter(move |dream| dream.room == room);
        let dreamt: u64 = its().map(|dream| dream.frames).sum();
        let mut took: Vec<u64> = its().filter_map(|dream| dream.ends.first()).map(|end| end.at * A_TRY).collect();
        took.sort_unstable();
        let longest = took.get(took.len() / 2).map_or(u64::MAX, |median| PATIENCE * median);
        let each = (dreamt * SHORTEST).isqrt().min(longest).max(SHORTEST);
        let in_all = played_in(room).saturating_sub(dreamt);
        (in_all >= each).then_some((room, each, in_all))
    };
    let (by_dice, others): (Vec<_>, Vec<_>) = fronts.iter().filter_map(lacks).partition(|&(room, ..)| is_by_dice(room));
    let lately: Vec<&Dream> = before.iter().filter(|dream| dream.is_of_front && dream.asked_at + LATELY > played).collect();
    let took = |is_its: &dyn Fn(Point) -> bool| lately.iter().filter(|dream| is_its(dream.room)).map(|dream| dream.frames).sum::<u64>();
    let shared = |in_turn: Vec<(Point, u64, u64)>, all: u64, left: u64, at_once: u64| -> Vec<(Point, u64)> {
        let part = |turn: usize| 1.0 / (turn + 1) as f64;
        let parts: f64 = (0..in_turn.len()).map(part).sum();
        in_turn.into_iter().enumerate().scan(left, |left, (turn, (room, each, in_all))| {
            let its = ((all as f64 * part(turn) / parts) as u64).saturating_sub(took(&|one| one == room));
            let times = (in_all.min(its).min(*left) / each).min(at_once);
            *left -= times * each;
            Some(repeat_n((room, each), times as usize))
        }).flatten().collect()
    };
    let all = played.min(LATELY) / 4;
    let left = all.saturating_sub(took(&|_| true));
    let first = shared(by_dice, all, left, u64::from(ENOUGH));
    let of_first: u64 = first.iter().map(|(_, frames)| frames).sum();
    let rest = all.saturating_sub(took(&is_by_dice) + of_first);
    first.into_iter().chain(shared(others, rest, left - of_first, AT_ONCE)).collect()
}

/// One room asked once, on one console.
pub fn ask(console: &mut Console, packer: &mut Packer, whereabouts: &Whereabouts, learned: Learned, asked: &Asked) -> Result<Dream> {
    let (mut player, mut dice) = (Dreamer::new(console, packer, whereabouts, learned.still()), Dice::new(&[asked.seed, asked.room[0], asked.room[1]]));
    let mut moves = Moves { names: asked.names.clone(), again: asked.names.keys().map(|&name| (name, [0, 0])).collect(), ..Moves::default() };
    let drawn: Option<Vec<Thing>> = asked.drawn.as_ref().map(|loans| loans.iter().filter_map(Loan::lent).collect());
    let mut its = OwnWorld::new(&mut player, &learned, asked.room, &asked.origins, drawn.as_deref().unwrap_or(learned.things))?;
    let (mut ends, mut played): (Vec<End>, u64) = (Vec::new(), 0);
    while !its.is_empty() && (played < SHORTEST || played < asked.frames && ends.is_empty()) {
        let mut watched = Watched::new(asked.room);
        let whereabouts = player.whereabouts;
        let (segment, way) = its.goes_on(&mut player, &learned, &mut dice, |console, camera, now| watched.see(console, whereabouts, camera, now))?;
        played += segment.tried.frames;
        if let Some((&room, through)) = way.as_ref().and_then(|way| way.split_last()).filter(|(room, _)| ends.iter().all(|end| end.room != **room)) {
            ends.push(End { room, at: played.div_ceil(A_TRY), through: through.to_vec() });
        }
        moves.see(&player, watched, &segment.presses, learned.things, &mut dice);
    }
    moves.ask(&mut player, &mut dice);
    let again = moves.again.into_iter().map(|(number, [held, failed])| Again { number, held, failed }).collect();
    Ok(Dream { room: asked.room, asked_at: asked.at, ends, came_into: Vec::new(), found: moves.found.into_values().collect(), again, drawn: asked.drawn.is_some(), is_of_front: asked.is_of_front, tries: Some(played.div_ceil(A_TRY)), frames: player.frames, seed: asked.seed })
}

/// A try, step by step.
pub(crate) struct Watched {
    room: Point,
    /// After each step: the first shows where she begins
    moments: Vec<Rc<Moment>>,
}

struct Moment {
    state: Vec<u8>,
    /// Whether she was in the room for sure
    here: bool,
}

impl Watched {
    pub fn new(room: Point) -> Self {
        Watched { room, moments: Vec::new() }
    }

    pub fn see(&mut self, console: &Console, whereabouts: &Whereabouts, camera: &Camera, now: &[u8]) {
        let place = whereabouts.place(camera.position, camera.scroll, &console.whole_memory(now), &[]);
        self.moments.push(Rc::new(Moment { state: now.to_vec(), here: camera.sure() && place.room() == Some(self.room) }));
    }

    /// Of each byte the steps that moved it up, and those that moved it down. Not while another room comes in: that moves everything.
    // TODO by Jan 15, 2027: it does while the view still slides out of this one (play.rs, Landed), so what the next room holds can pass for a number of this
    fn moved(&self, console: &Console) -> BTreeMap<Move, Vec<usize>> {
        let mut moved: BTreeMap<Move, Vec<usize>> = BTreeMap::new();
        for (step, pair) in self.moments.windows(2).enumerate().filter(|(_, pair)| pair.iter().all(|moment| moment.here)) {
            let [before, after] = [0, 1].map(|k| console.whole_memory(&pair[k].state));
            (0..before.len()).filter(|&byte| before[byte] != after[byte]).for_each(|byte| moved.entry(Move { byte, rises: after[byte] > before[byte] }).or_default().push(step));
        }
        moved
    }
}

/// A step that moved a number: what if that went on?
struct Question {
    /// Where its try began, and what was pressed from there
    of: Rc<(Rc<Moment>, Vec<u16>)>,
    step: usize,
    before: Rc<Moment>,
    /// The number as the try began
    began: u8,
}

impl Question {
    fn button(&self) -> u16 {
        self.of.1[self.step]
    }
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
    /// Not asked yet: one of each try in which it moved, of a number with a name the last ORIGINS, of others the last
    questions: BTreeMap<Move, Vec<Question>>,
    /// Frames that asking cost where nothing came of it
    in_vain: u64,
}

impl Moves {
    /// What moved in a try, but no supply: she has the most of it; nor a name whose wins leave what she holds: she can win nothing there, which says nothing against the name.
    /// presses: the one before each moment.
    pub fn see(&mut self, player: &Dreamer, watched: Watched, presses: &[u8], things: &[Thing], dice: &mut Dice) {
        let Some(start) = watched.moments.first().cloned() else { return };
        let (stack, memory) = (player.console.stack(&start.state), player.memory_of(&start.state));
        let is_supply = |byte: usize| things.iter().any(|thing| thing.is_amount() && thing.byte == byte);
        let of = Rc::new((start, presses[1..].iter().map(|&press| buttons(press)).collect()));
        for (way, steps) in watched.moved(player.console) {
            if !stack.contains(&way.byte) && !is_supply(way.byte) && self.names.get(&way).is_none_or(|leaves| can_win(leaves, &memory)) {
                let step = steps[dice.below(steps.len() as u64) as usize];
                *self.seen.entry(way).or_default() += 1;
                let its = self.questions.entry(way).or_default();
                if its.len() == if self.names.contains_key(&way) { ORIGINS } else { 1 } {
                    its.remove(0); // or each thread holds the states of all steps, some 50 MB
                }
                its.push(Question { of: of.clone(), step, before: watched.moments[step].clone(), began: memory[way.byte] });
            }
        }
    }

    /// Asks about numbers that moved, up and down apart: whoever was asked least first, of those what has a name, then the ones that seldom move; until asking in vain has cost as
    /// much as all else.
    fn ask(&mut self, player: &mut Dreamer, dice: &mut Dice) {
        while 2 * self.in_vain < player.frames {
            let mut waiting: Vec<Move> = self.questions.iter().filter(|(way, its)| !its.is_empty() && self.again.get(way).is_none_or(|[held, _]| *held == 0)).map(|(&way, _)| way).collect();
            dice.shuffle(&mut waiting);
            let Some(way) = waiting.into_iter().min_by_key(|way| (self.asked.get(way).copied(), !self.names.contains_key(way), self.seen[way])) else { return };
            let question = self.questions.get_mut(&way).and_then(Vec::pop).expect("it waits");
            let before = player.frames;
            *self.asked.entry(way).or_default() += 1;
            let found = player.goes_on(&question, way, dice);
            if self.names.contains_key(&way) {
                self.again.entry(way).or_default()[usize::from(found.is_none())] += 1;
            }
            match found {
                Some(found) => { self.found.insert(way, found); }
                None => self.in_vain += player.frames - before,
            }
        }
    }
}

/// Plays throwaway copies.
pub(crate) struct Dreamer<'a> {
    pub console: &'a mut Console,
    pub packer: &'a mut Packer,
    pub whereabouts: &'a Whereabouts,
    pub waits_end: WaitsEnd,
    /// The bits that never changed in the whole run
    pub still: Vec<u8>,
    pub frames: u64,
}

impl<'a> Dreamer<'a> {
    pub fn new(console: &'a mut Console, packer: &'a mut Packer, whereabouts: &'a Whereabouts, still: Vec<u8>) -> Self {
        Dreamer { console, packer, whereabouts, waits_end: WaitsEnd::default(), still, frames: 0 }
    }

    /// Where these presses end.
    pub fn play(&mut self, state: &[u8], position: Point, presses: &[u8]) -> (Vec<u8>, Camera) {
        let (mut now, mut camera) = (state.to_vec(), Camera::new(self.console, state, position));
        self.load(state);
        for &press in presses {
            self.press(buttons(press));
            now = self.now();
            camera.step(self.console, &now);
        }
        (now, camera)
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
        briefly_held(dice, steps as usize, PRESSES.len() - 1).into_iter().map(buttons).collect()
    }

    /// Whether the game no longer answers to buttons: a game over, an ending.
    pub fn over(&mut self) -> bool {
        self.frames += PROBE_FRAMES;
        let here = self.now();
        !listens(self.console, &here).expect("a copy plays")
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
        let mut copy = state.to_vec();
        values.into_iter().for_each(|(byte, value)| copy[self.console.offset(byte)] = value);
        copy
    }

    /// What comes of it if the step's move of this byte goes on and on: found if it surely leaves something for good that neither the step as it was nor the number by itself does.
    fn goes_on(&mut self, step: &Question, way: Move, dice: &mut Dice) -> Option<Found> {
        let mut lost = 0;
        for (number, then) in self.turns(step, way.byte) {
            match self.surely_won(step, (way, number, then), dice) {
                Ok(found) => return Some(found),
                Err(losses) => lost += losses,
            }
            if !is_luck(lost, 0, COIN) {
                break; // what wins now and then at each of many turns took whole dreams
            }
        }
        None
    }

    /// The numbers on the way that the step goes with this byte where, after doing what it did before, it does something new, and what it makes of them. Empty on a
    /// way that comes to more things than one comes often, as a room's number does: nothing is counted there.
    fn turns(&mut self, step: &Question, byte: usize) -> Vec<(u8, u8)> {
        let mut number = self.memory_of(&step.before.state)[byte];
        let mut way: Vec<(u8, u8, u64)> = Vec::new();
        while way.iter().all(|&(was, ..)| was != number) {
            self.load(&self.poked(&step.before.state, [(byte, number)]));
            self.press(step.button());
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
    fn surely_won(&mut self, step: &Question, (way, number, then): (Move, u8, u8), dice: &mut Dice) -> Result<Found, u32> {
        let byte = way.byte;
        let after = self.after(&step.before.state, step.button());
        let there = self.poked(&step.before.state, [(byte, number)]);
        let (moved_there, only_there) = (self.after(&there, step.button()), self.poked(&after, [(byte, then)]));
        let (mut always, mut wins, mut losses): (Option<Vec<Mark>>, u32, u32) = (None, 0, 0);
        while is_luck(wins, losses, COIN) {
            let seed = dice.throw() as i64;
            let mut left = self.left_by(&step.before.state, &moved_there, seed);
            left.retain(|mark| mark.0 != byte && always.as_ref().is_none_or(|always| always.contains(mark)));
            for other in [&after, &only_there] {
                if !left.is_empty() {
                    left = without(&left, &self.left_by(&step.before.state, other, seed));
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
        Ok(Found { number: way, marks: always.unwrap_or_default(), wins, tries: wins + losses, at: Some(then), before: Some(number), began: Some(step.began) })
    }

    /// Whether the byte goes from the same number to the same though nothing is pressed from where the try began on: then it is a clock.
    fn comes_by_itself(&mut self, step: &Question, byte: usize) -> bool {
        let its = [step.before.state.clone(), self.after(&step.before.state, step.button())].map(|state| self.memory_of(&state)[byte]);
        self.load(&step.of.0.state);
        let mut number = self.memory()[byte];
        (0..step.of.1.len()).any(|_| {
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

/// A one-sided binomial test: how often luck brings something so often or oftener and not the other times, if it brings it with this chance each time
pub(crate) fn luck(came: u32, not: u32, chance: f64) -> f64 {
    let all = came + not;
    // In logarithms: of a hundred thousand none has a chance that a number can hold.
    let one_more = |cases: f64, k: u32| cases + (chance / (1.0 - chance) * f64::from(all - k) / f64::from(k + 1)).ln();
    let just_so_often = (0..came).fold(f64::from(all) * (1.0 - chance).ln(), one_more);
    (came..=all).scan(just_so_often, |cases, k| Some(std::mem::replace(cases, one_more(*cases, k)).exp())).sum()
}

/// Whether luck explains that something came so often and so often not: would it bring as much in WRONG of all cases?
pub(crate) fn is_luck(came: u32, not: u32, chance: f64) -> bool {
    luck(came, not, chance) >= WRONG
}

/// Whether she who holds this memory could still win something: she lacks some of what the wins of a number leave, or nobody knows what that is.
fn can_win(leaves: &[Mark], memory: &[u8]) -> bool {
    leaves.is_empty() || leaves.iter().any(|&(byte, bits, now)| memory[byte] & bits != now)
}

/// A number that wins something in its room if what moves it goes on.
#[derive(Clone, Debug, PartialEq)]
pub struct Pushed {
    pub room: Point,
    pub number: Move,
    /// All that its wins leave: worth holding
    pub leaves: Vec<Mark>,
    /// What of it tells who won
    pub signs: Vec<Mark>,
    /// The value at which it wins, if a dream told
    pub at: Option<u8>,
    /// Who holds less of it than this, as its line in the hoard reads it, isn't at it: wins set it further off than where any dream began
    pub from: Option<u8>,
}

impl Pushed {
    pub fn wins(&self) -> impl Iterator<Item = Thing> + '_ {
        self.leaves.iter().flat_map(lend::things)
    }
}

/// What came of asking a name again.
#[derive(Clone, Copy, Default)]
struct Answers {
    held: u32,
    failed: u32,
}

fn answers(dreams: &[Dream]) -> FxHashMap<(Point, Move), Answers> {
    let mut all: FxHashMap<(Point, Move), Answers> = FxHashMap::default();
    for dream in dreams {
        dream.found.iter().for_each(|found| { all.entry((dream.room, found.number)).or_default(); });
        for again in &dream.again {
            let Answers { held, failed } = all.entry((dream.room, again.number)).or_default();
            (*held, *failed) = (*held + again.held, *failed + again.failed);
        }
    }
    all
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

/// The names that dreams ever gave in each room, of numbers that may count (World's), and what tells who won there.
pub fn names(dreams: &[Dream], may_count: impl Fn(Move) -> bool, counts: impl Fn(usize) -> bool) -> FxHashMap<Point, Leaves> {
    let mut names = leaves(dreams);
    names.values_mut().for_each(|names| names.retain(|number, _| may_count(*number)));
    names.values_mut().flat_map(BTreeMap::values_mut).for_each(|left| *left = signs(left, &counts));
    names
}

/// The numbers of a run's dreams that count, as they were first named, the likelier to win first among those of one asking. Among thousands of numbers some win by
/// luck: a name counts while it held more often when asked again than luck explains. Others hold in every room alike, as a clock's does.
pub fn pushed(dreams: &[Dream], counts: impl Fn(usize) -> bool) -> Vec<Pushed> {
    let (answers, leaves) = (answers(dreams), leaves(dreams));
    let holds = |answers: &Answers| !is_luck(answers.held, answers.failed, WRONG);
    let mut pushed: Vec<Pushed> = Vec::new();
    for dream in dreams {
        let mut found: Vec<&Found> = dream.found.iter().filter(|found| holds(&answers[&(dream.room, found.number)])).collect();
        found.sort_by_key(|found| (found.tries, found.number));
        for number in found.into_iter().map(|found| found.number) {
            let left = &leaves[&dream.room][&number];
            if !left.is_empty() && !pushed.iter().any(|one| (one.room, one.number) == (dream.room, number)) {
                pushed.push(Pushed { room: dream.room, number, leaves: left.clone(), signs: signs(left, &counts), at: wins_at(dreams, dream.room, number), from: begins_at(dreams, dream.room, number) });
            }
        }
    }
    pushed
}

/// The numbers that ever won something in this room, though it may have been luck. Nobody knows what their wins leave.
pub fn ever_won(dreams: &[Dream], room: Point) -> Vec<Pushed> {
    let numbers: BTreeSet<Move> = dreams.iter().filter(|dream| dream.room == room).flat_map(|dream| &dream.found).map(|found| found.number).collect();
    numbers.into_iter().map(|number| Pushed { room, number, leaves: Vec::new(), signs: Vec::new(), at: wins_at(dreams, room, number), from: begins_at(dreams, room, number) }).collect()
}

/// The rooms where some number surely won something after one dream or another, whatever later ones said, if any told at which value.
pub fn once_sure(dreams: &[Dream], may_count: impl Fn(Move) -> bool) -> BTreeSet<Point> {
    let mut answers: FxHashMap<(Point, Move), (u32, u32)> = FxHashMap::default();
    let agains = dreams.iter().flat_map(|dream| dream.again.iter().map(|again| (dream.room, again))).filter(|(_, again)| may_count(again.number));
    let sure: BTreeSet<(Point, Move)> = agains.filter_map(|(room, again)| {
        let all = answers.entry((room, again.number)).or_default();
        *all = (all.0 + again.held, all.1 + again.failed);
        (!is_luck(all.0, all.1, WRONG)).then_some((room, again.number))
    }).collect();
    let told: BTreeSet<(Point, Move)> = dreams.iter().flat_map(|dream| dream.found.iter().filter(|found| found.at.is_some()).map(|found| (dream.room, found.number))).collect();
    sure.intersection(&told).map(|(room, _)| *room).collect()
}

fn found_there(dreams: &[Dream], room: Point, number: Move) -> impl Iterator<Item = &Found> {
    dreams.iter().filter(move |dream| dream.room == room).flat_map(|dream| &dream.found).filter(move |found| found.number == number)
}

/// Halfway from where dreams began to where wins set it: who is fresh may be further off than any dream was. None: wins don't set it further off than dreams began.
fn begins_at(dreams: &[Dream], room: Point, number: Move) -> Option<u8> {
    let left = |value: fn(&Found) -> Option<u8>| found_there(dreams, room, number).filter_map(value).map(|value| number.left(value));
    let (began, set) = (middle(left(|found| found.began).collect())?, middle(left(|found| found.at.filter(|_| found.before.is_some())).collect())?);
    (set > began).then(|| !(began + (set - began) / 2))
}

fn middle(mut values: Vec<u8>) -> Option<u8> {
    values.sort_unstable();
    values.get(values.len() / 2).copied()
}

fn wins_at(dreams: &[Dream], room: Point, number: Move) -> Option<u8> {
    let found = || found_there(dreams, room, number);
    let told = middle(found().filter_map(|found| Some(number.came_to(found.before?, found.at?))).collect());
    told.or_else(|| middle(found().filter_map(|found| found.at).collect()))
}

/// The rooms where a mark is an event of the place: not named far from there in both more askings and more rooms than in and beside it. What setting bytes
/// does anywhere is no event of a place. Rooms count too because two wins can raise one counter, and one is asked about more often than the other; askings
/// because one false name far away must cost a true one nothing.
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

/// In a room of such numbers, how far it is to the end of the first with which the save of this memory can still win something. One at most: a place for each pair of
/// two would be thousands. So each try draws which is first (play.rs).
pub fn still_to_go(pushed: &[Pushed], room: Point, memory: &[u8]) -> Option<Level> {
    let first = pushed.iter().find(|one| one.room == room && can_win(&one.signs, memory))?;
    Some((first.number, first.number.left(memory[first.number.byte])))
}

/// Whether a save's level is by a number that doesn't count in its room any more: else what a false name kept would stay for good. One that only lost its turn
/// keeps its saves: they may be the furthest along with it, or have won.
pub fn outdated(pushed: &[Pushed], room: Point, level: Option<Level>) -> bool {
    level.is_some_and(|(number, _)| !pushed.iter().any(|one| (one.room, one.number) == (room, number)))
}

#[cfg(test)]
pub(crate) mod tests {
    use proptest::prelude::*;

    use super::*;
    use crate::console::{START, UP};

    fn pushed(dreams: &[Dream]) -> Vec<Pushed> {
        super::pushed(dreams, |_| false)
    }

    const HERE: Point = [1, 0];
    const BESIDE: Point = [1, 1];
    const FAR: Point = [5, 5];
    const NUMBER: Move = Move::down(7);
    const OTHER: Move = Move::down(8);
    const FLAGS: usize = 9;
    const KRAID: Mark = (FLAGS, 1, 1);
    const RIDLEY: Mark = (FLAGS, 2, 2);

    fn dream(room: Point, number: Move, mark: Mark) -> Dream {
        Dream { room, found: vec![Found { number, marks: vec![mark], wins: 7, tries: 40, at: None, before: None, began: None }], again: vec![Again { number, held: 2, failed: 0 }], ..Dream::default() }
    }

    fn rooms(pushed: &[Pushed]) -> Vec<Point> {
        pushed.iter().map(|one| one.room).collect()
    }

    /// The level in HERE of a save with NUMBER at 3 and OTHER at 4 whose FLAGS byte holds each of these.
    fn levels(dreams: &[Dream], flags: &[u8]) -> Vec<Option<Level>> {
        let pushed = pushed(dreams);
        flags.iter().map(|&flag| still_to_go(&pushed, HERE, &[0, 0, 0, 0, 0, 0, 0, 3, 4, flag])).collect()
    }

    pub(crate) const TINY: Whereabouts = Whereabouts { bytes: [Some(771), Some(772)], scrolled: [true, false] };

    /// tiny/'s console, and where it comes to 12 steps up from its first room.
    pub(crate) fn up_from_the_first_room() -> (Console, Packer, Vec<Vec<u8>>) {
        let [core, rom] = ["QUICKNES_CORE", "TINY_ROM"].map(|name| std::env::var_os(name).expect("run in the flake's shell"));
        let mut console = Console::open(core.as_ref(), rom.as_ref(), None).unwrap();
        for (buttons, frames) in [(0, 90), (START, 5), (0, 20), (UP, 70)] {
            console.hold(buttons, frames);
        }
        let states: Vec<Vec<u8>> = (0..12).map(|_| { console.hold(0, 4); console.now().unwrap() }).collect();
        (console, Packer::new(&states[0]).unwrap(), states)
    }

    pub(crate) const START_AT: Point = [0, 240];

    pub(crate) fn in_the_first_room(player: &Dreamer, state: &[u8]) -> Point {
        let here = Camera::new(player.console, state, START_AT);
        TINY.place(here.position, here.scroll, &player.memory_of(state), &[]).room().unwrap()
    }

    fn at(state: &[u8]) -> Rc<Moment> {
        Rc::new(Moment { state: state.to_vec(), here: true })
    }

    #[test]
    fn what_is_asked_about_a_number_is_the_press_that_moved_it() {
        let (mut console, mut packer, states) = up_from_the_first_room();
        let (never_changed, play, mut dice) = (vec![0; 1 << 16], play::Learned::default(), Dice::new(&[0]));
        let mut player = Dreamer::new(&mut console, &mut packer, &TINY, Vec::new());
        let room = in_the_first_room(&player, &states[0]);
        let learned = Learned { never_changed: &never_changed, lasting: &[], things: &[], rooms: &FxHashSet::from_iter([room]), play: &play };
        let origin = Origin { state: states[0].clone(), position: START_AT, way_in: Vec::new() };
        let mut its = OwnWorld::new(&mut player, &learned, room, &[origin], &[]).unwrap();
        let asked = (0..10).map(|_| {
            let (mut states, mut watched, mut moves) = (Vec::new(), Watched::new(room), Moves::default());
            let (segment, _) = its.goes_on(&mut player, &learned, &mut dice, |console, camera, now| { states.push(now.to_vec()); watched.see(console, &TINY, camera, now) }).unwrap();
            moves.see(&player, watched, &segment.presses, &[], &mut dice);
            for question in moves.questions.values().flatten() {
                assert!(player.after(&question.before.state, question.button()) == states[question.step + 1]);
            }
            moves.questions.len()
        });
        assert!(asked.sum::<usize>() > 100);
    }

    /// A red door of Metroid was hit in one try of 500, and mostly after what moves in every try had used up the frames for asking.
    #[test]
    fn whoever_was_asked_least_comes_first_then_a_name_then_what_moved_in_the_fewest_of_all_the_tries() {
        let [often, sometimes, once] = [1200, 1201, 1202].map(|byte| Move { byte, rises: true }); // tiny leaves them alone
        let (mut console, mut packer, states) = up_from_the_first_room();
        let mut player = Dreamer::new(&mut console, &mut packer, &TINY, Vec::new());
        for (name, asked, first, wait) in [(None, None, once, 2), (Some(often), None, often, 3 + 2), (None, Some(once), sometimes, 2)] {
            let mut moves = Moves { names: name.map(|name| (name, Vec::new())).into_iter().collect(), asked: asked.map(|asked| (asked, 1)).into_iter().collect(), ..Moves::default() };
            let mut dice = Dice::new(&[0]);
            for moved in [&[often, sometimes][..], &[often, sometimes], &[often, once], &[often]] {
                let then = player.poked(&states[0], moved.iter().map(|way| (way.byte, player.memory_of(&states[0])[way.byte] + 1)));
                let watched = Watched { room: HERE, moments: vec![at(&states[0]), at(&then)] };
                moves.see(&player, watched, &[0, 0], &[], &mut dice);
            }
            player.frames = 1; // so the first question uses up what may be asked in vain
            moves.ask(&mut player, &mut dice);
            let is_asked = moves.asked.keys().copied().filter(|&way| Some(way) != asked);
            assert_eq!(is_asked.collect::<Vec<_>>(), [first]);
            assert_eq!(moves.questions.values().map(Vec::len).sum::<usize>(), wait, "no more frames for the others");
        }
    }

    #[test]
    fn nobody_asks_about_the_stack_a_supply_a_name_that_held_or_one_she_can_win_nothing_by() {
        const SHE_HAS: usize = 1200;
        let [supply, held, no_use, other] = [1201, 1202, 1203, 1204].map(|byte| Move { byte, rises: true });
        let (mut console, mut packer, states) = up_from_the_first_room();
        let mut player = Dreamer::new(&mut console, &mut packer, &TINY, Vec::new());
        let start = player.poked(&states[0], [(SHE_HAS, 1)]);
        let stack = Move { byte: player.console.stack(&start).start, rises: true };
        let then = player.poked(&start, [stack, supply, held, no_use, other].iter().map(|way| (way.byte, player.memory_of(&start)[way.byte] + 1)));
        let mut moves = Moves { names: Leaves::from([(held, Vec::new()), (no_use, vec![(SHE_HAS, 1, 1)])]), again: [(held, [1, 0])].into(), ..Moves::default() };
        let mut dice = Dice::new(&[0]);
        let watched = Watched { room: HERE, moments: vec![at(&start), at(&then)] };
        moves.see(&player, watched, &[0, 0], &[Thing { byte: supply.byte, bits: 255, least: 1 }], &mut dice);
        player.frames = 1_000_000;
        moves.ask(&mut player, &mut dice);
        assert_eq!(moves.asked.into_keys().collect::<Vec<_>>(), [other]);
    }

    /// Kraid dead in one line and Ridley in another switched both off for everybody.
    #[test]
    fn a_number_counts_for_each_save_that_can_still_win_by_it() {
        let asked = [dream(HERE, NUMBER, KRAID), dream(BESIDE, OTHER, RIDLEY)];
        assert_eq!(levels(&asked, &[0, 1, 2, 3]), [Some((NUMBER, 3)), None, Some((NUMBER, 3)), None]);
        assert_eq!(rooms(&pushed(&asked)), [HERE, BESIDE]);
        assert!(can_win(&[], &[]), "nobody knows what that leaves");
    }

    #[test]
    fn two_numbers_of_a_room_count_one_after_the_other_as_first_named() {
        let asked = [dream(HERE, NUMBER, KRAID), dream(HERE, OTHER, RIDLEY), dream(HERE, OTHER, RIDLEY)];
        assert_eq!(levels(&asked, &[0, 1, 3]), [Some((NUMBER, 3)), Some((OTHER, 4)), None]);
    }

    #[test]
    fn of_a_number_that_won_perhaps_by_luck_nobody_says_what_it_leaves() {
        let once = |room, number, mark| Dream { again: Vec::new(), ..dream(room, number, mark) };
        let dreams = [dream(HERE, NUMBER, KRAID), once(HERE, OTHER, RIDLEY), once(HERE, OTHER, RIDLEY), once(FAR, OTHER, RIDLEY)];
        let told = |all: Vec<Pushed>| all.into_iter().map(|one| (one.room, one.number, one.leaves)).collect::<Vec<_>>();
        assert_eq!(told(pushed(&dreams)), [(HERE, NUMBER, vec![KRAID])]);
        assert_eq!([BESIDE, HERE].map(|room| told(ever_won(&dreams, room))), [vec![], vec![(HERE, NUMBER, Vec::new()), (HERE, OTHER, Vec::new())]]);
    }

    #[test]
    fn who_won_surely_once_stays_known_and_failures_before_count_too() {
        let told_at = |at| Found { at, ..dream(HERE, NUMBER, KRAID).found[0].clone() };
        let answers = |at, all: &[(u32, u32)]| all.iter().map(|&(held, failed)| Dream { room: HERE, found: vec![told_at(at)], again: vec![Again { number: NUMBER, held, failed }], ..Dream::default() }).collect::<Vec<_>>();
        let are = |at, all: &[(u32, u32)]| once_sure(&answers(at, all), |_| true).len();
        assert_eq!([are(Some(1), &[(2, 0), (0, 9_999)]), are(Some(1), &[(0, 9_999), (2, 0)]), are(None, &[(2, 0)])], [1, 0, 0]);
        assert!(once_sure(&answers(Some(1), &[(2, 0)]), |_| false).is_empty());
    }

    #[test]
    fn a_name_counts_while_luck_doesnt_explain_how_often_it_held_whatever_others_did() {
        let asked = |held, failed| Dream { again: vec![Again { number: NUMBER, held, failed }], ..Dream::default() };
        let named = Dream { again: Vec::new(), ..dream([0, 0], NUMBER, KRAID) };
        let are = |again: &[Dream]| pushed(&[&[named.clone(), named.clone()], again].concat()).len();
        assert_eq!([are(&[]), are(&[asked(0, 9)]), are(&[asked(1, 0)]), are(&[asked(1, 0), asked(1, 0)])], [0, 0, 0, 1], "named by luck twice is still unasked");
        assert_eq!([(2, 13), (2, 14), (3, 41), (3, 42), (900, 1100), (5_000, 95_000), (900, 99_100)].map(|(held, failed)| are(&[asked(held, failed)])), [1, 0, 1, 0, 1, 1, 0]);
        assert_eq!(pushed(&[1, 2, 3, 4, 5].map(|byte| dream([5 * byte as i64, 0], Move::down(byte), (FLAGS, 1 << byte, 1 << byte)))).len(), 5, "all of a game's may be true");
        assert_eq!(rooms(&pushed(&[dream(HERE, NUMBER, KRAID), Dream { room: FAR, ..named.clone() }])), [HERE], "what it does in one room says nothing of another");
    }

    #[test]
    fn a_number_leaves_whatever_it_left_at_any_time() {
        assert_eq!(pushed(&[dream(HERE, NUMBER, KRAID), dream(HERE, NUMBER, RIDLEY)]), [Pushed { room: HERE, number: NUMBER, leaves: vec![KRAID, RIDLEY], signs: vec![KRAID, RIDLEY], at: None, from: None }]);
    }

    #[test]
    fn a_number_wins_at_the_middle_of_where_dreams_saw_it_win() {
        let at = |at| Dream { found: vec![Found { number: NUMBER, marks: vec![KRAID], wins: 7, tries: 40, at, before: None, began: None }], ..dream(HERE, NUMBER, KRAID) };
        let of = |ats: &[Option<u8>]| pushed(&ats.iter().map(|&one| at(one)).collect::<Vec<_>>())[0].at;
        assert_eq!([of(&[None]), of(&[None, Some(8)]), of(&[Some(200), Some(8), Some(9)])], [None, Some(8), Some(9)]);
        let beside = Dream { room: BESIDE, ..at(Some(1)) };
        assert_eq!(pushed(&[at(Some(8)), beside.clone(), beside])[0].at, Some(8), "in another room it wins something else");
    }

    /// A door's hits fell from 5 to 1, and the last set the number to 80, for as long as it stands open. Taken for its end, that was behind who had hit nothing yet.
    #[test]
    fn a_win_that_sets_its_number_anew_came_one_step_further() {
        let up = Move { rises: true, ..NUMBER };
        assert_eq!([NUMBER.came_to(1, 80), NUMBER.came_to(5, 4), NUMBER.came_to(5, 5), NUMBER.came_to(0, 80)], [0, 4, 5, 0]);
        assert_eq!([up.came_to(8, 0), up.came_to(8, 9), up.came_to(255, 0)], [9, 9, 255]);
        let hit = |before| Dream { found: vec![Found { at: Some(80), before, ..dream(HERE, NUMBER, KRAID).found[0].clone() }], ..dream(HERE, NUMBER, KRAID) };
        let old = [None, None].map(hit);
        assert_eq!([pushed(&old)[0].at, pushed(&[&old[..], &[hit(Some(1))]].concat())[0].at], [Some(80), Some(0)], "older dreams don't say what it was before");
    }

    #[test]
    fn a_number_begins_nearer_than_wins_set_it_if_no_dream_began_as_far_off() {
        let won = |began, before, at| Dream { found: vec![Found { at: Some(at), before: Some(before), began: Some(began), ..dream(HERE, NUMBER, KRAID).found[0].clone() }], ..dream(HERE, NUMBER, KRAID) };
        let from = |dreams: &[Dream]| pushed(dreams)[0].from;
        assert_eq!([from(&[won(3, 1, 80), won(5, 1, 80), won(4, 2, 1)]), from(&[won(3, 1, 80)])], [Some(!42), Some(!41)], "who is fresh has 5 to go, though no dream began there");
        assert_eq!(from(&[won(70, 1, 0), won(60, 1, 0), won(70, 1, 255)]), None, "one odd win");
        assert_eq!([won(5, 1, 0), won(5, 1, 5), won(5, 1, 3), dream(HERE, NUMBER, KRAID)].map(|dream| from(&[dream])), [None; 4]);
    }

    #[test]
    fn a_count_that_each_win_raises_is_no_sign_of_one_unless_there_is_nothing_else() {
        const ROOM_FOR_MISSILES: usize = 8;
        let won = |marks: &[Mark]| Dream { found: vec![Found { number: NUMBER, marks: marks.to_vec(), wins: 7, tries: 40, at: None, before: None, began: None }], ..dream(HERE, NUMBER, KRAID) };
        let killed = [won(&[(ROOM_FOR_MISSILES, 85, 80), KRAID]), won(&[(ROOM_FOR_MISSILES, 127, 101), KRAID])];
        let copies_held_his_kill = won(&[(ROOM_FOR_MISSILES, 203, 139)]);
        let signs = |dreams: &[Dream]| super::pushed(dreams, |byte| byte == ROOM_FOR_MISSILES).remove(0).signs;
        assert_eq!([signs(&killed[..1]), signs(&killed), signs(&[killed[0].clone(), copies_held_his_kill.clone()])], [[KRAID], [KRAID], [KRAID]]);
        assert_eq!(names(&killed, any, |byte| byte == ROOM_FOR_MISSILES)[&HERE], Leaves::from([(NUMBER, vec![KRAID])]), "what he is asked again with");
        assert_eq!(signs(&[copies_held_his_kill]), [(ROOM_FOR_MISSILES, 203, 139)]);
    }

    #[test]
    fn what_rooms_everywhere_name_alike_is_no_event_of_any() {
        assert_eq!(pushed(&[[0, 0], [5, 0], [10, 0]].map(|room| dream(room, NUMBER, KRAID))), []);
        assert_eq!(rooms(&pushed(&[dream(HERE, NUMBER, KRAID), dream(BESIDE, NUMBER, KRAID)])), [HERE, BESIDE]);
    }

    #[test]
    fn a_false_name_far_away_costs_a_true_one_nothing_nor_does_another_asked_more_often() {
        let false_names = [dream([15, 0], OTHER, KRAID), dream([25, 0], OTHER, KRAID)];
        assert_eq!(rooms(&pushed(&[&[dream(HERE, NUMBER, KRAID), dream(HERE, NUMBER, KRAID)], &false_names[..]].concat())), [HERE]);
        assert_eq!(rooms(&pushed(&[vec![dream(HERE, NUMBER, KRAID)], vec![dream(FAR, NUMBER, KRAID); 5]].concat())), [HERE, FAR]);
        let two_rooms_off = [HERE[0] + 2, HERE[1]];
        assert_eq!(rooms(&pushed(&[vec![dream(HERE, NUMBER, KRAID), dream(FAR, NUMBER, KRAID)], vec![dream(two_rooms_off, NUMBER, KRAID); 5]].concat())), [two_rooms_off]);
    }

    #[test]
    fn only_a_number_no_longer_named_in_the_room_takes_its_saves_along() {
        let named = pushed(&[dream(HERE, OTHER, KRAID), dream(HERE, NUMBER, RIDLEY)]);
        assert!(!outdated(&named, HERE, Some((NUMBER, 1))) && !outdated(&named, FAR, None));
        assert!(outdated(&named, FAR, Some((NUMBER, 1))) && outdated(&[], HERE, Some((NUMBER, 1))));
    }

    fn any(_: Move) -> bool {
        true
    }

    fn anywhere(_: Point, _: Point) -> Option<bool> {
        Some(true)
    }

    fn asked(room: Point, asked_at: u64, ends: &[Point], numbers: &[Move]) -> Dream {
        let ends = ends.iter().map(|&room| End { room, at: 1, through: Vec::new() }).collect();
        let found = numbers.iter().map(|&number| Found { number, marks: Vec::new(), wins: 7, tries: 7, at: None, before: None, began: None }).collect();
        Dream { room, asked_at, ends, found, ..Dream::default() }
    }

    #[test]
    fn a_room_is_asked_ever_more_seldom_until_there_is_more_to_lend() {
        let mut before = Vec::new();
        for frames in 10..100 {
            if !to_ask(&[HERE], &before, anywhere, any, |_| 0, frames).is_empty() {
                before.push(asked(HERE, frames, &[], &[]));
            }
        }
        assert_eq!(before.iter().map(|dream| dream.asked_at).collect::<Vec<_>>(), [10, 11, 13, 17, 25, 41, 73]);
        assert_eq!([73, 74].map(|since| to_ask(&[HERE], &before, anywhere, any, |_| since, 100)), [vec![], vec![HERE]]);
    }

    #[test]
    fn a_room_that_an_old_dream_came_into_is_read_as_no_end() {
        #[derive(Serialize)]
        struct OldEnd { room: Point, took: Vec<(usize, u8, u8)>, at: u64 }
        #[derive(Serialize)]
        struct Old { room: Point, ends: Vec<OldEnd>, found: [(); 0], again: [(); 0], tries: u64, frames: u64, seed: i64 }
        let old = Old { room: HERE, ends: vec![OldEnd { room: FAR, took: vec![(5, 255, 9)], at: 7 }], found: [], again: [], tries: 7, frames: 9, seed: 1 };
        let read: Dream = rmp_serde::from_slice(&rmp_serde::to_vec_named(&old).unwrap()).unwrap();
        assert_eq!((read.ends, read.came_into), (Vec::new(), vec![Entered { room: FAR }]));
    }

    fn of_front(room: Point, asked_at: u64, frames: u64) -> Dream {
        Dream { room, asked_at, frames, is_of_front: true, ..Dream::default() }
    }

    fn in_vain(fronts: &[Point], before: &mut Vec<Dream>, played_in: &dyn Fn(Point) -> u64, played: u64) -> Vec<u64> {
        in_vain_by_dice(&[], fronts, before, played_in, played)
    }

    /// The frames that each of these fronts dreams in vain until they may no more.
    fn in_vain_by_dice(by_dice: &[Point], fronts: &[Point], before: &mut Vec<Dream>, played_in: &dyn Fn(Point) -> u64, played: u64) -> Vec<u64> {
        let first = before.len();
        while let more @ [_, ..] = &more_of(fronts, before, |room| by_dice.contains(&room), played_in, played)[..] {
            before.extend(more.iter().map(|&(room, frames)| of_front(room, played, frames)));
        }
        fronts.iter().map(|room| before[first..].iter().filter(|dream| dream.room == *room).map(|dream| dream.frames).sum()).collect()
    }

    #[test]
    fn once_dreams_got_on_none_is_much_longer() {
        let on = |at| Dream { ends: vec![End { room: FAR, at, through: Vec::new() }], ..of_front(HERE, 1, 10_000_000) };
        let told = [on(50), on(100), on(5000), of_front(HERE, 1, 30_000_000)];
        assert_eq!(more_of(&[HERE], &told, |_| false, |_| u64::MAX, 2 * LATELY), [(HERE, PATIENCE * 100 * A_TRY); AT_ONCE as usize]);
        assert!(more_of(&[HERE], &told, |_| false, |_| u64::MAX, LATELY).is_empty(), "those that got on took their part too");
    }

    #[test]
    fn a_front_dreams_few_at_once_so_that_the_next_go_by_what_they_told() {
        let before = [HERE, FAR].map(|room| of_front(room, 1, 1_000_000));
        let times = |is_by_dice: bool| {
            let more = more_of(&[HERE, FAR], &before, |_| is_by_dice, |_| u64::MAX, 20 * LATELY);
            [HERE, FAR].map(|front| more.iter().filter(|(room, _)| *room == front).count() as u64)
        };
        assert_eq!([false, true].map(times), [[AT_ONCE; 2], [u64::from(ENOUGH); 2]], "what the dice draw tells only together what it takes");
    }

    const DREAMT: u64 = 50_000_000; // by each front before: her next dream takes 1.1M frames

    fn dreamt_long_ago(fronts: &[Point]) -> Vec<Dream> {
        fronts.iter().map(|&room| of_front(room, 1, DREAMT)).collect()
    }

    /// Whether they shared all by these parts, but for what is less than one more dream.
    fn is_shared(frames: &[u64], all: u64, parts: &[u64]) -> bool {
        const LONGEST: u64 = 1_300_000;
        let its = parts.iter().map(|part| all * part / parts.iter().sum::<u64>());
        frames.len() == parts.len() && frames.iter().zip(its).all(|(frames, its)| (its.saturating_sub(LONGEST)..=its).contains(frames))
    }

    #[test]
    fn the_second_front_has_half_as_many_frames_as_the_first_the_third_a_third_and_who_had_all_of_hers_leaves_them_to_the_others() {
        let rooms = [HERE, BESIDE, FAR];
        let of = |fronts: &[Point], played_in: &dyn Fn(Point) -> u64| in_vain(fronts, &mut dreamt_long_ago(&rooms), played_in, 2 * LATELY);
        for (fronts, parts) in [(1, &[1][..]), (2, &[2, 1]), (3, &[6, 3, 2])] {
            let frames = of(&rooms[..fronts], &|_| u64::MAX);
            assert!(is_shared(&frames, LATELY / 4, parts), "{fronts}: {frames:?}");
        }
        assert!(is_shared(&of(&rooms, &|room| if room == HERE { DREAMT } else { u64::MAX }), LATELY / 4, &[0, 2, 1]), "the first has had all of hers");
    }

    #[test]
    fn the_seventh_front_dreams_too() {
        let fronts: Vec<Point> = (0..7).map(|k| [k, 0]).collect();
        let frames = in_vain(&fronts, &mut dreamt_long_ago(&fronts), &|_| u64::MAX, 2 * LATELY);
        assert!(frames.iter().all(|&frames| frames > 0), "{frames:?}");
    }

    #[test]
    fn who_goes_by_dice_dreams_first_and_the_others_share_what_is_left() {
        let (fronts, all) = ([[0, 0], [1, 0], [2, 0], [3, 0]], LATELY / 4);
        let of = |by_dice: &[Point], lack: u64| in_vain_by_dice(by_dice, &fronts, &mut dreamt_long_ago(&fronts), &|room| if by_dice.contains(&room) { DREAMT + lack } else { u64::MAX }, 2 * LATELY);
        for (by_dice, parts) in [(&fronts[3..], [0, 0, 0, 1]), (&fronts[2..], [0, 0, 2, 1]), (&fronts[..], [12, 6, 4, 3])] {
            let frames = of(by_dice, u64::MAX - DREAMT);
            assert!(is_shared(&frames, all, &parts), "{by_dice:?}: {frames:?}");
        }
        let [others @ .., last] = &of(&fronts[3..], all / 4)[..] else { unreachable!() };
        assert!(*last > 0 && is_shared(others, all - last, &[6, 3, 2]), "{others:?}, {last}");
    }

    #[test]
    fn fronts_by_dice_or_not_that_come_and_go_never_take_more_than_a_quarter_of_what_was_played_lately() {
        let rooms: Vec<Point> = (0..60).map(|k| [k, 0]).collect();
        let by_dice: Vec<Point> = rooms.iter().copied().filter(|[k, _]| k % 3 == 1).collect();
        let mut before = Vec::new();
        for (round, fronts) in rooms.windows(8).enumerate() {
            let played = round as u64 * LATELY / 20;
            in_vain_by_dice(&by_dice, fronts, &mut before, &|_| u64::MAX, played);
            let lately: u64 = before.iter().filter(|dream| dream.asked_at + LATELY > played).map(|dream| dream.frames).sum();
            let may = played.min(LATELY) / 4;
            assert!((may * 3 / 4..=may).contains(&lately), "{lately} of {may} at {played}");
        }
        assert!(more_of(&[], &before, |_| true, |_| u64::MAX, 2 * LATELY).is_empty());
    }

    #[test]
    fn in_a_young_game_fronts_take_a_quarter_of_what_was_played_too() {
        let mut before = Vec::new();
        for played in [100_000, 1_000_000, 5_000_000, 20_000_000, 60_000_000] {
            in_vain(&[HERE, FAR], &mut before, &|_| u64::MAX, played);
            let dreamt: u64 = before.iter().map(|dream| dream.frames).sum();
            assert!((played / 8..=played / 4).contains(&dreamt) || played < 1_000_000 && dreamt <= played / 4, "{dreamt} of {played}");
        }
    }

    #[test]
    fn what_a_room_dreamt_lately_counts_also_once_it_is_no_front_any_more_and_what_others_dreamt_does_not() {
        let mut before: Vec<Dream> = (0..1000).map(|_| Dream { is_of_front: false, ..of_front(BESIDE, 2 * LATELY, SHORTEST) }).collect();
        let one_after_the_other: Vec<u64> = (0..5).flat_map(|k| in_vain(&[[k, 9]], &mut before, &|_| u64::MAX, 2 * LATELY)).collect();
        assert!((LATELY / 5..=LATELY / 4).contains(&one_after_the_other.iter().sum()), "{one_after_the_other:?}");
        assert!(in_vain(&[[5, 9]], &mut before, &|_| u64::MAX, 3 * LATELY)[0] > LATELY / 5, "later there is as much again");
    }

    #[test]
    fn what_is_news_is_soon_asked_again_and_what_came_often_enough_is_not() {
        let quiet = [asked(HERE, 1, &[], &[]), asked(HERE, 50, &[], &[])];
        for (ends, numbers, is_sure, due) in [(&[FAR][..], &[][..], Some(true), [false, true, true, false]), (&[FAR], &[], Some(false), [false, true, true, true]), (&[], &[NUMBER], None, [false, true, true, false]), (&[FAR], &[], None, [false; 4])] {
            let is_due = |times: u64| {
                let told = (51..=50 + times).map(|at| asked(HERE, at, ends, numbers));
                !to_ask(&[HERE], &quiet.iter().cloned().chain(told).collect::<Vec<_>>(), |_, _| is_sure, any, |_| 0, 51 + times).is_empty()
            };
            assert_eq!([0, 1, 3, 5].map(is_due), due);
        }
        let of_others = [asked(HERE, 1, &[], &[NUMBER]), asked(BESIDE, 1, &[], &[NUMBER]), asked(FAR, 1, &[], &[NUMBER]), asked(HERE, 50, &[], &[]), asked(HERE, 51, &[], &[NUMBER])];
        assert_eq!(to_ask(&[HERE], &of_others, anywhere, any, |_| 0, 52), [HERE], "a number is another in each room");
    }

    #[test]
    fn within_a_round_only_what_may_be_luck_is_asked_again() {
        let is_due = |told: &[Move], times| !to_ask(&[HERE], &vec![asked(HERE, 5, &[], told); times], anywhere, any, |_| 5, 5).is_empty();
        assert_eq!([0, 1, 2, 3, 4].map(|times| [is_due(&[], times), is_due(&[NUMBER], times)]), [[true, true], [false, true], [false, true], [false, false], [false, false]]);
    }

    #[test]
    fn a_room_whose_askings_have_no_time_begins_anew() {
        let undated = [asked(HERE, 0, &[], &[]), asked(HERE, 0, &[], &[])];
        let then = |asked_at: &[u64], frames| to_ask(&[HERE], &undated.iter().cloned().chain(asked_at.iter().map(|&at| asked(HERE, at, &[], &[]))).collect::<Vec<_>>(), anywhere, any, |_| 0, frames);
        assert_eq!([then(&[], 900), then(&[900], 901), then(&[900, 901], 902), then(&[900, 901], 903)], [vec![HERE], vec![HERE], vec![], vec![HERE]]);
        assert_eq!(then(&[900, 0], 901), [HERE], "a program from before played on");
    }

    #[test]
    fn new_rooms_are_asked_first_and_then_who_took_longest() {
        let took = |room, frames| Dream { room, frames, ..Dream::default() };
        assert_eq!(to_ask(&[FAR, HERE, BESIDE], &[took(HERE, 9), took(FAR, 5)], anywhere, any, |_| 0, 1), [BESIDE, HERE, FAR]);
        assert!(to_ask(&[], &[took(HERE, 9)], anywhere, any, |_| 0, 1).is_empty(), "nobody stands there");
    }

    #[test]
    fn a_number_that_rises_is_nearer_its_end_the_higher_it_is() {
        let hits = Move { byte: 7, rises: true };
        let named = pushed(&[dream(HERE, hits, KRAID)]);
        assert_eq!([0, 200, 255].map(|value| still_to_go(&named, HERE, &[0, 0, 0, 0, 0, 0, 0, value, 0, 0])), [255, 55, 0].map(|left| Some((hits, left))));
    }

    proptest! {
        #![proptest_config(ProptestConfig::with_cases(100))]
        #[test]
        fn what_is_no_luck_is_none_a_thousand_times_over(came in 0..200u32, not in 0..200u32, chance in prop_oneof![Just(WRONG), Just(COIN)], times in 1..1000u32) {
            prop_assert!(is_luck(came, not, chance) || !is_luck(came * times, not * times, chance));
        }
    }

    #[test]
    fn seven_wins_to_none_are_sure_and_seven_to_two_are_luck() {
        assert_eq!([(6, 0), (7, 0), (9, 1), (10, 1), (7, 2), (0, 7)].map(|(ups, downs)| is_luck(ups, downs, COIN)), [true, false, true, false, true, true]);
    }

    #[test]
    fn a_freak_began_reading_does_not_disable_open_door_clock() {
        let found = |began| Found { number: NUMBER, marks: vec![KRAID], wins: 7, tries: 7, at: Some(80), before: Some(1), began: Some(began) };
        let from = |began: &[u8]| begins_at(&[Dream { room: HERE, found: began.iter().map(|&one| found(one)).collect(), ..Dream::default() }], HERE, NUMBER).map(|from| !from);
        assert_eq!(from(&[5, 5, 5]), Some(42));
        assert_eq!(from(&[5, 5, 5, 80]), Some(42), "one dream begun in front of an open door does not turn off the clock guard");
    }
}
