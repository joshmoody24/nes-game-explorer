//! What dreams won by moving a number on, the crowd has to win for real, one step of the number after the other. Each is one try more on the way to an end; what a
//! step cost in play tells how much she needs to last to the last of them (goals.rs, Way::needs).
#![forbid(unsafe_code)]
use std::cmp::Reverse;
use std::collections::{BTreeMap, BTreeSet, VecDeque};

use serde::{Deserialize, Serialize};

use crate::archive::Save;
use crate::counts::{Entry, Held, Hoard, Kind};
use crate::dreams::{Pushed, Win, NO_LUCK};
use crate::goals::{supplies, Came, Goal, Way};
use crate::lend::Thing;
use crate::lines::Id;
use crate::place::Point;
use crate::roads::{LastStep, To};
use crate::play::Tried;
use crate::world::World;

const LATEST: usize = 40; // as many as were tried, and nobody yet drew from fewer (FINDINGS, "Presses that hit before")

/// What the steps of a number took so far, in play.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Costs {
    /// By the supply's byte
    pub supplies: BTreeMap<usize, Taken>,
    /// Of the latest tries that teach and made a step, the press each held longest until then
    #[serde(default)]
    pub made_by: VecDeque<u8>,
}

/// What they took of one supply.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Taken {
    /// By the time the steps were made, less what came back meanwhile
    pub gone: i64,
    pub steps: u64,
    /// Tries, and how many of them made a step: of who never held any, and of who did
    // TODO by Jan 7, 2027: nothing asks for it any more. It is still written, or no run could go back to the program before Dec 31, 2026.
    pub tries: [[u64; 2]; 2],
}

/// By the room and how the hoard tells of the number
pub type AllCosts = BTreeMap<(Point, Entry), Costs>;

impl Costs {
    /// Of each supply that a step takes any of, also if who has none makes as many: a step doesn't show whether she lasts to the end
    fn by_a_step(&self) -> BTreeMap<usize, f64> {
        self.supplies.iter().map(|(&byte, taken)| (byte, taken.by_a_step())).filter(|(_, much)| *much > 0.0).collect()
    }

    pub fn tried(&mut self, hoard: &Hoard, Tried { began, most, landed_by, .. }: &Tried, step: &Fought) {
        for k in hoard.of(Kind::Proven) {
            let taken = self.supplies.entry(hoard.0[k].byte).or_default();
            let has_some = most[k] > 0;
            let [tries, came_on] = &mut taken.tries[usize::from(has_some)];
            (*tries, *came_on) = (*tries + 1, *came_on + u64::from(step.made > 0));
            if has_some && step.made > 0 {
                taken.steps += u64::from(step.made);
                taken.gone += i64::from(began[k]) - i64::from(step.landed[k]);
            }
        }
        if let Some(&press) = landed_by.get(&step.number).filter(|_| step.made > 0) {
            self.made_by.truncate(LATEST - 1);
            self.made_by.push_front(press);
        }
    }
}

impl Taken {
    fn by_a_step(&self) -> f64 {
        self.gone.max(0) as f64 / self.steps.max(1) as f64
    }
}

/// How a try moved a number on
pub struct Fought<'a> {
    pub number: Entry,
    pub has_won: bool,
    began: u8,
    end: u8,
    pub to_go: u8,
    /// How many steps she made, as far as it was seen: the last may set it back
    pub made: u8,
    /// What she held at the last of them
    landed: &'a [u8],
}

impl Fought<'_> {
    pub fn steps(&self) -> u8 {
        if self.has_won { self.to_go } else { self.made }
    }

    /// How far she moved it on; None: not at all.
    pub fn moved_to(&self) -> Option<u8> {
        Some(self.began.saturating_add(self.steps()).min(self.end)).filter(|to| *to > self.began)
    }
}

/// Of a try from this room, by what it won, what she held as it began, and at the last step of each number, by its place in the hoard.
pub fn fought<'a>(pushed: &[Pushed], hoard: &Hoard, room: Point, won: &[To], began: &[u8], landed: &'a BTreeMap<usize, Held>) -> Vec<Fought<'a>> {
    numbers(pushed, hoard, room).map(|(k, one, end)| {
        let has_won = one.wins().any(|thing| won.contains(&To::Won(thing.byte, thing.bits)));
        // Who comes to the end wins: if not, the byte told of something else. Where nobody knows what a win leaves, coming there is all there is to see.
        let landed = landed.get(&k).filter(|held| one.leaves.is_empty() || has_won || held[k] < end).map_or(&[][..], |held| held);
        let to_go = to_go(began[k], one.from, end).max(u8::from(has_won));
        let made = if landed.is_empty() { 0 } else { to_go - to_go.min(end.saturating_sub(landed[k])) };
        Fought { number: hoard.0[k], has_won, began: began[k], end, to_go, made, landed }
    }).collect()
}

/// Those of a room that the hoard tells of: where, and at which value there they win.
pub fn numbers<'a>(pushed: &'a [Pushed], hoard: &'a Hoard, room: Point) -> impl Iterator<Item = (usize, &'a Pushed, u8)> {
    pushed.iter().filter(move |one| one.room == room).filter_map(|one| {
        let (entry, end) = line(one)?;
        Some((hoard.0.iter().position(|its| *its == entry)?, one, end))
    })
}

/// How many steps are before who holds so much of a number. None once a win has set it anew: an open door's number runs down like a clock, and that is no step of hers.
pub fn to_go(held: u8, from: Option<u8>, end: u8) -> u8 {
    if from.is_some_and(|from| held < from) { 0 } else { end.saturating_sub(held) }
}

/// Of each number of this room that was moved on often enough and that isn't at its end for who holds this: its place in the hoard, and the presses that did it lately.
pub fn known<'a>(world: &'a World, room: Point, held: &'a [u8]) -> impl Iterator<Item = (usize, &'a VecDeque<u8>)> {
    let hoard = &world.archive.hoard;
    let being_fought = numbers(&world.pushed, hoard, room).filter(|&(k, one, end)| to_go(held[k], one.from, end) > 0);
    let lists = being_fought.filter_map(move |(k, ..)| Some((k, &world.costs.get(&(room, hoard.0[k]))?.made_by)));
    lists.filter(|(_, made_by)| made_by.len() == LATEST)
}

/// A number's line in the hoard, and where it wins as that line reads it; None: no dream told where.
pub fn line(one: &Pushed) -> Option<(Entry, u8)> {
    let entry = Entry { byte: one.number.byte, mask: 255, kind: if one.number.rises { Kind::Up } else { Kind::Down } };
    one.at.map(|at| (entry, if one.number.rises { at } else { !at }))
}

/// Of the numbers in a room whose end enough of these dreams from there took, the one thing left there that they took most often: a game may note the same win now here, now there. No dream
/// was lent it, and one that began where it was won already doesn't tell of it: so not all of them do.
pub fn won_next_door<'a>(world: &'a World, room: Point, dreams: &[Came]) -> BTreeMap<Thing, &'a Pushed> {
    let numbers: Vec<&Pushed> = world.pushed.iter().filter(|one| one.room == room && one.at.is_some()).collect();
    let times = |thing: &Thing| dreams.iter().filter(|came| came.took.contains(thing)).count();
    let most = |one: &Pushed| {
        // What two of them leave doesn't tell which it was.
        let of_others: BTreeSet<Thing> = numbers.iter().filter(|other| other.number != one.number).flat_map(|other| other.wins()).collect();
        let its_own: BTreeSet<Thing> = one.wins().filter(|thing| !of_others.contains(thing)).collect();
        let took_its_end = dreams.iter().filter(|came| came.took.iter().any(|thing| its_own.contains(thing))).count();
        its_own.into_iter().max_by_key(|thing| (times(thing), Reverse(*thing))).filter(|_| took_its_end >= NO_LUCK)
    };
    numbers.iter().filter_map(|&one| Some((most(one)?, one))).collect()
}

/// To move on any number that leaves this.
pub fn fights(world: &World, win: Win) -> Vec<Way> {
    let leave_it = world.pushed.iter().filter(|one| one.wins().any(|won| (won.byte, won.bits) == win));
    leave_it.filter_map(|one| fight(world, to_its_end(world, one)?, Some(win))).collect()
}

/// None: no dream told where it wins, or the hoard doesn't tell of it.
pub fn to_its_end(world: &World, one: &Pushed) -> Option<Goal> {
    let (what, least) = line(one)?;
    world.archive.hoard.0.contains(&what).then_some(Goal::Hold { what, least, only_in: Some(one.room), from: one.from })
}

/// wins: what comes with its end, if that is what it is moved on for. None: nobody stood in its room, or it is no number of one.
pub fn fight(world: &World, moves: Goal, wins: Option<Win>) -> Option<Way> {
    let Goal::Hold { what, least, only_in: Some(room), .. } = moves else { return None };
    let upto = most_often_at_least(first_there(world, room).map(|save| moves.lacks(&world.archive.hoard, save))).unwrap_or(least);
    let mut uses = world.costs.get(&(room, what)).map(Costs::by_a_step).unwrap_or_default();
    // Of anything else roads don't tell what lacking it costs; and who has moved the number on isn't poorer.
    uses.retain(|&byte, _| byte != what.byte && supplies(world).contains(&(byte, 255)));
    // Some are back at the beginning by the time they win.
    Some(Way { last: LastStep { wins, upto: upto.max(1), ..LastStep::to(*world.rooms.get(&room)?, Some(To::Step(what))) }, moves: Some(moves), uses, took: Vec::new() })
}

/// The first save of each line in this room.
fn first_there(world: &World, room: Point) -> impl Iterator<Item = &Save> {
    let is_first = |id: Id, save: &Save| save.came_in.as_ref().map_or(save.parent == Id(0), |entrance| entrance.by == id);
    world.archive.saves().filter(move |(id, save)| save.place.room() == Some(room) && is_first(*id, save)).map(|(_, save)| save)
}

/// The highest that is no rarer than they are in the middle: a freak reading isn't believed.
fn most_often_at_least(readings: impl Iterator<Item = u8>) -> Option<u8> {
    let mut times: BTreeMap<u8, usize> = BTreeMap::new();
    readings.for_each(|reading| *times.entry(reading).or_default() += 1);
    let all: usize = times.values().sum();
    times.iter().rev().find(|(_, count)| **count * times.len() >= all).map(|(reading, _)| *reading)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::dreams::Move;

    #[test]
    fn each_number_of_a_room_has_as_many_steps_as_it_is_away_from_where_it_wins() {
        let one = Pushed { room: [0, 0], number: Move::down(1), leaves: vec![(0, 1, 1)], signs: Vec::new(), at: Some(2), from: None };
        let other = Pushed { number: Move { byte: 0, rises: true }, ..one.clone() };
        let hoard = Hoard([&one, &other].map(|one| line(one).unwrap().0).to_vec());
        let pushed = [one, other];
        let of = |won: &[To], before: [u8; 2], landed: &[(usize, [u8; 2])]| {
            let landed = landed.iter().map(|(k, memory)| (*k, hoard.held(memory))).collect();
            fought(&pushed, &hoard, [0, 0], won, &hoard.held(&before), &landed).iter().map(|step| step.made).collect::<Vec<_>>()
        };
        let won = [To::Won(0, 1)];
        assert_eq!([of(&[], [0, 9], &[(0, [0, 6])]), of(&won, [0, 3], &[(0, [0, 0])]), of(&[], [0, 3], &[(0, [0, 0])])], [[3, 0], [1, 0], [0, 0]]);
        assert_eq!(of(&won, [0, 9], &[(1, [2, 9]), (0, [0, 2])]), [7, 2], "the one was back at its beginning when the other fell");
        assert!(fought(&pushed, &hoard, [1, 0], &[], &[0, 0], &BTreeMap::new()).is_empty(), "in another room it tells of something else");
        let unsure = [Pushed { leaves: Vec::new(), ..pushed[0].clone() }];
        let landed = BTreeMap::from([(0, hoard.held(&[0, 1]))]);
        assert_eq!([&pushed[..1], &unsure].map(|pushed| fought(pushed, &hoard, [0, 0], &[], &hoard.held(&[0, 3]), &landed)[0].made), [0, 1], "nobody knows what tells who won");
    }

    /// The fifth hit opens a door and sets its number to 80, which then runs down to 1 whatever she does: 40 steps that took no missile.
    #[test]
    fn what_a_number_does_once_a_win_set_it_anew_is_no_step() {
        let door = Pushed { room: [0, 0], number: Move::down(0), leaves: vec![(1, 1, 1)], signs: Vec::new(), at: Some(0), from: Some(!42) };
        let hoard = Hoard(vec![line(&door).unwrap().0]);
        let made = |door: &Pushed, from: u8, to: u8| fought(std::slice::from_ref(door), &hoard, [0, 0], &[], &hoard.held(&[from, 0]), &BTreeMap::from([(0, hoard.held(&[to, 0]))]))[0].made;
        assert_eq!([(5, 4), (5, 1), (80, 40), (43, 1)].map(|(from, to)| made(&door, from, to)), [1, 4, 0, 0]);
        assert_eq!(made(&Pushed { from: None, ..door }, 80, 40), 40, "which dreams of before Dec 31, 2026, don't tell");
    }

    #[test]
    fn a_freak_reading_does_not_change_how_many_steps_there_are() {
        let whole = |readings: &[(u8, usize)]| most_often_at_least(readings.iter().flat_map(|&(reading, times)| std::iter::repeat_n(reading, times)));
        assert_eq!([whole(&[]), whole(&[(9, 1000), (255, 1)]), whole(&[(0, 40), (3, 60), (8, 90), (255, 2)])], [None, Some(9), Some(8)]);
    }

    #[test]
    fn steps_from_before_a_supply_was_one_say_nothing_of_what_a_step_takes_of_it() {
        let number = Entry { byte: 0, mask: 255, kind: Kind::Up };
        let supply = Entry { byte: 1, mask: 255, kind: Kind::Proven };
        let mut costs = Costs::default();
        let mut made = |hoard: Vec<Entry>, times| (0..times).for_each(|_| {
            let tried = Tried { began: vec![0, 9], most: vec![1, 9], ..Tried::default() };
            costs.tried(&Hoard(hoard.clone()), &tried, &Fought { number, has_won: false, began: 0, end: 9, to_go: 9, made: 1, landed: &[1, 6] });
        });
        made(vec![number], 90);
        made(vec![number, supply], 10);
        assert_eq!(costs.supplies[&1].by_a_step(), 3.0);
        let mut tried = |began, most, made, landed: &[u8]| {
            let tried = Tried { began, most, ..Tried::default() };
            costs.tried(&Hoard(vec![number, supply]), &tried, &Fought { number, has_won: false, began: 0, end: 9, to_go: 9, made, landed });
        };
        tried(vec![0, 9], vec![0, 9], 0, &[]);
        tried(vec![0, 0], vec![1, 0], 1, &[1, 0]);
        assert_eq!(costs.supplies[&1], Taken { gone: 30, steps: 10, tries: [[1, 1], [11, 10]] }, "only a step made with some of it takes any");
    }

    #[test]
    fn presses_are_known_once_enough_tries_made_a_step_by_them_and_only_the_latest() {
        let mut world = World::new(vec![0; 2], &[], 9);
        let leaves = |byte| Pushed { room: [0, 0], number: Move::down(byte), leaves: vec![(9, 1, 1)], signs: Vec::new(), at: Some(0), from: None };
        world.pushed = vec![leaves(0), leaves(1)];
        let [one, other] = [0, 1].map(|k| line(&world.pushed[k]).unwrap().0);
        world.archive.rehoard(Hoard(vec![one, other]), Vec::new());
        let mut tried = |room, number: Entry, press: Option<u8>, made: u8, times| {
            let k = usize::from(number == other);
            let landed = BTreeMap::from([(k, [0, 1].map(|its| 9 + if its == k { made } else { 0 }).to_vec())]);
            let tried = Tried { came: vec![room], held: vec![9; 2], began: vec![9; 2], most: vec![9; 2], landed, landed_by: press.map(|press| (number, press)).into_iter().collect(), ..Tried::default() };
            (0..times).for_each(|_| { world.tried(tried.clone()); });
            known(&world, [0, 0], &[9; 2]).map(|(_, made_by)| made_by.iter().copied().collect::<Vec<_>>()).collect::<Vec<_>>()
        };
        assert!(tried([0, 0], one, Some(3), 1, LATEST - 1).is_empty());
        assert!(tried([0, 0], one, None, 1, 9).is_empty(), "who teaches nothing made these");
        assert!(tried([0, 0], one, Some(5), 0, 9).is_empty(), "no step was made");
        assert!(tried([1, 0], one, Some(5), 1, LATEST).is_empty(), "in another room it tells of something else");
        assert_eq!(tried([0, 0], one, Some(3), 1, 1), [[3; LATEST]]);
        assert_eq!(tried([0, 0], one, Some(4), 1, 1)[0].iter().filter(|press| **press == 3).count(), LATEST - 1);
        assert_eq!(tried([0, 0], one, Some(4), 1, LATEST - 1), [[4; LATEST]]);
        assert_eq!(tried([0, 0], other, Some(6), 1, LATEST), [[4; LATEST], [6; LATEST]]);
        assert_eq!(known(&world, [0, 0], &[255, 254]).map(|(k, _)| k).collect::<Vec<_>>(), [1], "the first is at its end");
    }
}
