//! Lending: a line is a throwaway copy that holds what some save holds, and what she pressed from there. One that comes to a room nobody stood in is played
//! again with fewer and fewer of the things, all else cleared: the fewest that are enough are what it took. Only answers leave this module, never a state.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;

use rustc_hash::FxHashSet;
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::dice::Dice;
use crate::dreams::{Mark, Player, Origin, LOOK};
use crate::place::{Camera, Point};

pub(crate) const STEPS: u32 = 350; // of 24 ways behind Metroid's statues once they were lent, 21 took more than 200 steps

/// Something to hold: a bit of a byte, or at least so much of a whole one. Kraid's kill and ten missiles are the same kind of fact.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub struct Thing {
    pub byte: usize,
    pub bits: u8,
    pub least: u8,
}

impl Thing {
    pub fn is_in(&self, value: u8) -> bool {
        value & self.bits >= self.least
    }

    pub fn is_amount(&self) -> bool {
        self.bits == 255
    }
}

/// One line that came to a room nobody stood in.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct End {
    pub room: Point,
    /// The fewest things with which its buttons still come there, and as little of each
    pub took: Vec<Thing>,
    /// Of a copy whose things fell by coins those it didn't hold: at even odds it might have; None: it held all
    #[serde(default)]
    pub lacked: Option<Vec<Thing>>,
}

/// What most of these dreams took, and the least of it that one did with. Most, for a door may already stand open for one save.
pub fn takes(dreams: &[Vec<Thing>]) -> Vec<Thing> {
    let mut least: BTreeMap<(usize, u8), Vec<u8>> = BTreeMap::new();
    dreams.iter().flatten().for_each(|thing| least.entry((thing.byte, thing.bits)).or_default().push(thing.least));
    let most = least.into_iter().filter(|(_, amounts)| 2 * amounts.len() > dreams.len());
    most.map(|((byte, bits), amounts)| Thing { byte, bits, least: amounts.into_iter().min().unwrap_or(0) }).collect()
}

pub(crate) struct Lender<'a> {
    pub player: Player<'a>,
    /// Bits whose change is a mark that nobody made yet, in play or here
    news: Vec<u8>,
    rooms: &'a FxHashSet<Point>,
    pub things: &'a [Thing],
    /// Those that left a mark, and all the marks
    lines: Vec<Line<'a>>,
    pub left: Vec<Mark>,
    pub ends: Vec<End>,
}

#[derive(Clone)]
pub(crate) struct Line<'a> {
    start: &'a Origin,
    /// Of the things those she held at the start, lent or her own
    held: Vec<Thing>,
    /// As in End
    lacked: Option<Vec<Thing>>,
    presses: Vec<u16>,
    pub now: Vec<u8>,
    pub now_at: Point,
    /// Where it is sure in which room she is
    room: Option<Point>,
}

impl<'a> Lender<'a> {
    /// rooms: where somebody stood. things: all there is to lend, of a supply the most that any save holds.
    pub fn new(player: Player<'a>, news: Vec<u8>, rooms: &'a FxHashSet<Point>, things: &'a [Thing]) -> Self {
        Lender { player, news, rooms, things, lines: Vec::new(), left: Vec::new(), ends: Vec::new() }
    }

    /// Every other time one of the lines that left a mark, if any did.
    pub fn one_to_go_on(&self, dice: &mut Dice) -> Option<Line<'a>> {
        let goes_on = !self.lines.is_empty() && dice.below(2) == 1;
        goes_on.then(|| self.lines[dice.below(self.lines.len() as u64) as usize].clone())
    }

    /// A copy of start led into room. Every other one holds all the things, for a door may take many; the others each by a coin, her own too: one may shut what
    /// another opens. None: other things or other luck led it elsewhere.
    pub fn copy(&mut self, start: &'a Origin, room: Point, dice: &mut Dice) -> Option<Line<'a>> {
        let by_coins = dice.below(2) == 1;
        let (mut held, lacked): (Vec<Thing>, Vec<Thing>) = self.things.iter().partition(|_| !by_coins || dice.below(2) == 1);
        dice.shuffle(&mut held); // took finds the last of them needed first
        let mut line = Line { start, now: self.lent(start, &held), held, lacked: by_coins.then_some(lacked), presses: Vec::new(), now_at: start.position, room: None };
        if start.way_in.is_empty() {
            return Some(line);
        }
        self.play(&mut line, &start.way_in, |_, _, _| ());
        line.presses.extend(&start.way_in);
        (line.room == Some(room)).then_some(line)
    }

    /// start's state, holding of the things these alone.
    fn lent(&self, start: &Origin, held: &[Thing]) -> Vec<u8> {
        self.player.poked(&start.state, holding(self.things, &self.player.memory_of(&start.state), held))
    }

    /// Goes on with the line, and takes apart what is new. saw: as in play.
    pub fn follow(&mut self, mut line: Line<'a>, presses: Vec<u16>, saw: impl FnMut(&Console, &Camera, &[u8])) {
        let before = self.player.memory_of(&line.now);
        let came = self.play(&mut line, &presses, saw);
        line.presses.extend(presses);
        let new: Vec<Point> = came.into_iter().filter(|room| !self.rooms.contains(room) && self.ends.iter().all(|end| end.room != *room)).collect();
        let after = self.player.memory();
        let marks: Vec<u8> = before.iter().zip(&after).zip(&self.news).map(|((was, is), news)| (was ^ is) & news).collect();
        if new.is_empty() && marks.iter().all(|&bits| bits == 0) {
            return;
        }
        let Some(marks) = self.player.outlives(marks, &after, &mut Dice::new(&[0])) else { return };
        for room in new {
            if let Some(took) = self.took(&line, room) {
                self.ends.push(End { room, took, lacked: line.lacked.clone() });
            }
        }
        let marks = self.not_by_itself(marks, &after, &line);
        if marks.iter().any(|&bits| bits != 0) {
            self.news.iter_mut().zip(&marks).for_each(|(news, bits)| *news &= !bits); // a second line to the same is none
            self.left.extend(marks.iter().enumerate().filter(|(_, &bits)| bits != 0).map(|(byte, &bits)| (byte, bits, after[byte] & bits)));
            self.lines.push(line);
        }
    }

    /// Goes on with the line; says which rooms it came to. saw is shown each step, and the state after it.
    fn play(&mut self, line: &mut Line, presses: &[u16], mut saw: impl FnMut(&Console, &Camera, &[u8])) -> FxHashSet<Point> {
        let player = &mut self.player;
        let mut camera = Camera::new(&player.rules.whereabouts, player.console, &line.now, line.now_at);
        let mut came = FxHashSet::default();
        player.load(&line.now);
        for &button in presses {
            player.press(button);
            line.now = player.now();
            camera.step(player.console, &line.now);
            line.room = player.rules.whereabouts.place(camera.position, camera.scroll, &player.memory_of(&line.now), &[]).room().filter(|_| camera.sure());
            came.extend(line.room);
            saw(player.console, &camera, &line.now);
        }
        line.now_at = camera.position;
        came
    }

    /// Which of these bits don't become so without a button.
    fn not_by_itself(&mut self, mut marks: Vec<u8>, after: &[u8], line: &Line) -> Vec<u8> {
        if marks.iter().any(|&bits| bits != 0) {
            self.player.load(&self.lent(line.start, &line.held));
            (0..STEPS + 2 * LOOK).for_each(|_| self.player.press(0));
            let idle = self.player.memory();
            idle.iter().zip(after).zip(&mut marks).for_each(|((idle, after), bits)| *bits &= idle ^ after);
        }
        marks
    }

    /// The fewest things with which the whole line comes to room; None: not even with all it had, as looking at it cost it her life.
    fn took(&mut self, line: &Line, room: Point) -> Option<Vec<Thing>> {
        if !self.comes(line, &line.held, room) {
            return None;
        }
        let (mut took, mut rest) = (Vec::new(), line.held.clone());
        // With took and rest it does, always: so the last thing of the shortest beginning of rest that is enough beside took is needed.
        while !self.comes(line, &took, room) {
            rest.truncate(least(rest.len(), |enough| self.comes(line, &[&took[..], &rest[..enough]].concat(), room)));
            took.extend(rest.pop());
        }
        for k in (0..took.len()).filter(|&k| took[k].is_amount()).collect::<Vec<_>>() {
            took[k].least = least(took[k].least as usize, |enough| {
                let mut less = took.clone();
                less[k].least = enough as u8;
                self.comes(line, &less, room)
            }) as u8;
        }
        Some(took)
    }

    /// Whether the line's buttons, she holding of the things only these at its start, come to room and she outlives it.
    fn comes(&mut self, line: &Line, held: &[Thing], room: Point) -> bool {
        let mut again = Line { now: self.lent(line.start, held), now_at: line.start.position, ..line.clone() };
        self.play(&mut again, &line.presses, |_, _, _| ()).contains(&room) && self.player.outlives(Vec::new(), &[], &mut Dice::new(&[0])).is_some()
    }
}

/// By halves: how much is enough, where works is known to be and none not to.
fn least(mut works: usize, mut is_enough: impl FnMut(usize) -> bool) -> usize {
    let mut fails = 0;
    while works - fails > 1 {
        let half = fails + (works - fails) / 2;
        *if is_enough(half) { &mut works } else { &mut fails } = half;
    }
    works
}

/// Her memory, holding of the things these alone. Of an amount one is left, never 0: a shot from none left makes 255.
fn holding(things: &[Thing], memory: &[u8], held: &[Thing]) -> BTreeMap<usize, u8> {
    let mut values = BTreeMap::new();
    for thing in things {
        let value = values.entry(thing.byte).or_insert(memory[thing.byte]);
        *value = if thing.is_amount() { (*value).min(1) } else { *value & !thing.bits };
    }
    held.iter().for_each(|thing| { values.entry(thing.byte).and_modify(|value| *value = if thing.is_amount() { thing.least } else { *value | thing.bits }); });
    values
}
