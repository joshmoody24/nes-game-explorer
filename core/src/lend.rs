//! Lending: a world of a dream's own. Copies of saves of one room are lent the same things, once, and she plays on from any of them: random buttons, saves in between, kept by
//! the rules of play (archive.rs), only in that room. A way that comes to a room nobody stood in is played again with fewer and fewer of the things, all else cleared: the fewest
//! that are enough are what it took. Only answers leave this module, never a state.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;

use anyhow::Result;
use serde::{Deserialize, Serialize};

use crate::archive::{Archive, Save};
use crate::console::Console;
use crate::counts::level;
use crate::dice::Dice;
use crate::dreams::{Dreamer, Learned, Mark, Origin, Win};
use crate::lines::Id;
use crate::place::{sprite_look, Camera, Place, Point};
use crate::play::{self, explore, By, Find, Segment};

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

    /// Since when there was ever as much of all.
    pub fn since(&self) -> u64 {
        self.0.values().map(|(_, since)| *since).max().unwrap_or(0)
    }
}

/// What she holds who has these marks. A bit that a win cleared is nothing to hold.
pub(crate) fn things(&(byte, bits, now): &Mark) -> impl Iterator<Item = Thing> {
    (0..8).map(|bit| 1 << bit).filter(move |bit| bits & now & bit != 0).map(move |bit| Thing { byte, bits: bit, least: bit })
}

/// A way to a room nobody stood in.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct End {
    pub room: Point,
    /// The fewest things with which its buttons still come there, and as little of each; of a dream that lent less, what it lent. Dreams of before Dec 31, 2026, 20:00, also name what a number left that was moved on
    pub took: Vec<Thing>,
    /// After how much of the asking she first came there, in steps of dreams::A_TRY
    pub at: u64,
    /// The rooms she was in until then, one after the other; none: dreams of before Dec 31, 2026, don't say
    #[serde(default)]
    pub through: Vec<Point>,
}

/// The saves of a dream
pub(crate) struct OwnWorld {
    room: Point,
    archive: Archive,
    starts: Vec<Start>,
    /// Of each save, by its id: how she came there
    legs: Vec<Leg>,
}

struct Start {
    state: Vec<u8>,
    position: Point,
    /// What she was lent and what she held herself, in the order in which it is asked whether it is needed
    held: Vec<Thing>,
}

enum From {
    Start(usize),
    Save(Id),
}

struct Leg {
    from: From,
    presses: Vec<u8>,
    /// The rooms it was in, one after the other
    through: Vec<Point>,
}

/// From a start to a room nobody stood in
pub(crate) struct Line {
    start: usize,
    presses: Vec<u8>,
    pub room: Point,
    pub through: Vec<Point>,
}

impl OwnWorld {
    /// Begun by all origins that come into the room though they were lent these things.
    pub fn new(player: &mut Dreamer, learned: &Learned, room: Point, origins: &[Origin], lent: &[Thing], dice: &mut Dice) -> Result<Self> {
        let mut archive = Archive::new(usize::MAX);
        archive.hoard = learned.play.hoard.clone();
        let mut its = OwnWorld { room, archive, starts: Vec::new(), legs: Vec::new() };
        for Origin { state, position, way_in } in origins {
            let memory = player.memory_of(state);
            let own = learned.things.iter().filter(|thing| !thing.is_amount() && thing.is_in(memory[thing.byte]) && !lent.contains(thing));
            let mut held: Vec<Thing> = lent.iter().chain(own).copied().collect();
            dice.shuffle(&mut held); // took finds the last of them needed first
            let copy = player.poked(state, holding(learned.things, &memory, &held));
            let (_, now, camera) = player.play(&copy, *position, way_in);
            let memory = player.memory_of(&now);
            let place = player.whereabouts.place(camera.position, camera.scroll, &memory, &learned.play.pushed);
            if camera.sure() && place.room() == Some(room) {
                let find = Find { held: its.archive.hoard.held(&memory), length: way_in.len() as u64, position: camera.position, before: None, look: sprite_look(&memory), state: now };
                its.starts.push(Start { state: state.clone(), position: *position, held });
                its.keep(player, place, find, Leg { from: From::Start(its.starts.len() - 1), presses: way_in.clone(), through: vec![room] })?;
            }
        }
        Ok(its)
    }

    pub fn is_empty(&self) -> bool {
        self.archive.is_empty()
    }

    fn keep(&mut self, player: &mut Dreamer, place: Place, find: Find, leg: Leg) -> Result<()> {
        if self.archive.wants(&place, &find.visit()) {
            self.legs.push(leg);
            let (id, find) = (Id(self.legs.len() as u64), find.with(|state| player.packer.pack(&state))?);
            self.archive.offer(id, Save::new(Id(0), place, find));
        }
        Ok(())
    }

    /// One try, from any place's foremost save, the likelier the fewer began there. Returns the frames it played and the ways to rooms that are new, if she outlives coming there.
    /// saw: as in play.
    pub fn goes_on(&mut self, player: &mut Dreamer, learned: &Learned, is_new: impl Fn(Point) -> bool, dice: &mut Dice, mut saw: impl FnMut(&Console, &Camera, &[u8])) -> Result<(Segment, Vec<Line>)> {
        let weighed: Vec<(Id, f64)> = self.archive.foremost().map(|(id, save)| (id, 1.0 / (1 + save.tries) as f64)).collect();
        let mut left = dice.share() * weighed.iter().map(|(_, weight)| weight).sum::<f64>();
        let id = weighed.iter().find(|(_, weight)| { left -= weight; left <= 0.0 }).unwrap_or(&weighed[0]).0;
        let save = self.archive.find(id).expect("a live save").clone();
        let start = play::Start { place: save.place, position: save.position, before: save.before, length: save.visit.length, state: player.packer.unpack(&save.state)?, by: By::Random, way: Vec::new() };
        let mut rooms = Vec::new(); // after each step
        let whereabouts = player.whereabouts;
        let mut segment = explore(player.console, whereabouts, &mut player.waits_end, learned.play, &start, dice, |console, camera, now| {
            rooms.push(whereabouts.place(camera.position, camera.scroll, &console.whole_memory(now), &[]).room().filter(|_| camera.sure()));
            saw(console, camera, now);
        })?;
        player.frames += segment.tried.frames;
        self.archive.tried(id, Some(self.room), segment.tried.frames);
        let mut lines: Vec<Line> = Vec::new();
        for (place, finds) in std::mem::take(&mut segment.finds) {
            let Some(room) = place.room().filter(|&room| room == self.room || is_new(room)) else { continue };
            for find in finds {
                let steps = (find.length - start.length) as usize;
                let leg = Leg { from: From::Save(id), presses: segment.presses[..steps].to_vec(), through: one_after_the_other(rooms[..steps].iter().copied().flatten()) };
                if room == self.room {
                    self.keep(player, place, find, leg)?;
                } else if lines.iter().all(|line| line.room != room) && player.outlives_coming_to(&find.state) {
                    lines.push(self.line(leg, room));
                }
            }
        }
        Ok((segment, lines))
    }

    fn line(&self, last: Leg, room: Point) -> Line {
        let mut legs = vec![&last];
        let start = loop {
            match legs[legs.len() - 1].from {
                From::Save(id) => legs.push(&self.legs[id.0 as usize - 1]),
                From::Start(start) => break start,
            }
        };
        let of = || legs.iter().rev();
        let through = one_after_the_other(of().flat_map(|leg| leg.through.iter().copied()).take_while(|&one| one != room));
        Line { start, presses: of().flat_map(|leg| leg.presses.iter().copied()).collect(), room, through }
    }

    /// Delta debugging: the fewest things with which the whole line comes to its room; None: not even with all it had.
    pub fn took(&self, player: &mut Dreamer, things: &[Thing], line: &Line) -> Option<Vec<Thing>> {
        let start = &self.starts[line.start];
        let memory = player.memory_of(&start.state);
        let mut comes = |held: &[Thing]| {
            let copy = player.poked(&start.state, holding(things, &memory, held));
            let (rooms, now, _) = player.play(&copy, start.position, &line.presses);
            rooms.contains(&line.room) && player.outlives_coming_to(&now)
        };
        if !comes(&start.held) {
            return None;
        }
        let (mut took, mut rest) = (Vec::new(), start.held.clone());
        // With took and rest it does, always: so the last thing of the shortest beginning of rest that is enough beside took is needed.
        while !comes(&took) {
            rest.truncate(least(rest.len(), |enough| comes(&[&took[..], &rest[..enough]].concat())));
            took.extend(rest.pop());
        }
        for k in (0..took.len()).filter(|&k| took[k].is_amount()).collect::<Vec<_>>() {
            took[k].least = least(took[k].least as usize, |enough| {
                let mut less = took.clone();
                less[k].least = enough as u8;
                comes(&less)
            }) as u8;
        }
        Some(took)
    }
}

fn one_after_the_other(rooms: impl Iterator<Item = Point>) -> Vec<Point> {
    let mut all: Vec<Point> = rooms.collect();
    all.dedup();
    all
}

/// Of one thing only half, by dice which: of an amount, or of the items.
pub(crate) fn halved(things: &[Thing], dice: &mut Dice) -> Vec<Thing> {
    let (amounts, mut items): (Vec<Thing>, Vec<Thing>) = things.iter().partition(|thing| thing.is_amount());
    let which = dice.below(amounts.len() as u64 + u64::from(!items.is_empty())) as usize;
    if which == amounts.len() {
        dice.shuffle(&mut items);
        items.truncate(items.len() / 2);
    }
    let less = amounts.iter().enumerate().map(|(k, amount)| if k == which { Thing { least: amount.least.div_ceil(2), ..*amount } } else { *amount });
    items.into_iter().chain(less.filter(|amount| amount.least > 1)).collect() // one is always left her (holding)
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
    use std::collections::BTreeSet;

    use rustc_hash::FxHashSet;

    use super::*;
    use crate::dreams::tests::{up_from_the_first_room, TINY};

    #[test]
    fn there_is_more_to_lend_with_a_new_thing_or_a_higher_level_of_one_and_not_when_a_lost_one_is_back() {
        let ([key, other], ammo) = ([1, 2].map(|bits| Thing { byte: 1, bits, least: bits }), |least| Thing { byte: 2, bits: 255, least });
        let mut lent = Lent::default();
        let seen = [vec![], vec![key], vec![key, ammo(5)], vec![ammo(7)], vec![key, ammo(7)], vec![ammo(8)], vec![ammo(15)], vec![key, other, ammo(6)], vec![ammo(16)], vec![ammo(255)]];
        let since: Vec<u64> = (1..).zip(&seen).map(|(frames, things)| { lent.see(things, frames); lent.since() }).collect();
        assert_eq!(since, [0, 2, 3, 3, 3, 6, 6, 8, 9, 10]);
    }

    #[test]
    fn half_of_one_amount_or_half_of_the_items_is_taken_away_and_nothing_else() {
        let (items, [ammo, energy]) = ([1, 2, 4, 8].map(|bits| Thing { byte: 1, bits, least: bits }), [(2, 9), (3, 2)].map(|(byte, least)| Thing { byte, bits: 255, least }));
        let mut dice = Dice::new(&[0]);
        let less: BTreeSet<BTreeSet<Thing>> = (0..400).map(|_| halved(&[&items[..], &[ammo, energy]].concat(), &mut dice).into_iter().collect()).collect();
        let pairs = (0..4).flat_map(|k| (k + 1..4).map(move |l| vec![items[k], items[l], ammo, energy]));
        let of_amounts = [[&items[..], &[Thing { least: 5, ..ammo }, energy]].concat(), [&items[..], &[ammo]].concat()];
        assert_eq!(less, pairs.chain(of_amounts).map(BTreeSet::from_iter).collect());
    }

    /// A line is pieced together from tries that began at saves of tries: played in one go from the start it comes to where they came.
    #[test]
    fn she_goes_on_from_saves_of_her_own_and_the_whole_way_plays_again_without_them() {
        let (mut console, mut packer, states) = up_from_the_first_room();
        let (never_changed, rooms, play, mut dice) = (vec![0; 1 << 16], FxHashSet::default(), play::Learned::default(), Dice::new(&[0]));
        let learned = Learned { never_changed: &never_changed, lasting: &[], things: &[], rooms: &rooms, play: &play };
        let mut player = Dreamer::new(&mut console, &mut packer, &TINY, Vec::new());
        let origin = Origin { state: states[0].clone(), position: [0, 240], way_in: Vec::new() };
        let here = Camera::new(player.console, &states[0], [0, 240]);
        let room = TINY.place(here.position, here.scroll, &player.memory_of(&states[0]), &[]).room().unwrap();
        let mut its = OwnWorld::new(&mut player, &learned, room, &[origin], &[], &mut dice).unwrap();
        let lines: Vec<Line> = (0..40).flat_map(|_| its.goes_on(&mut player, &learned, |_| true, &mut dice, |_, _, _| ()).unwrap().1).collect();
        let begun_later = |leg: &Leg| matches!(leg.from, From::Save(id) if matches!(its.legs[id.0 as usize - 1].from, From::Save(_)));
        assert!(!lines.is_empty() && its.legs.iter().any(begun_later), "{} ways out, {} saves", lines.len(), its.legs.len());
        assert!(lines.iter().all(|line| its.took(&mut player, &[], line) == Some(Vec::new())));
    }
}
