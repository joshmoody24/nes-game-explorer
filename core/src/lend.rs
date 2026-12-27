//! Lending: what would she do here if she held all that some save holds? A try in a throwaway copy is lent it. Where a try leaves a mark that play never
//! made, others go on from there. A line that comes so to a room nobody stood in is played again with fewer and fewer of the things, all else cleared:
//! the fewest that are enough are what it took. Other buttons might do with less: where things are doubted, each is left out by turns. Only answers leave this module, never a state.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;

use rustc_hash::FxHashSet;
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::dice::Dice;
use crate::dreams::{Asked, Known, Mark, Player, Origin, LOOK};
use crate::place::{Camera, Point};
use crate::play::{Rules, FRAMES_PER_STEP};

const LOOKED: u32 = 16; // tries of a look
pub(crate) const STEPS: u32 = 350; // of 24 ways behind Metroid's statues once they were lent, 21 took more than the 200 steps of dreams.rs
/// The frames of a look that leaves nothing
pub const A_LOOK: u64 = (LOOKED * STEPS * FRAMES_PER_STEP) as u64;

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

    /// As much of it as this memory has
    fn of(self, memory: &[u8]) -> Thing {
        Thing { least: if self.is_amount() { memory[self.byte] } else { self.bits }, ..self }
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
    /// The doubted thing it had to do without
    pub without: Option<Thing>,
}

/// One room where things were lent once.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Lending {
    pub room: Point,
    /// A few tries, to see whether anything new is left at all
    pub looked: bool,
    /// The things of which one or none was left out, by turns
    pub doubted: Vec<Thing>,
    /// Marks that play never made
    pub left: Vec<Mark>,
    /// Each room once
    pub ends: Vec<End>,
    pub frames: u64,
    pub seed: i64,
}

/// What most of these dreams took, and the least of it that one did with. Most, for a door may already stand open for one save.
pub fn takes(dreams: &[Vec<Thing>]) -> Vec<Thing> {
    let mut least: BTreeMap<(usize, u8), Vec<u8>> = BTreeMap::new();
    dreams.iter().flatten().for_each(|thing| least.entry((thing.byte, thing.bits)).or_default().push(thing.least));
    let most = least.into_iter().filter(|(_, amounts)| 2 * amounts.len() > dreams.len());
    most.map(|((byte, bits), amounts)| Thing { byte, bits, least: amounts.into_iter().min().unwrap_or(0) }).collect()
}

/// rooms: where somebody stood. things: all there is to lend, of a supply the most that any save holds. doubted: those of them to leave out by turns. looks: only that,
/// else until the frames are spent.
#[allow(clippy::too_many_arguments)]
pub fn lend(console: &mut Console, rules: &Rules, known: &Known, rooms: &FxHashSet<Point>, things: &[Thing], doubted: &[Thing], asked: &Asked, looks: bool, frames: u64, seed: i64) -> Lending {
    let player = Player::new(console, rules, known.never_changed(), STEPS, frames);
    let mut lender = Lender::new(player, known, rooms, things, doubted);
    let mut dice = Dice::new(&[seed, asked.room[0], asked.room[1]]);
    for _ in 0..if looks { LOOKED } else { u32::MAX } {
        if lender.dream(&asked.origins, &mut dice).is_none() {
            break;
        }
    }
    let Lender { player, left, ends, .. } = lender;
    Lending { room: asked.room, looked: looks, doubted: doubted.to_vec(), left, ends, frames: player.frames, seed }
}

pub(crate) struct Lender<'a> {
    pub player: Player<'a>,
    /// Bits whose change is a mark that nobody made yet, in play or here
    news: Vec<u8>,
    rooms: &'a FxHashSet<Point>,
    pub things: &'a [Thing],
    doubted: &'a [Thing],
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
    without: Option<Thing>,
    presses: Vec<u16>,
    pub now: Vec<u8>,
    pub now_at: Point,
    /// Where it is sure in which room she is
    room: Option<Point>,
}

impl<'a> Lender<'a> {
    pub fn new(player: Player<'a>, known: &Known, rooms: &'a FxHashSet<Point>, things: &'a [Thing], doubted: &'a [Thing]) -> Self {
        Lender { player, news: known.never_changed(), rooms, things, doubted, lines: Vec::new(), left: Vec::new(), ends: Vec::new() }
    }

    /// None, here and below: the frames are spent.
    fn dream(&mut self, origins: &'a [Origin], dice: &mut Dice) -> Option<()> {
        let line = self.one_to_go_on(dice).unwrap_or_else(|| self.lent(&origins[dice.below(origins.len() as u64) as usize], dice));
        let presses = self.player.any_buttons(STEPS, dice);
        self.follow(line, presses, |_, _, _| ())
    }

    /// Every other time one of the lines that left a mark, if any did.
    pub fn one_to_go_on(&self, dice: &mut Dice) -> Option<Line<'a>> {
        let goes_on = !self.lines.is_empty() && dice.below(2) == 1;
        goes_on.then(|| self.lines[dice.below(self.lines.len() as u64) as usize].clone())
    }

    /// Goes on with the line, and takes apart what is new. saw: as in play.
    pub fn follow(&mut self, mut line: Line<'a>, presses: Vec<u16>, saw: impl FnMut(&Console, &Camera, &[u8])) -> Option<()> {
        let before = self.player.memory_of(&line.now);
        let came = self.play(&mut line, &presses, saw)?;
        line.presses.extend(presses);
        let new: Vec<Point> = came.into_iter().filter(|room| !self.rooms.contains(room) && self.ends.iter().all(|end| end.room != *room)).collect();
        let after = self.player.memory();
        let marks: Vec<u8> = before.iter().zip(&after).zip(&self.news).map(|((was, is), news)| (was ^ is) & news).collect();
        if new.is_empty() && marks.iter().all(|&bits| bits == 0) {
            return Some(());
        }
        let Some(marks) = self.outlived(marks, &after)? else { return Some(()) };
        for room in new {
            if let Some(took) = self.took(&line, room)? {
                self.ends.push(End { room, took, without: line.without });
            }
        }
        let marks = self.not_by_itself(marks, &after, &line)?;
        if marks.iter().any(|&bits| bits != 0) {
            self.news.iter_mut().zip(&marks).for_each(|(news, bits)| *news &= !bits); // a second line to the same is none
            self.left.extend(marks.iter().enumerate().filter(|(_, &bits)| bits != 0).map(|(byte, &bits)| (byte, bits, after[byte] & bits)));
            self.lines.push(line);
        }
        Some(())
    }

    /// Where things are doubted each copy is lent all, or all but one of these, at equal odds.
    fn lent(&self, start: &'a Origin, dice: &mut Dice) -> Line<'a> {
        let memory = self.player.memory_of(&start.state);
        let without = self.doubted.get(dice.below(self.doubted.len() as u64 + 1) as usize).copied();
        let all_but_one = || self.things.iter().filter(|&&thing| without != Some(thing)).map(|&thing| if thing.is_in(memory[thing.byte]) { thing.of(&memory) } else { thing }).collect();
        let mut held: Vec<Thing> = if self.doubted.is_empty() { loan(self.things, &memory, dice) } else { all_but_one() };
        dice.shuffle(&mut held);
        Line { without, ..self.holds(start, held) }
    }

    /// A copy that holds of the things these alone. took finds the last of held needed first.
    pub fn holds(&self, start: &'a Origin, held: Vec<Thing>) -> Line<'a> {
        let now = self.player.poked(&start.state, holding(self.things, &self.player.memory_of(&start.state), &held));
        Line { start, held, without: None, presses: Vec::new(), now, now_at: start.position, room: None }
    }

    /// The line after its start's way in; None in Some: other things or other luck led it elsewhere.
    pub fn led_in(&mut self, mut line: Line<'a>, room: Point) -> Option<Option<Line<'a>>> {
        let way_in = &line.start.way_in;
        if way_in.is_empty() {
            return Some(Some(line));
        }
        self.play(&mut line, way_in, |_, _, _| ())?;
        line.presses.extend(way_in);
        Some((line.room == Some(room)).then_some(line))
    }

    /// Goes on with the line; says which rooms it came to. saw is shown each step, and the state after it.
    fn play(&mut self, line: &mut Line, presses: &[u16], mut saw: impl FnMut(&Console, &Camera, &[u8])) -> Option<FxHashSet<Point>> {
        let player = &mut self.player;
        player.pays(presses.len() as u32)?;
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
        Some(came)
    }

    /// Which of these bits stay as they are after for some 10 s of any buttons; None: she doesn't outlive that.
    fn outlived(&mut self, mut marks: Vec<u8>, after: &[u8]) -> Option<Option<Vec<u8>>> {
        let (player, dice) = (&mut self.player, &mut Dice::new(&[0]));
        player.pays(2 * LOOK + player.rules.patience.frozen_steps)?;
        for _ in 0..2 {
            player.press_any(LOOK, dice);
            player.memory().iter().zip(after).zip(&mut marks).for_each(|((now, then), bits)| *bits &= !(now ^ then));
        }
        Some((!player.over()).then_some(marks))
    }

    /// Which of these bits don't become so without a button.
    fn not_by_itself(&mut self, mut marks: Vec<u8>, after: &[u8], line: &Line) -> Option<Vec<u8>> {
        if marks.iter().all(|&bits| bits == 0) {
            return Some(marks);
        }
        let start = self.player.poked(&line.start.state, holding(self.things, &self.player.memory_of(&line.start.state), &line.held));
        self.player.pays(STEPS + 2 * LOOK)?;
        self.player.load(&start);
        (0..STEPS + 2 * LOOK).for_each(|_| self.player.press(0));
        let idle = self.player.memory();
        idle.iter().zip(after).zip(&mut marks).for_each(|((idle, after), bits)| *bits &= idle ^ after);
        Some(marks)
    }

    /// The fewest things with which the whole line comes to room. None in Some: not even with all it had, as looking at it cost it her life.
    fn took(&mut self, line: &Line, room: Point) -> Option<Option<Vec<Thing>>> {
        if !self.comes(line, &line.held, room)? {
            return Some(None);
        }
        let (mut took, mut rest) = (Vec::new(), line.held.clone());
        // With took and rest it does, always: so the last thing of the shortest beginning of rest that is enough beside took is needed.
        while !self.comes(line, &took, room)? {
            let enough = self.least(rest.len(), |lender, enough| lender.comes(line, &[&took[..], &rest[..enough]].concat(), room))?;
            rest.truncate(enough);
            took.extend(rest.pop());
        }
        for k in (0..took.len()).filter(|&k| took[k].is_amount()).collect::<Vec<_>>() {
            let enough = self.least(took[k].least as usize, |lender, enough| {
                let mut less = took.clone();
                less[k].least = enough as u8;
                lender.comes(line, &less, room)
            })?;
            took[k].least = enough as u8;
        }
        Some(Some(took))
    }

    /// By halves: how much is enough, where works is known to be and none not to.
    fn least(&mut self, mut works: usize, mut is_enough: impl FnMut(&mut Self, usize) -> Option<bool>) -> Option<usize> {
        let mut fails = 0;
        while works - fails > 1 {
            let half = fails + (works - fails) / 2;
            *if is_enough(self, half)? { &mut works } else { &mut fails } = half;
        }
        Some(works)
    }

    /// Whether the line's buttons, she holding of the things only these at its start, come to room and she outlives it.
    fn comes(&mut self, line: &Line, held: &[Thing], room: Point) -> Option<bool> {
        let now = self.player.poked(&line.start.state, holding(self.things, &self.player.memory_of(&line.start.state), held));
        let mut again = Line { now, now_at: line.start.position, ..line.clone() };
        let came = self.play(&mut again, &line.presses, |_, _, _| ())?.contains(&room);
        Some(came && self.outlived(Vec::new(), &[])?.is_some())
    }
}

/// What a copy with this memory holds once things are lent: every other copy all there is, the rest a random half of it, as one loan may shut what another opens.
pub(crate) fn loan(things: &[Thing], memory: &[u8], dice: &mut Dice) -> Vec<Thing> {
    let all = dice.below(2) == 1;
    things.iter().filter_map(|&thing| {
        let own = thing.of(memory);
        if thing.is_in(memory[thing.byte]) { Some(own) } else if all || dice.below(2) == 1 { Some(thing) } else { (thing.is_amount() && own.least > 1).then_some(own) }
    }).collect()
}

/// Her memory, holding of the things these alone. Of an amount one is left, never 0: a shot from none left makes 255.
pub(crate) fn holding(things: &[Thing], memory: &[u8], held: &[Thing]) -> BTreeMap<usize, u8> {
    let mut values = BTreeMap::new();
    for thing in things {
        let value = values.entry(thing.byte).or_insert(memory[thing.byte]);
        *value = if thing.is_amount() { (*value).min(1) } else { *value & !thing.bits };
    }
    held.iter().for_each(|thing| { values.entry(thing.byte).and_modify(|value| *value = if thing.is_amount() { thing.least } else { *value | thing.bits }); });
    values
}
