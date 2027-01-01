//! Which of the bytes that are spent are supplies worth holding, asked by trying them at the moments they fall. Just before a shot one button takes some
//! of the ammunition and nothing else does; just before a hit, play with little energy sees less than the same play with much. Junk says neither.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};
use std::sync::Arc;

use anyhow::Result;
use rustc_hash::{FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};

use crate::console::{Console, SWITCHES, TURBO};
use crate::dice::Dice;
use crate::game::{buttons, PRESSES};
use crate::lines::Id;
use crate::listening::listens;
use crate::place::{Camera, Point};
use crate::play::{even_odds, FRAMES_PER_STEP};
use crate::player::Whereabouts;
use crate::pool::{Player, Pool};
use crate::world::World;

/// COUNT ONLY: byte, held, least, most, spends, less_is, both listen, at the end with least, with most
pub static LOG: std::sync::Mutex<Vec<(usize, u8, u8, u8, bool, i64, [bool; 2], u8, u8)>> = std::sync::Mutex::new(Vec::new());

const PAIRS: usize = 20_000; // live saves compared with the live save they came from, to find falls
const TRIES: usize = 600; // tries at even odds from any live save, to find more
const TRY_STEPS: usize = 50;
const MOMENTS: usize = 12; // of a byte asked, from each of the two
const AFTER: usize = 50; // steps played on from a moment

// What an answer says, as log odds of a supply against junk in thousandths, from the shares measured on Metroid, Zelda and SMB (FINDINGS Dec 22).
const SPENDS_IT: i64 = 1003;
const DOES_NOT: i64 = -1902;
const LESS_IS_WORSE: i64 = 1833;
const LESS_IS_BETTER: i64 = -1386;
const LESS_IS_THE_SAME: i64 = -560;
const SURE: i64 = 6908; // ln 1000
const MOST: i64 = 3 * SURE; // what a byte's past counts at most, so that it can change its mind

const QUESTIONS: usize = SWITCHES.len() + 1; // each switch: does it alone spend it? And: does play go worse with less of it?
type Odds = [i64; QUESTIONS];
/// Of each room with two savers or more, the number that most of them have, where there is one.
type ByRoom = Vec<(Point, Option<u8>)>;

/// What was answered so far about each byte.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Evidence(BTreeMap<usize, Judged>);

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
struct Judged {
    odds: Odds,
    /// Saves the run had made by then; 0 in files of when a shot's own place counted as spent, so that they ask anew.
    #[serde(default)]
    asked_at: u64,
    /// Where savers held this and that alike, what most held the last time they agreed
    #[serde(default)]
    by_room: ByRoom,
    /// Rooms differ and most had the same the time before: it says where she is, not what she has.
    #[serde(default)]
    is_where: bool,
}

impl Evidence {
    /// Those not asked since the run has made twice the saves; and with them those nobody saw fall when they were asked, for the same tries look for all.
    pub fn due(&self, bytes: &BTreeSet<usize>, made: u64) -> Vec<usize> {
        let those = |is_due: &dyn Fn(&Judged) -> bool| -> Vec<usize> { bytes.iter().copied().filter(|byte| self.0.get(byte).is_none_or(is_due)).collect() };
        let is_old = |judged: &Judged| made >= 2 * judged.asked_at;
        if those(&is_old).is_empty() { Vec::new() } else { those(&|judged| is_old(judged) || judged.odds == [0; QUESTIONS]) }
    }

    pub fn add(&mut self, byte: usize, answers: &[Odds], by_room: ByRoom, made: u64) {
        let judged = self.0.entry(byte).or_insert(Judged { odds: [0; QUESTIONS], asked_at: 0, by_room: Vec::new(), is_where: false });
        judged.odds = std::array::from_fn(|k| (judged.odds[k] + answers.iter().map(|odds| odds[k]).sum::<i64>()).clamp(-MOST, MOST));
        // Else most savers are the same as then; how long ago that was, a file that asks anew doesn't say.
        if judged.by_room.is_empty() || judged.asked_at > 0 && made >= 2 * judged.asked_at {
            let before: FxHashMap<Point, Option<u8>> = std::mem::take(&mut judged.by_room).into_iter().collect();
            let same: Vec<bool> = by_room.iter().filter_map(|(room, number)| Some(number.is_some() && before.get(room)? == number)).collect();
            judged.by_room = by_room.into_iter().map(|(room, number)| (room, number.or(before.get(&room).copied().flatten()))).collect();
            judged.is_where = 2 * same.iter().filter(|same| **same).count() > same.len() && rooms_differ(&judged.by_room);
        }
        judged.asked_at = made;
    }

    pub fn strike(&mut self, bytes: &[usize]) {
        bytes.iter().for_each(|byte| { self.0.remove(byte); });
    }

    pub fn told(&self, byte: usize) -> String {
        self.0.get(&byte).map_or("never asked".into(), |judged| format!("{:?} asked_at {} is_where {}", judged.odds, judged.asked_at, judged.is_where))
    }

    /// One question is sure of it, and it doesn't say where she is.
    pub fn proven(&self) -> BTreeSet<usize> {
        self.ask_again().into_iter().filter(|&byte| !self.says_where(byte)).collect()
    }

    /// Who says where she is may yet turn out a supply.
    pub fn ask_again(&self) -> BTreeSet<usize> {
        self.0.iter().filter(|(_, judged)| judged.is_where || judged.odds.iter().any(|&odds| odds >= SURE)).map(|(&byte, _)| byte).collect()
    }

    pub fn says_where(&self, byte: usize) -> bool {
        self.0.get(&byte).is_some_and(|judged| judged.is_where)
    }
}

/// Just before a byte fell.
#[derive(Clone)]
struct Moment {
    state: Vec<u8>,
    /// What was pressed from there on
    presses: Vec<u8>,
    held: u8,
}

fn percentile_99(mut values: Vec<u8>) -> u8 {
    values.sort_unstable();
    values.get((values.len() * 99 / 100).min(values.len().saturating_sub(1))).copied().unwrap_or(0)
}

/// Asks about bytes from the saves of today: for each the answers, and by_room.
pub fn ask(pool: &Pool, whereabouts: Whereabouts, world: &World, bytes: &[usize], dice: &mut Dice) -> Result<Vec<(usize, Vec<Odds>, ByRoom)>> {
    if bytes.is_empty() {
        return Ok(Vec::new());
    }
    let bytes: Arc<Vec<usize>> = Arc::new(bytes.to_vec());
    let archive = &world.archive;
    let mut live: Vec<(Id, Id)> = archive.saves().map(|(id, save)| (id, save.parent)).collect();
    let state = |id: Id| world.save(id).map(|save| save.state.clone());
    let starts = (0..TRIES).map(|_| Ok((state(live[dice.below(live.len() as u64) as usize].0)?, dice.throw() as i64))).collect::<Result<Vec<_>>>()?;
    dice.shuffle(&mut live);
    let pairs: Vec<(Id, Id)> = live.into_iter().filter(|(_, parent)| archive.find(*parent).is_some()).take(PAIRS).collect();

    let listed = bytes.clone();
    let states = pairs.iter().map(|&(id, parent)| Ok([state(parent)?, state(id)?])).collect::<Result<Vec<_>>>()?;
    let amounts = pool.map(states, move |player, [parent, id]| {
        let mut of = |state| -> Result<Vec<u8>> {
            let state = player.packer.unpack(state)?;
            Ok(listed.iter().map(|&byte| player.console.byte(&state, byte)).collect())
        };
        Ok((of(parent)?, of(id)?))
    })?;
    let rooms = pairs.iter().map(|&(id, _)| Ok(world.save(id)?.place.room())).collect::<Result<Vec<Option<Point>>>>()?;
    let rooms_hold = |k: usize| by_room(rooms.iter().zip(&amounts).filter_map(|(room, (_, now))| Some(((*room)?, now[k]))));
    let fell = |k: usize| amounts.iter().zip(&pairs).filter(move |((before, now), _)| now[k] < before[k]).map(|(_, pair)| *pair).take(MOMENTS);
    let replayed: Vec<(Id, Id)> = (0..bytes.len()).flat_map(fell).collect::<BTreeSet<_>>().into_iter().collect();

    let listed = bytes.clone();
    let ways = replayed.iter().map(|&(id, parent)| Ok((state(parent)?, world.lines.leg(id)?.presses.clone()))).collect::<Result<Vec<_>>>()?;
    let replays = pool.map(ways, move |player, (parent, pressed)| {
        let state = player.packer.unpack(parent)?;
        falls(&mut player.console, &listed, state, pressed)
    })?;
    let replays: FxHashMap<(Id, Id), Vec<Option<Moment>>> = replayed.into_iter().zip(replays).collect();
    let listed = bytes.clone();
    let tries = pool.map(starts, move |player, (state, seed)| {
        let state = player.packer.unpack(state)?;
        falls(&mut player.console, &listed, state, &even_odds(&mut Dice::new(&[*seed]), TRY_STEPS))
    })?;

    let questions: Vec<(usize, u8, u8, Moment, i64)> = (0..bytes.len()).flat_map(|k| {
        let amounts: Vec<u8> = amounts.iter().flat_map(|(before, now)| [before[k], now[k]]).collect();
        let (least, most) = (amounts.iter().min().copied().unwrap_or(0), percentile_99(amounts));
        let moments = fell(k).filter_map(|pair| replays[&pair][k].clone()).chain(tries.iter().filter_map(|falls| falls[k].clone()).take(MOMENTS));
        moments.enumerate().map(|(seed, moment)| (k, least, most, moment, seed as i64)).collect::<Vec<_>>()
    }).collect();
    let of: Vec<usize> = questions.iter().map(|(k, ..)| *k).collect();
    let listed = bytes.clone();
    let answers = pool.map(questions, move |player, (k, least, most, moment, seed)| answer(player, &whereabouts, listed[*k], (*least, *most), moment, *seed))?;
    Ok(bytes.iter().enumerate().map(|(k, &byte)| (byte, of.iter().zip(&answers).filter(|(of, _)| **of == k).map(|(_, odds)| *odds).collect(), rooms_hold(k))).collect())
}

fn by_room(held: impl Iterator<Item = (Point, u8)>) -> ByRoom {
    let mut rooms: BTreeMap<Point, Vec<u8>> = BTreeMap::new();
    held.for_each(|(room, number)| rooms.entry(room).or_default().push(number));
    rooms.into_iter().filter(|(_, numbers)| numbers.len() > 1).map(|(room, numbers)| {
        let (number, times) = commonest(&numbers);
        (room, (2 * times > numbers.len()).then_some(number))
    }).collect()
}

/// Whether more than half of the rooms have a number that isn't the one most of them share.
fn rooms_differ(by_room: &ByRoom) -> bool {
    let numbers: Vec<u8> = by_room.iter().filter_map(|(_, number)| *number).collect();
    2 * (numbers.len() - commonest(&numbers).1) > by_room.len()
}

fn commonest(numbers: &[u8]) -> (u8, usize) {
    let mut times = [0; 256];
    numbers.iter().for_each(|&number| times[usize::from(number)] += 1);
    (0..=u8::MAX).map(|number| (number, times[usize::from(number)])).max_by_key(|(_, times)| *times).expect("there are numbers")
}

/// The first moment each of bytes fell as presses were pressed. None while the stack holds it: with another value there the game runs wild, which looks like worse play.
fn falls(console: &mut Console, bytes: &[usize], mut state: Vec<u8>, presses: &[u8]) -> Result<Vec<Option<Moment>>> {
    console.load(&state)?;
    let mut found: Vec<Option<Moment>> = vec![None; bytes.len()];
    for (step, &press) in presses.iter().enumerate() {
        console.hold(buttons(press), FRAMES_PER_STEP);
        let after = console.now()?;
        let stack = console.stack(&state);
        for (found, &byte) in found.iter_mut().zip(bytes).filter(|(_, byte)| !stack.contains(*byte)) {
            let held = console.byte(&state, byte);
            if found.is_none() && console.byte(&after, byte) < held {
                *found = Some(Moment { state: state.clone(), presses: presses[step..].to_vec(), held });
            }
        }
        state = after;
    }
    Ok(found)
}

/// Which switch alone spends it.
fn spends(console: &mut Console, byte: usize, moment: &Moment) -> Result<[bool; SWITCHES.len()]> {
    let mut left = |press: u16, held: u8| -> Result<u8> {
        let mut state = moment.state.clone();
        state[console.offset(byte)] = held;
        console.load(&state)?;
        console.hold(press, FRAMES_PER_STEP);
        Ok(console.byte(&console.now()?, byte))
    };
    let presses = PRESSES.iter().filter(|&&press| press & TURBO == 0);
    let all = presses.map(|&press| Ok((press, [left(press, moment.held)?, left(press, moment.held.saturating_add(1))?]))).collect::<Result<Vec<_>>>()?;
    Ok(SWITCHES.map(|switch| spends_alone(switch, moment.held, &all)))
}

/// left: of what she held and of one more, by press. Without the switch it never falls; with it one more is left of one more: a shot's own place is only set anew.
fn spends_alone(switch: u16, held: u8, left: &[(u16, [u8; 2])]) -> bool {
    let (with, without): (Vec<_>, Vec<_>) = left.iter().partition(|(press, _)| press & switch != 0);
    let takes = with.iter().filter(|(_, [of_it, of_more])| *of_it < held && of_more > of_it).count();
    2 * takes >= with.len().max(1) && without.iter().all(|(_, [of_it, _])| *of_it >= held)
}

fn answer(player: &mut Player, whereabouts: &Whereabouts, byte: usize, (least, most): (u8, u8), moment: &Moment, seed: i64) -> Result<Odds> {
    let spends = spends(&mut player.console, byte, moment)?;
    let presses = [&moment.presses[..moment.presses.len().min(AFTER)], &even_odds(&mut Dice::new(&[seed]), AFTER)].concat();
    let mut far = |amount: u8| -> Result<((bool, usize), u8)> {
        let mut state = moment.state.clone();
        state[player.console.offset(byte)] = amount;
        reach(player, whereabouts, state, &presses, byte)
    };
    let ((little, left), (much, left_of_much)) = (far(least)?, far(most.max(moment.held))?);
    let less_is = match little.cmp(&much) {
        std::cmp::Ordering::Less => LESS_IS_WORSE,
        std::cmp::Ordering::Greater => LESS_IS_BETTER,
        std::cmp::Ordering::Equal => LESS_IS_THE_SAME,
    };
    LOG.lock().unwrap().push((byte, moment.held, least, most.max(moment.held), spends.iter().any(|s| *s), less_is, [little.0, much.0], left, left_of_much));
    Ok(std::array::from_fn(|k| spends.get(k).map_or(less_is, |&spends| if spends { SPENDS_IT } else { DOES_NOT })))
}

/// How far presses get: whether the game still listens at the end, and how many places they saw.
fn reach(player: &mut Player, whereabouts: &Whereabouts, mut state: Vec<u8>, presses: &[u8], byte: usize) -> Result<((bool, usize), u8)> {
    let console = &mut player.console;
    console.load(&state)?;
    let start: Point = console.scroll(&state);
    let mut camera = Camera::new(console, &state, start);
    let mut places = FxHashSet::default();
    for &press in presses {
        console.hold(buttons(press), FRAMES_PER_STEP);
        console.save(&mut state)?;
        let memory = console.whole_memory(&state);
        camera.step(console, &state);
        places.insert(whereabouts.place(camera.position, camera.scroll, &memory, &[]));
    }
    let left = console.byte(&state, byte);
    Ok(((listens(console, &state)?, places.len()), left))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::console::{tests::tiny, B, START};

    #[test]
    fn a_byte_with_the_same_number_in_the_same_room_time_after_time_says_where_she_is() {
        // Of each room, west to east, what its savers hold
        let of = |rooms: &[&[u8]]| by_room((0..).zip(rooms).flat_map(|(x, held)| held.iter().map(move |&number| ([x, 0], number))));
        assert_eq!(of(&[&[4, 4, 9], &[1, 1], &[5, 6], &[2]]), [([0, 0], Some(4)), ([1, 0], Some(1)), ([2, 0], None)], "one saver says nothing of a room");
        let differ = |rooms: &[&[u8]]| rooms_differ(&of(rooms));
        assert!(differ(&[&[4, 4, 9], &[1, 1], &[5, 5], &[2]]));
        assert!(!differ(&[&[4, 4, 9], &[1, 1], &[5, 6], &[2]]), "one room of three differs, too few");
        assert!(!differ(&[&[3, 3], &[3, 3], &[5, 5], &[6, 6]]), "half the rooms share a number");
        assert!(!differ(&[&[4, 4], &[5, 5]]), "two rooms are too few");

        let square: [&[u8]; 5] = [&[4, 4], &[1, 1], &[5, 5], &[6, 6], &[2, 2]];
        let judged = |askings: &[&[&[u8]]]| {
            let mut evidence = Evidence::default();
            askings.iter().enumerate().for_each(|(k, rooms)| evidence.add(1, &[[SURE; QUESTIONS]], of(rooms), 1 << k));
            assert!(evidence.ask_again().contains(&1), "it is asked about again, whatever it is taken for");
            [evidence.proven().contains(&1), evidence.says_where(1)]
        };
        assert_eq!(judged(&[&square]), [true, false], "all savers may be of one line");
        assert_eq!(judged(&[&square, &square]), [false, true]);
        for rooms in 3..=5 {
            let odd = |one_room| std::iter::once(one_room).chain(square[1..rooms].iter().copied()).collect::<Vec<_>>();
            assert_eq!(judged(&[&square[..rooms], &square[..rooms], &odd(&[4, 200])]), [false, true], "one odd room of {rooms}");
            assert_eq!(judged(&[&square[..rooms], &square[..rooms], &odd(&[200, 200]), &square[..rooms]]), [false, true], "one odd room of {rooms}");
        }
        let energy: [&[u8]; 5] = [&[4, 4], &[1, 1], &[9, 9], &[8, 8], &[7, 7]];
        assert_eq!(judged(&[&square, &energy]), [true, false], "most rooms changed");
        assert_eq!(judged(&[&square, &[&[7, 7][..]; 5], &square]), [true, false]);
        let varied: [&[u8]; 5] = [&[4, 4], &[1, 1], &[9, 8], &[8, 7], &[7, 6]];
        assert_eq!(judged(&[&square, &square, &varied]), [true, false], "in most rooms savers have this and that");
        assert_eq!(judged(&[&square, &square, &energy]), [true, false], "the last asking counts");
        assert_eq!(judged(&[&[&[7, 7][..]; 5], &[&[7, 7][..]; 5]]), [true, false], "alike in every room");

        let mut evidence = Evidence::default();
        let mut at = |made| { evidence.add(1, &[], of(&square), made); evidence.says_where(1) };
        assert_eq!([20, 30, 59, 118].map(&mut at), [false, false, false, true], "until the run has made twice the saves most savers are the same");
    }

    #[test]
    fn one_sure_question_proves_a_byte_and_it_can_be_lost_again() {
        let answers = |question: usize, odds: i64| [std::array::from_fn(|k| if k == question { odds } else { DOES_NOT })];
        let mut evidence = Evidence::default();
        evidence.add(1, &answers(QUESTIONS - 1, SURE), Vec::new(), 0);
        evidence.add(2, &answers(0, SURE - 1), Vec::new(), 0);
        (0..100).for_each(|_| evidence.add(3, &answers(0, SURE), Vec::new(), 0));
        assert_eq!(evidence.proven(), [1, 3].into());
        (0..4).for_each(|_| evidence.add(3, &answers(0, -SURE), Vec::new(), 0));
        assert_eq!(evidence.proven(), [1].into());
    }

    #[test]
    fn a_byte_nobody_saw_fall_is_asked_with_the_next_that_is_and_one_that_was_answered_not_before_twice_the_saves() {
        let mut evidence = Evidence::default();
        let due = |evidence: &Evidence, made| evidence.due(&BTreeSet::from([7, 8]), made);
        evidence.add(7, &[], Vec::new(), 30);
        evidence.add(8, &[[1; QUESTIONS]], Vec::new(), 20);
        assert_eq!([39, 40, 60].map(|made| due(&evidence, made)), [vec![], vec![7, 8], vec![7, 8]]);
        evidence.add(7, &[[1; QUESTIONS]], Vec::new(), 40);
        assert_eq!([40, 80].map(|made| due(&evidence, made)), [vec![8], vec![7, 8]]);
    }

    #[test]
    fn no_byte_is_asked_about_while_the_stack_holds_it() {
        let mut console = tiny().1;
        console.hold(0, 300);
        let state = console.now().unwrap();
        let bytes: Vec<usize> = (0..0x800).collect();
        let moments = falls(&mut console, &bytes, state, &even_odds(&mut Dice::new(&[1]), 300)).unwrap();
        let fell: Vec<(usize, Moment)> = moments.into_iter().enumerate().filter_map(|(byte, moment)| Some((byte, moment?))).collect();
        assert!(!fell.is_empty() && fell.iter().all(|(byte, moment)| !console.stack(&moment.state).contains(byte)));
    }

    #[test]
    fn a_switch_spends_what_it_takes_from_and_not_what_it_sets_anew() {
        let [facing, shots, shot_x] = [773, 775, 782]; // tiny/world.c; a shot starts where she stands
        let mut console = tiny().1;
        for (press, frames) in [(0, 60), (START, 10), (0, 60)] {
            console.hold(press, frames);
        }
        let mut state = console.now().unwrap();
        for (byte, value) in [(facing, 1), (shots, 5), (shot_x, 250)] {
            state[console.offset(byte)] = value;
        }
        let mut spent_by = |byte| {
            let moment = Moment { held: console.byte(&state, byte), state: state.clone(), presses: Vec::new() };
            let spends = spends(&mut console, byte, &moment).unwrap();
            SWITCHES.into_iter().zip(spends).filter(|(_, spends)| *spends).map(|(switch, _)| switch).collect::<Vec<_>>()
        };
        assert_eq!(spent_by(shots), [B]);
        assert_eq!(spent_by(shot_x), []);
    }

    #[test]
    fn what_other_presses_lower_too_is_not_spent_by_the_one_that_leaves_more_of_more() {
        let spent_by_start = |others: [u8; 2]| spends_alone(START, 1, &[(START, [0, 1]), (B, others), (0, others)]);
        assert_eq!([[1, 2], [0, 0]].map(spent_by_start), [true, false]);
    }

    #[test]
    fn a_file_that_asks_anew_does_not_take_most_savers_being_the_same_for_a_room_number() {
        let rooms: ByRoom = (0..4).map(|k| ([k, 0], Some(k as u8))).collect();
        let mut from_before = Evidence([(1, Judged { odds: [SURE; QUESTIONS], asked_at: 0, by_room: rooms.clone(), is_where: false })].into());
        let where_at = |evidence: &mut Evidence, made| { evidence.add(1, &[], rooms.clone(), made); evidence.says_where(1) };
        assert_eq!([30, 59, 118].map(|made| where_at(&mut from_before, made)), [false, false, true]);
    }
}
