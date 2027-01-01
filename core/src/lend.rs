//! Lending: a world of a dream's own. Copies of saves of one room are lent the same things, once, and she plays on from any of them: random buttons, saves in between, kept by
//! the rules of play (archive.rs), in that room and in those nobody stood in. To come into one of those shows nothing yet, for she may only die there: a way counts once she gets on
//! from it to another new one. What it takes, no single dream says: loans.rs reads that from many. Only answers leave this module, never a state.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;

use anyhow::Result;
use rustc_hash::FxHashSet;
use serde::{Deserialize, Serialize};

use crate::archive::{Archive, Save};
use crate::console::Console;
use crate::counts::{level, Hoard};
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

/// A way on from a room nobody stood in to another.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct End {
    /// Where she got on to
    pub room: Point,
    /// After how much of the asking she first came there, in steps of dreams::A_TRY
    pub at: u64,
    /// The rooms she was in until then, one after the other
    pub through: Vec<Point>,
}

/// The saves of a dream
pub(crate) struct OwnWorld {
    room: Point,
    archive: Archive,
    /// Of each save, by its id: the rooms on her way there, one after the other
    ways: Vec<Vec<Point>>,
}

impl OwnWorld {
    /// Begun by all origins that come into the room with what they are lent. Of all else that there is to lend they hold nothing, or nobody could say what getting on took.
    pub fn new(player: &mut Dreamer, learned: &Learned, room: Point, origins: &[Origin], lent: &[Thing]) -> Result<Self> {
        let mut archive = Archive::new(usize::MAX);
        archive.hoard = learned.play.hoard.clone();
        let mut its = OwnWorld { room, archive, ways: Vec::new() };
        for Origin { state, position, way_in } in origins {
            let memory = player.memory_of(state);
            let copy = player.poked(state, holding(&its.archive.hoard, learned.things, &memory, lent));
            let (now, camera) = player.play(&copy, *position, way_in);
            let memory = player.memory_of(&now);
            let place = player.whereabouts.place(camera.position, camera.scroll, &memory, &learned.play.pushed);
            if camera.sure() && place.room() == Some(room) {
                let find = Find { held: its.archive.hoard.held(&memory), length: way_in.len() as u64, position: camera.position, before: None, look: sprite_look(&memory), state: now };
                its.keep(player, place, find, vec![room])?;
            }
        }
        Ok(its)
    }

    pub fn is_empty(&self) -> bool {
        self.archive.is_empty()
    }

    fn keep(&mut self, player: &mut Dreamer, place: Place, find: Find, way: Vec<Point>) -> Result<()> {
        if self.archive.wants(&place, &find.visit()) {
            self.ways.push(way);
            let (id, find) = (Id(self.ways.len() as u64), find.with(|state| player.packer.pack(&state))?);
            self.archive.offer(id, Save::new(Id(0), place, find));
        }
        Ok(())
    }

    /// One try, from any place's foremost save, the likelier the fewer began there, and the rooms by which she got on, if she did: what comes after that is kept no more.
    /// saw: as in play.
    pub fn goes_on(&mut self, player: &mut Dreamer, learned: &Learned, dice: &mut Dice, mut saw: impl FnMut(&Console, &Camera, &[u8])) -> Result<(Segment, Option<Vec<Point>>)> {
        let weighed: Vec<(Id, f64)> = self.archive.foremost().map(|(id, save)| (id, 1.0 / (1 + save.tries) as f64)).collect();
        let mut left = dice.share() * weighed.iter().map(|(_, weight)| weight).sum::<f64>();
        let id = weighed.iter().find(|(_, weight)| { left -= weight; left <= 0.0 }).unwrap_or(&weighed[0]).0;
        let save = self.archive.find(id).expect("a live save").clone();
        let start = play::Start { place: save.place, position: save.position, before: save.before, length: save.visit.length, state: player.packer.unpack(&save.state)?, by: By::Random, way: Vec::new() };
        let mut rooms = vec![save.place.room().expect("she stands in a room")]; // after so many steps, the last that was sure
        let whereabouts = player.whereabouts;
        let mut segment = explore(player.console, whereabouts, &mut player.waits_end, learned.play, &start, dice, |console, camera, now| {
            let here = whereabouts.place(camera.position, camera.scroll, &console.whole_memory(now), &[]).room().filter(|_| camera.sure());
            rooms.push(here.unwrap_or(rooms[rooms.len() - 1]));
            saw(console, camera, now);
        })?;
        player.frames += segment.tried.frames;
        self.archive.tried(id, save.place.room(), segment.tried.frames);
        let before = self.ways[id.0 as usize - 1].clone();
        let way = |steps: usize| one_after_the_other([&before[..], &rooms[..=steps]].concat());
        let got_on = gets_on(&rooms, learned.rooms);
        for (place, finds) in std::mem::take(&mut segment.finds) {
            if place.room().is_some_and(|room| room == self.room || !learned.rooms.contains(&room)) {
                for find in finds {
                    let steps = (find.length - start.length) as usize;
                    if got_on.is_none_or(|until| steps < until) {
                        self.keep(player, place, find, way(steps))?;
                    }
                }
            }
        }
        Ok((segment, got_on.map(way)))
    }
}

/// Where in this row of rooms she first goes from one that nobody stood in to another.
fn gets_on(rooms: &[Point], stood_in: &FxHashSet<Point>) -> Option<usize> {
    rooms.windows(2).position(|two| two[0] != two[1] && two.iter().all(|room| !stood_in.contains(room))).map(|from| from + 1)
}

fn one_after_the_other(mut rooms: Vec<Point>) -> Vec<Point> {
    rooms.dedup();
    rooms
}

/// Leave one of a consumable supply if she has it. Spending from zero can wrap to 255.
fn holding(hoard: &Hoard, things: &[Thing], memory: &[u8], held: &[Thing]) -> BTreeMap<usize, u8> {
    let mut values = BTreeMap::new();
    for thing in things {
        let value = values.entry(thing.byte).or_insert(memory[thing.byte]);
        let supply = thing.is_amount() && hoard.supplies().any(|byte| byte == thing.byte);
        *value = if supply { (*value).min(1) } else { *value & !thing.bits };
    }
    held.iter().for_each(|thing| { values.entry(thing.byte).and_modify(|value| *value = if thing.is_amount() { thing.least } else { *value | thing.bits }); });
    values
}

#[cfg(test)]
mod tests {
    use rustc_hash::FxHashSet;

    use super::*;
    use crate::dreams::tests::{in_the_first_room, up_from_the_first_room, START_AT, TINY};

    #[test]
    fn leaving_out_a_counted_item_removes_even_the_first_one() {
        use crate::counts::{Entry, Kind};

        let hoard = Hoard(vec![Entry { byte: 0, mask: 255, kind: Kind::Item }, Entry { byte: 1, mask: 255, kind: Kind::Proven }]);
        let things = [0, 1].map(|byte| Thing { byte, bits: 255, least: 3 });
        let without_both = |memory: &[u8]| holding(&hoard, &things, memory, &[]);
        assert_eq!(without_both(&[1, 3]), BTreeMap::from([(0, 0), (1, 1)]));
        assert_eq!(without_both(&[3, 0]), BTreeMap::from([(0, 0), (1, 0)]));
    }

    #[test]
    fn there_is_more_to_lend_with_a_new_thing_or_a_higher_level_of_one_and_not_when_a_lost_one_is_back() {
        let ([key, other], ammo) = ([1, 2].map(|bits| Thing { byte: 1, bits, least: bits }), |least| Thing { byte: 2, bits: 255, least });
        let mut lent = Lent::default();
        let seen = [vec![], vec![key], vec![key, ammo(5)], vec![ammo(7)], vec![key, ammo(7)], vec![ammo(8)], vec![ammo(15)], vec![key, other, ammo(6)], vec![ammo(16)], vec![ammo(255)]];
        let since: Vec<u64> = (1..).zip(&seen).map(|(frames, things)| { lent.see(things, frames); lent.since() }).collect();
        assert_eq!(since, [0, 2, 3, 3, 3, 6, 6, 8, 9, 10]);
    }

    #[test]
    fn she_gets_on_only_from_a_new_room_to_another_new_one() {
        let [known, next_door, new, newer] = [0, 1, 2, 3].map(|x| [x, 0]);
        let stood_in = FxHashSet::from_iter([known, next_door]);
        let gets_on = |rooms: &[Point]| gets_on(rooms, &stood_in);
        assert_eq!([&[][..], &[known, next_door], &[known, new, new], &[known, new, known, new]].map(gets_on), [None; 4], "she only came there, or nowhere");
        assert_eq!(gets_on(&[known, new, known, newer, known]), None, "two rooms that both lie beside a known one");
        assert_eq!([&[known, new, new, newer, new][..], &[new, newer], &[known, new, known, newer, new]].map(gets_on), [Some(3), Some(1), Some(4)]);
    }

    #[test]
    fn she_goes_on_from_saves_of_her_own_in_new_rooms_too_and_tells_all_rooms_on_her_way() {
        let (mut console, mut packer, states) = up_from_the_first_room();
        let (never_changed, play, mut dice) = (vec![0; 1 << 16], play::Learned::default(), Dice::new(&[0]));
        let mut player = Dreamer::new(&mut console, &mut packer, &TINY, Vec::new());
        let room = in_the_first_room(&player, &states[0]);
        let learned = Learned { never_changed: &never_changed, lasting: &[], things: &[], rooms: &FxHashSet::from_iter([room]), play: &play };
        let origin = Origin { state: states[0].clone(), position: START_AT, way_in: Vec::new() };
        let mut its = OwnWorld::new(&mut player, &learned, room, &[origin], &[]).unwrap();
        let ways: Vec<Vec<Point>> = (0..400).filter_map(|_| its.goes_on(&mut player, &learned, &mut dice, |_, _, _| ()).unwrap().1).collect();
        assert!(!ways.is_empty() && its.archive.saves().any(|(_, save)| save.place.room() != Some(room)), "{} ways on, {} saves", ways.len(), its.ways.len());
        assert!(ways.iter().all(|way| way[0] == room && way[way.len() - 2] != room && !way[..way.len() - 1].contains(&way[way.len() - 1])), "{ways:?}");
        let beside = |two: &[Point]| (0..2).map(|k| (two[0][k] - two[1][k]).abs()).sum::<i64>() == 1;
        assert!(ways.iter().all(|way| way.windows(2).all(beside)), "{ways:?}");
    }
}
