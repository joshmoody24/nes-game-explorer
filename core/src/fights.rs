//! What dreams won by moving a number on, the crowd has to win for real, one step of the number after the other. Each is one try more on the way to an end; what a
//! step cost in play tells whether she lasts to the last of them, and which supply gives out first.
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

use crate::counts::{Entry, Hoard, Kind};
use crate::dreams::{Pushed, Win};
use crate::goals::surely;
use crate::lend::Thing;
use crate::place::Point;
use crate::roads::To;
use crate::world::{Tried, World};

/// What the steps of a number took so far, in play.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Costs {
    /// The most that were still to go when a try began in its room
    whole: u8,
    steps: u64,
    begun: Begun,
    /// Of each supply, by its byte: gone by the time they were made, less what came back meanwhile
    spent: BTreeMap<u32, i64>,
    /// And the tries that never held any of it
    without: BTreeMap<u32, Begun>,
}

/// Tries, and how many of them made a step
type Begun = [u64; 2];

/// By the room and the number's byte
pub type AllCosts = BTreeMap<(Point, u32), Costs>;

impl Costs {
    pub fn tried(&mut self, hoard: &Hoard, Tried { held, most, landed, .. }: &Tried, step: &Fought) {
        self.whole = self.whole.max(step.to_go);
        self.steps += u64::from(step.made);
        let count = |[tries, made]: &mut Begun| (*tries, *made) = (*tries + 1, *made + u64::from(step.made > 0));
        count(&mut self.begun);
        for k in hoard.of(Kind::Proven) {
            let byte = hoard.0[k].byte;
            if most[k] == 0 {
                count(self.without.entry(byte).or_default());
            }
            if step.made > 0 {
                *self.spent.entry(byte).or_default() += i64::from(held[k]) - i64::from(landed[k]);
            }
        }
    }

    /// Whether who has none of it makes steps at least half as often as who has some: then it gives out for nobody. By rates, for in a long game some make one by luck,
    /// as with the last shot in the air.
    fn is_needless(&self, supply: u32) -> bool {
        self.without.get(&supply).is_some_and(|[tries, made]| *made > 0 && 2 * made * (self.begun[0] - tries) >= (self.begun[1] - made) * tries)
    }

    fn of_a_step(&self, supply: u32) -> f64 {
        let spent = if self.is_needless(supply) { 0 } else { self.spent.get(&supply).copied().unwrap_or(0).max(0) };
        spent as f64 / self.steps.max(1) as f64
    }
}

/// How a try moved a number on
pub struct Fought {
    /// Its byte
    pub number: u32,
    /// What it leaves at its end, once for each step made
    pub won: Vec<To>,
    /// The steps that were before her, and those that she made
    to_go: u8,
    made: u8,
}

/// Of a try from this room, by what she held before it and at the last step she made.
pub fn fought(pushed: &[Pushed], hoard: &Hoard, room: Point, held: &[u8], landed: &[u8]) -> Vec<Fought> {
    pushed.iter().filter(|one| one.room == room).filter_map(|one| {
        let (entry, end) = line(one).filter(|(entry, _)| hoard.0.contains(entry))?;
        let to_go = |held: &[u8]| end.saturating_sub(hoard.much(held, &entry));
        let made = if landed.is_empty() { 0 } else { to_go(held).saturating_sub(to_go(landed)) };
        Some(Fought { number: entry.byte, won: one.wins().map(|thing| To::Won(thing.byte, thing.bits)).collect::<Vec<_>>().repeat(made.into()), to_go: to_go(held), made })
    }).collect()
}

/// A number that is moved on to its end in this room, and what that wins.
#[derive(Clone, Debug)]
pub struct Fight {
    pub win: Win,
    /// By its number in World::rooms
    pub room: u32,
    costs: Costs,
    /// How the hoard tells how far she is with it
    number: Entry,
    end: u8,
}

/// A number's line in the hoard, and where it wins as that line reads it; None: no dream told where.
pub fn line(one: &Pushed) -> Option<(Entry, u8)> {
    let entry = Entry { byte: one.number.byte as u32, mask: 255, kind: if one.number.rises { Kind::Up } else { Kind::Down } };
    one.at.map(|at| (entry, if one.number.rises { at } else { !at }))
}

/// Of the numbers next door to an end, the one thing each leaves that most of its dreams took there. No dream was lent it, and one that began where it was won already
/// doesn't tell of it: so here enough of them do, and not all.
pub fn won_next_door<'a>(world: &'a World, rooms: impl Fn(Point) -> bool, took: &[Vec<Thing>]) -> BTreeMap<Thing, &'a Pushed> {
    let times = |thing: &Thing| took.iter().filter(|took| took.contains(thing)).count();
    let numbers: Vec<&Pushed> = world.pushed.iter().rev().filter(|one| rooms(one.room) && one.at.is_some()).collect();
    // What two of them leave doesn't tell which it was.
    let its_own = |one: &Pushed, thing: &Thing| numbers.iter().filter(|other| other.wins().any(|won| won == *thing)).all(|other| other.number == one.number);
    let most = |one: &Pushed| one.wins().filter(|thing| its_own(one, thing)).max_by_key(|thing| (times(thing), Reverse(*thing))).filter(|thing| surely(times(thing)) >= 1.0);
    numbers.iter().filter_map(|one| Some((most(one)?, *one))).collect()
}

/// To win these things.
pub fn fights(world: &World, takes: &[Thing]) -> Vec<Fight> {
    takes.iter().filter_map(|thing| {
        world.pushed.iter().filter(|one| one.wins().any(|won| won == *thing)).find_map(|one| {
            let (number, end) = line(one).filter(|(number, _)| world.archive.hoard.0.contains(number))?;
            let costs = world.costs.get(&(one.room, number.byte)).cloned().unwrap_or_default();
            Some(Fight { win: (thing.byte, thing.bits), room: *world.rooms.get(&one.room)?, costs, number, end })
        })
    }).collect()
}

impl Fight {
    /// How many steps of it who stands there and holds this has before her. In another room the byte may tell of anything.
    pub fn to_go(&self, room: u32, hoard: &Hoard, held: &[u8]) -> u8 {
        if room == self.room { self.end.saturating_sub(hoard.much(held, &self.number)).max(1) } else { self.whole() }
    }

    pub fn whole(&self) -> u8 {
        if self.costs.whole > 0 { self.costs.whole } else { self.end }
    }
}

/// What gives out before she has done with the fights she has before her, each with its steps, and how much would do: of all supplies the first. By doublings, for a cost
/// is a guess, and no more than the most that anybody holds, by its byte: who has that can but try.
pub fn gives_out(fights: &[(&Fight, u8)], hoard: &Hoard, held: &[u8], most: &BTreeMap<u32, u8>) -> Option<Thing> {
    let lasts_for = |k: usize| {
        let cost = |(fight, steps): &(&Fight, u8)| f64::from(*steps) * fight.costs.of_a_step(hoard.0[k].byte);
        let needs = fights.iter().map(cost).sum::<f64>();
        let enough = (needs.ceil().min(128.0) as u8).next_power_of_two().min(most.get(&hoard.0[k].byte).copied().unwrap_or(0));
        (f64::from(held[k]) < needs && held[k] < enough).then(|| (f64::from(held[k]) / needs, Thing { byte: hoard.0[k].byte as usize, bits: 255, least: enough }))
    };
    hoard.of(Kind::Proven).filter_map(lasts_for).min_by(|(one, _), (other, _)| one.total_cmp(other)).map(|(_, thing)| thing)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::dreams::Move;

    #[test]
    fn a_number_that_falls_has_as_many_steps_as_it_is_above_where_it_wins() {
        let one = Pushed { room: [0, 0], number: Move::down(1), leaves: vec![(0, 1, 1)], signs: Vec::new(), at: Some(2) };
        let hoard = Hoard(vec![line(&one).unwrap().0]);
        let of = |before: u8, landed: u8| {
            let step = fought(std::slice::from_ref(&one), &hoard, [0, 0], &hoard.held(&[0, before]), &hoard.held(&[0, landed])).remove(0);
            (step.to_go, step.made, step.won.len())
        };
        assert_eq!([of(9, 6), of(9, 2), of(3, 0), of(9, 9)], [(7, 3, 3), (7, 7, 7), (1, 1, 1), (7, 0, 0)]);
        assert!(fought(std::slice::from_ref(&one), &hoard, [1, 0], &[0], &[0]).is_empty(), "in another room it tells of something else");
    }
}
