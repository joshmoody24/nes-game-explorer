//! Lending: a line is a throwaway copy that holds what some save holds, and what she pressed from there. One that comes to a room nobody stood in is played
//! again with fewer and fewer of the things, all else cleared: the fewest that are enough are what it took. A line may also begin where a number that was moved on
//! won something (dreams.rs): that too is what it took, unless the same buttons come there without. Only answers leave this module, never a state.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::rc::Rc;

use rustc_hash::FxHashSet;
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::counts::level;
use crate::dice::Dice;
use crate::dreams::{Dreamer, Mark, Origin, Win, Won, LOOK};
use crate::game::buttons;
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

/// Of each thing how much there was to lend, as a `level`, and the frames played since when.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Lent(BTreeMap<Win, (u8, u64)>);

impl Lent {
    pub fn see(&mut self, things: &[Thing], played: u64) {
        for thing in things {
            let (most, since) = self.0.entry((thing.byte, thing.bits)).or_default();
            if level(thing.least) > *most {
                (*most, *since) = (level(thing.least), played);
            }
        }
    }

    /// Since when there was ever as much of these.
    pub fn since(&self, things: &BTreeSet<Win>) -> u64 {
        things.iter().filter_map(|thing| self.0.get(thing)).map(|(_, since)| *since).max().unwrap_or(0)
    }
}

/// What she holds who has these marks. A bit that a win cleared is nothing to hold.
pub(crate) fn things(&(byte, bits, now): &Mark) -> impl Iterator<Item = Thing> {
    (0..8).map(|bit| 1 << bit).filter(move |bit| bits & now & bit != 0).map(move |bit| Thing { byte, bits: bit, least: bit })
}

/// One line that came to a room nobody stood in.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct End {
    pub room: Point,
    /// The fewest things with which its buttons still come there, and as little of each; and what the wins before it left that she needed
    pub took: Vec<Thing>,
    /// With which try of the asking she first came there
    pub at: u64,
}

/// What every one of these dreams took, and the least of it that one did with: what all ways there have in common. What only some took was one way's or luck's.
pub fn takes(dreams: &[Vec<Thing>]) -> Vec<Thing> {
    let least = |of: &Thing| dreams.iter().map(|took| took.iter().filter(|thing| (thing.byte, thing.bits) == (of.byte, of.bits)).map(|thing| thing.least).min()).collect::<Option<Vec<u8>>>()?.into_iter().min();
    let in_all = dreams.first().into_iter().flatten().filter_map(|thing| Some(Thing { least: least(thing)?, ..*thing }));
    in_all.collect::<BTreeSet<_>>().into_iter().collect()
}

pub(crate) struct Lender<'a> {
    pub player: Dreamer<'a>,
    /// Bits whose change is a mark that nobody made yet, in play or here
    news: Vec<u8>,
    rooms: &'a FxHashSet<Point>,
    pub things: &'a [Thing],
    /// Those that left a mark
    lines: Vec<Line>,
    /// How many times a line was gone on with
    pub tries: u64,
    pub ends: Vec<End>,
}

#[derive(Clone)]
pub(crate) struct Line {
    start: Rc<Origin>,
    /// What the numbers left that were moved on before the start
    won: Vec<Thing>,
    /// The line as far as the last of these wins, but without it
    unmoved: Option<Rc<Line>>,
    /// The things, in the order in which it is asked whether they are needed
    held: Vec<Thing>,
    presses: Vec<u16>,
    pub now: Vec<u8>,
    pub now_at: Point,
    /// Where it is sure in which room she is
    pub room: Option<Point>,
}

impl<'a> Lender<'a> {
    /// rooms: where somebody stood. things: all there is to lend, of a supply the most that any save holds.
    pub fn new(player: Dreamer<'a>, news: Vec<u8>, rooms: &'a FxHashSet<Point>, things: &'a [Thing]) -> Self {
        Lender { player, news, rooms, things, lines: Vec::new(), tries: 0, ends: Vec::new() }
    }

    /// Every other time one of the lines that left a mark, if any did.
    pub fn one_to_go_on(&self, dice: &mut Dice) -> Option<Line> {
        let goes_on = !self.lines.is_empty() && dice.below(2) == 1;
        goes_on.then(|| self.lines[dice.below(self.lines.len() as u64) as usize].clone())
    }

    /// A copy of start that holds all the things, led into the room; None: they or other luck led it elsewhere.
    pub fn copy(&mut self, start: &Rc<Origin>, room: Point, dice: &mut Dice) -> Option<Line> {
        let mut held = self.things.to_vec();
        dice.shuffle(&mut held); // took finds the last of them needed first
        let mut line = Line { start: start.clone(), won: Vec::new(), unmoved: None, now: self.lent(start, &held), held, presses: Vec::new(), now_at: start.position, room: Some(room) };
        if start.way_in.is_empty() {
            return Some(line);
        }
        let way_in: Vec<u16> = start.way_in.iter().map(|&press| buttons(press)).collect();
        self.play(&mut line, &way_in, |_, _, _| ());
        line.presses.extend(way_in);
        (line.room == Some(room)).then_some(line)
    }

    /// Begun anew where the line won something with these buttons, all things lent again: what the win itself takes is asked of the win, not of what lies behind it.
    pub fn after(&self, line: &Line, buttons: &[u16], won: &Won, room: Point) -> Line {
        let start = Rc::new(Origin { state: won.now.clone(), position: won.now_at, way_in: Vec::new() });
        let unmoved = Line { presses: [&line.presses, &buttons[..=won.step]].concat(), ..line.clone() };
        let (now, now_at, held) = (self.lent(&start, &line.held), won.now_at, line.held.clone());
        Line { start, won: [&line.won[..], &won.things].concat(), unmoved: Some(Rc::new(unmoved)), held, presses: Vec::new(), now, now_at, room: Some(room) }
    }

    /// Whether no line here left one of these yet. They are no news from now on.
    pub fn is_news(&mut self, things: &[Thing]) -> bool {
        let new = things.iter().any(|thing| self.news[thing.byte] & thing.bits != 0);
        things.iter().for_each(|thing| self.news[thing.byte] &= !thing.bits);
        new
    }

    /// start's state, holding of the things these alone.
    fn lent(&self, start: &Origin, held: &[Thing]) -> Vec<u8> {
        self.player.poked(&start.state, holding(self.things, &self.player.memory_of(&start.state), held))
    }

    /// Goes on with the line, and takes apart what is new. saw: as in play.
    pub fn follow(&mut self, mut line: Line, presses: Vec<u16>, saw: impl FnMut(&Console, &Camera, &[u8])) {
        self.tries += 1;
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
            if let Some(took) = self.took(&line, room, &after) {
                self.ends.push(End { room, took, at: self.tries });
            }
        }
        let marks = self.not_by_itself(marks, &after, &line);
        if self.player.console.shows(&line.now) && marks.iter().any(|&bits| bits != 0) {
            self.news.iter_mut().zip(&marks).for_each(|(news, bits)| *news &= !bits); // a second line to the same is none
            self.lines.push(line);
        }
    }

    /// Goes on with the line; says which rooms it came to. saw is shown each step, and the state after it.
    fn play(&mut self, line: &mut Line, presses: &[u16], mut saw: impl FnMut(&Console, &Camera, &[u8])) -> FxHashSet<Point> {
        let player = &mut self.player;
        let mut camera = Camera::new(player.console, &line.now, line.now_at);
        let mut came = FxHashSet::default();
        player.load(&line.now);
        for &button in presses {
            player.press(button);
            line.now = player.now();
            camera.step(player.console, &line.now);
            line.room = player.whereabouts.place(camera.position, camera.scroll, &player.memory_of(&line.now), &[]).room().filter(|_| camera.sure());
            came.extend(line.room);
            saw(player.console, &camera, &line.now);
        }
        line.now_at = camera.position;
        came
    }

    /// Which of these bits don't become so without a button.
    fn not_by_itself(&mut self, mut marks: Vec<u8>, after: &[u8], line: &Line) -> Vec<u8> {
        if marks.iter().any(|&bits| bits != 0) {
            self.player.load(&self.lent(&line.start, &line.held));
            (0..STEPS + 2 * LOOK).for_each(|_| self.player.press(0));
            let idle = self.player.memory();
            idle.iter().zip(after).zip(&mut marks).for_each(|((idle, after), bits)| *bits &= idle ^ after);
        }
        marks
    }

    /// Delta debugging: the fewest things with which the whole line comes to room, and of what was won before it began what her memory still shows there, unless she comes without the
    /// last win; None: not even with all it had, as looking at it cost it her life.
    fn took(&mut self, line: &Line, room: Point, there: &[u8]) -> Option<Vec<Thing>> {
        let unmoved = line.unmoved.as_ref().map(|unmoved| Line { presses: [&unmoved.presses[..], &line.presses].concat(), ..(**unmoved).clone() });
        if let Some(unmoved) = unmoved.filter(|unmoved| self.comes(unmoved, &unmoved.held, room)) {
            return self.took(&unmoved, room, there);
        }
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
        took.extend(line.won.iter().filter(|won| there[won.byte] & won.bits != 0));
        Some(took)
    }

    /// Whether the line's buttons, she holding of the things only these at its start, come to room and she outlives it.
    fn comes(&mut self, line: &Line, held: &[Thing], room: Point) -> bool {
        let mut again = Line { now: self.lent(&line.start, held), now_at: line.start.position, ..line.clone() };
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

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn there_is_more_to_lend_with_a_new_thing_or_a_higher_level_of_one_and_not_when_a_lost_one_is_back() {
        let ([key, other], ammo) = ([1, 2].map(|bits| Thing { byte: 1, bits, least: bits }), |least| Thing { byte: 2, bits: 255, least });
        let mut lent = Lent::default();
        let seen = [vec![], vec![key], vec![key, ammo(5)], vec![ammo(7)], vec![key, ammo(7)], vec![ammo(8)], vec![ammo(15)], vec![key, other, ammo(6)], vec![ammo(16)], vec![ammo(255)]];
        let since: Vec<u64> = (1..).zip(&seen).map(|(frames, things)| { lent.see(things, frames); lent.since(&[(1, 1), (2, 255)].into()) }).collect();
        assert_eq!(since, [0, 2, 3, 3, 3, 6, 6, 6, 9, 10], "of the other key nobody asked");
    }
}
