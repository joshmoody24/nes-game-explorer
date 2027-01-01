//! One try: random buttons from a save, her hands on their way, or what has helped there before, and what that found.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::sync::Arc;

use anyhow::Result;
use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::console::{Console, START, TURBO};
use crate::dice::Dice;
use crate::counts::{Entry, Held, Hoard, Memories};
use crate::dreams::Pushed;
use crate::roads::Gave;
use crate::fights;
use crate::game::{buttons, IDLE_STEPS, LONG_TRY_FACTOR, LONG_TRY_SHARE, PRESSES, REPEAT_PROBABILITY, REPEAT_SPREAD};
use crate::hands::{moved, Hands, Moved, Roaming};
use crate::keep::Visit;
use crate::lines::Id;
use crate::listening::{beaten_at_end, listens, start_leads_on, Refills, WaitsEnd, PROBE_FRAMES};
use crate::place::{sprite_look, Camera, Place, Point, SCREEN};
use crate::player::Whereabouts;

pub const FRAMES_PER_STEP: u32 = 4;
pub const STEPS_PER_TRY: usize = 50;
const BLOCK: usize = 64; // bytes compared at once: most steps change a few dozen of ~10,000

/// Presses at even odds, but for START and those tapped (TURBO)
pub fn even_odds(dice: &mut Dice, steps: usize) -> Vec<u8> {
    briefly_held(dice, steps, PRESSES.iter().filter(|&press| press & TURBO == 0 && *press != START).count())
}

/// Of so many of the first presses each at even odds, and held as briefly as a try ever holds them.
pub fn briefly_held(dice: &mut Dice, steps: usize, buttons: usize) -> Vec<u8> {
    drawn(dice, steps, buttons, REPEAT_PROBABILITY - REPEAT_SPREAD)
}

/// The presses of a try. Half of all tries hold one button to the end: that wins fights, and changing them opens doors.
fn of_a_try(dice: &mut Dice, by: &By) -> Vec<u8> {
    let steps = STEPS_PER_TRY * if dice.chance(LONG_TRY_SHARE) { LONG_TRY_FACTOR } else { 1 };
    let stay = if dice.chance(0.5) { 1.0 } else { REPEAT_PROBABILITY - dice.share() * REPEAT_SPREAD };
    match by {
        By::Random | By::Hands(_) => drawn(dice, steps, PRESSES.len() - 1, stay),
        By::Known(known) => drawn(dice, steps, known.len(), stay).into_iter().map(|k| known[usize::from(k)]).collect(),
    }
}

/// A button for each step, each of buttons as likely; stay: the odds that the last one is held on.
fn drawn(dice: &mut Dice, steps: usize, buttons: usize, stay: f64) -> Vec<u8> {
    let mut press = dice.below(buttons as u64) as u8;
    (0..steps).map(|step| {
        if step > 0 && !dice.chance(stay) {
            press = dice.below(buttons as u64) as u8;
        }
        press
    }).collect()
}

/// The press that most of these steps were, but for START, which play never presses at random.
fn held_longest(presses: &[u8]) -> Option<u8> {
    let steps = |press: &u8| presses.iter().filter(|its| *its == press).count();
    (0..PRESSES.len() as u8 - 1).filter(|press| steps(press) > 0).max_by_key(steps)
}

/// How a try chooses its presses.
pub enum By {
    /// At random from them all. Only these tries teach: what the others seldom press would be lost if they did (FINDINGS, "Lines stop pressing SELECT by drift").
    Random,
    Hands(Arc<Hands>),
    /// At random from these, the likelier the oftener they are there
    Known(Vec<u8>),
}

impl By {
    pub fn teaches(&self) -> bool {
        self.how() == How::Random
    }

    pub fn how(&self) -> How {
        match self {
            By::Random => How::Random,
            By::Hands(_) => How::Hands,
            By::Known(_) => How::Known,
        }
    }
}

/// By's name alone, for diaries. Those of Dec 31 have a false and a true for the first two, which are written alike.
#[derive(Clone, Copy, Debug, PartialEq, Serialize, Deserialize)]
pub enum How {
    Random,
    Hands,
    Known,
}

pub struct Start {
    pub place: Place,
    pub position: Point,
    /// archive.rs's Save::before
    pub before: Option<Point>,
    pub length: u64,
    pub state: Vec<u8>,
    pub by: By,
    /// Where hands go first, one after the other
    pub way: Vec<Point>,
}

/// What the run has learned when a try begins.
#[derive(Default)]
pub struct Learned {
    pub hoard: Hoard,
    pub pushed: Vec<Pushed>,
}

/// S: its state, packed or not
pub struct Find<S = Vec<u8>> {
    pub held: Held,
    pub length: u64,
    pub position: Point,
    /// archive.rs's Save::before
    pub before: Option<Point>,
    pub look: i64,
    pub state: S,
}

impl<S> Find<S> {
    pub fn visit(&self) -> Visit {
        Visit { held: self.held[..].into(), length: self.length }
    }

    pub fn with<T>(self, change: impl FnOnce(S) -> Result<T>) -> Result<Find<T>> {
        let Find { held, length, position, before, look, state } = self;
        Ok(Find { held, length, position, before, look, state: change(state)? })
    }
}

/// What a try came to.
pub struct Segment {
    pub finds: Vec<(Place, Vec<Find>)>,
    pub presses: Vec<u8>,
    /// By each of them
    pub moves: Vec<Moved>,
    pub tried: Tried,
}

/// What a try showed beside its saves. Which start it had, only who chose it can say: start, held and for_a_goal are left to run.rs.
#[derive(Clone, Debug, Default)]
pub struct Tried {
    pub start: Id,
    /// What the start held: a better save may have taken its place since
    pub held: Held,
    /// archive.rs's Save::gave, of the start
    pub gave: Gave,
    /// Its start was drawn from those who go toward a goal
    pub for_a_goal: bool,
    /// archive.rs's Save::before, of the start
    pub before: Option<Point>,
    pub frames: u64,
    /// Rooms it came to, whether or not a save was kept there: its start's, then in the order first seen, each once. The room a game over puts
    /// her back in counts like one behind a door.
    /// So they tell ways from the start only: there, back and on to a third room reads like from there to the third.
    pub came: Vec<Point>,
    /// The most it held of each entry of the hoard, the start's too, whether or not a save was kept there
    pub most: Held,
    /// A count can rise from 1 to 2 and lose the bit that marked a win.
    pub seen_bits: Held,
    /// What play read of that as it began, for held is only as much of it as lasts
    pub began: Held,
    /// Of each number of the room where it began, by its place in the hoard: what it held when that was last further on than ever before, and stayed so
    pub landed: BTreeMap<usize, Held>,
    /// Of each of those, the press she held longest until then, if the try teaches
    pub landed_by: BTreeMap<Entry, u8>,
    /// None: the game waited at its end and hears no button, so nobody played there
    pub memories: Option<Memories>,
}

/// The finds of one try, by place in the order they were first kept.
#[derive(Default)]
struct Finds {
    of: Vec<(Place, Vec<Find>)>,
    at: FxHashMap<Place, usize>,
}

impl Finds {
    /// Keeps find unless one of the try's replaces it; those that it replaces go. Whether the archive wants it is asked once, at the try's end: each question there has
    /// to wait for whoever writes.
    fn keep(&mut self, hoard: &Hoard, place: Place, visit: &Visit, find: impl FnOnce() -> Find) -> bool {
        let mine = self.at.get(&place).map(|&at| &mut self.of[at].1);
        if mine.iter().flat_map(|finds| finds.iter()).any(|rival| rival.visit().replaces(visit, hoard)) {
            return false;
        }
        match mine {
            Some(finds) => {
                finds.retain(|old| !visit.replaces(&old.visit(), hoard));
                finds.push(find());
            }
            None => {
                self.at.insert(place, self.of.len());
                self.of.push((place, vec![find()]));
            }
        }
        true
    }
}

/// The room she is in, and the other she was in last before
struct Rooms {
    now: Option<Point>,
    before: Option<Point>,
}

impl Rooms {
    fn enter(&mut self, room: Point) {
        if self.now != Some(room) {
            self.before = self.now.replace(room);
        }
    }
}

/// How far each number of the room where the try began was moved on, and after how many steps.
/// As she leaves, the game holds the next room's monster already while the view still tells of this one; and some numbers fall right back.
/// So it counts once it's still that far at a later step, when the view stands and she's in that room.
#[derive(Default)]
struct Landed {
    counts: BTreeMap<usize, (Held, usize)>,
    perhaps: BTreeMap<usize, (Held, usize)>,
}

impl Landed {
    fn look(&mut self, is_there: bool, view_stands: bool, held: &Held) {
        if !is_there {
            self.perhaps.clear();
        } else if view_stands {
            self.counts.extend(std::mem::take(&mut self.perhaps).into_iter().filter(|(k, (then, _))| held[*k] >= then[*k]));
        }
    }

    fn see(&mut self, k: usize, began: &Held, held: &Held, steps: usize) {
        let furthest = self.perhaps.get(&k).or(self.counts.get(&k)).map_or(began, |(then, _)| then);
        if held[k] > furthest[k] {
            self.perhaps.insert(k, (held.clone(), steps));
        }
    }
}

/// What a try saw of each count: the most held at any judged refill, and every bit of it. The start's reading counts.
/// A count can rise from 1 to 2 and lose the bit that marked a win, so the bits are kept beside the peak.
pub(crate) struct Sights {
    pub(crate) most: Held,
    pub(crate) seen_bits: Held,
}

impl Sights {
    pub(crate) fn of(began: &Held) -> Sights {
        Sights { most: began.clone(), seen_bits: began.clone() }
    }

    pub(crate) fn read(&mut self, now: &Held) {
        for ((most, seen_bits), &now) in self.most.iter_mut().zip(&mut self.seen_bits).zip(now) {
            *most = now.max(*most);
            *seen_bits |= now;
        }
    }
}

/// Which bytes of memory differ.
fn changes(was: &[u8], now: &[u8]) -> Vec<usize> {
    let blocks = was.chunks(BLOCK).zip(now.chunks(BLOCK)).enumerate().filter(|(_, (was, now))| was != now);
    blocks.flat_map(|(k, (was, now))| was.iter().zip(now).enumerate().filter(|(_, (was, now))| was != now).map(move |(byte, _)| k * BLOCK + byte)).collect()
}

/// saw is shown each step, and the state after it.
pub fn explore(console: &mut Console, whereabouts: &Whereabouts, waits_end: &mut WaitsEnd, learned: &Learned, start: &Start, dice: &mut Dice, mut saw: impl FnMut(&Console, &Camera, &[u8])) -> Result<Segment> {
    let (Learned { hoard, pushed }, start_state) = (learned, &start.state);
    console.load(start_state)?;
    let before = console.whole_memory(start_state);
    let (mut memory, mut changed) = (before.clone(), Vec::new());
    // A place tells one of its room's numbers, in each try by dice which: a false one that lasts would hide the true one for good.
    let mut pushed = pushed.clone();
    dice.shuffle(&mut pushed);
    let mut came: Vec<Point> = start.place.room().into_iter().collect();
    let mut rooms = Rooms { now: start.place.room(), before: start.before };
    let began = hoard.held(&before);
    let (mut sights, mut held) = (Sights::of(&began), began.clone());
    let mut is_held = vec![false; before.len()];
    hoard.0.iter().for_each(|entry| is_held[entry.byte] = true);
    let numbers: Vec<usize> = start.place.room().into_iter().flat_map(|room| fights::numbers(&learned.pushed, hoard, room)).map(|(k, ..)| k).collect();
    let mut landed = Landed::default();
    let mut refills = Refills { trusted: began.clone(), probe_frames: 0 };
    let mut presses = of_a_try(dice, &start.by);
    let steps = presses.len();
    let mut camera = Camera::new(console, start_state, start.position);
    let mut finds = Finds::default();
    let (mut idle_steps, mut probe_frames) = (0, 0);
    let mut judged: Option<(Place, Held)> = None; // the last visit held against the others
    let mut at = start.place; // the place last stood at
    let mut roaming = if let By::Hands(hands) = &start.by { Some(Roaming::new(hands, &start.way)) } else { None };
    let mut stands = Some(whereabouts.stands(camera.position, camera.scroll, &before));
    let mut moves = Vec::with_capacity(steps);
    let mut state = Vec::new();
    for (step, press) in presses.iter_mut().enumerate() {
        if idle_steps >= IDLE_STEPS {
            *press = (PRESSES.len() - 1) as u8;
            idle_steps = 0;
            let (leads_on, frames) = start_leads_on(console, &state)?;
            probe_frames += frames;
            if leads_on {
                camera.lose();
            }
            stands = None; // what START leads to is no move of hers
        } else if let Some((roaming, here)) = roaming.as_mut().zip(stands) {
            *press = roaming.press(here, &moves, dice);
        }
        console.hold(buttons(*press), FRAMES_PER_STEP);
        console.save(&mut state)?;
        let now = console.whole_memory(&state);
        let changed_now = changes(&memory, &now);
        // TODO by Jan 15, 2027: a game whose picture interrupt leaves other bytes on the stack each time is never seen to wait, so its game over gets no START
        // step > 1: needless, but without it START can come a step earlier; it may go with the next change of play
        idle_steps = if step > 1 && changed_now == changed { idle_steps + 1 } else { 0 };
        (memory, changed) = (now, changed_now);
        let view = camera.position;
        camera.step(console, &state);
        saw(console, &camera, &state);
        if changed.iter().any(|&byte| is_held[byte]) {
            held = hoard.held(&memory);
        }
        let place = whereabouts.place(camera.position, camera.scroll, &memory, &pushed);
        at = place;
        let stood = std::mem::replace(&mut stands, camera.sure().then(|| whereabouts.stands(camera.position, camera.scroll, &memory)));
        moves.push(moved(stood, stands));
        let length = start.length + step as u64 + 1;
        if let Some(room) = place.room().filter(|_| camera.sure()) {
            rooms.enter(room);
            if !came.contains(&room) {
                came.push(room);
            }
        }
        if camera.sure() {
            landed.look(place.room() == start.place.room(), camera.position == view, &held);
        }
        if camera.sure() && !judged.as_ref().is_some_and(|(where_, what)| *where_ == place && *what == held) && refills.hold(console, &state, &held, hoard)? {
            judged = Some((place, held.clone()));
            if place.room().is_some() {
                sights.read(&held);
            }
            numbers.iter().filter(|_| place.room() == start.place.room()).for_each(|&k| landed.see(k, &began, &held, step + 1));
            let visit = Visit { held: held[..].into(), length };
            finds.keep(hoard, place, &visit, || Find { held: held.clone(), length: visit.length, position: camera.position, before: rooms.before, look: sprite_look(&memory), state: state.clone() });
        }
    }
    let (is_beaten, frames) = beaten_at_end(console, &state, at.room(), changed.len(), waits_end)?;
    let still_plays = is_beaten || !camera.is_lost() || {
        probe_frames += PROBE_FRAMES;
        listens(console, &state)?
    };
    if is_beaten {
        let find = Find { held, length: start.length + steps as u64, position: camera.position, before: rooms.before, look: sprite_look(&memory), state: state.clone() };
        finds.of.push((Place::Beaten, vec![find]));
    }
    let landed_by = landed.counts.iter().filter(|_| start.by.teaches()).filter_map(|(&k, &(_, steps))| Some((hoard.0[k], held_longest(&presses[..steps])?))).collect();
    let landed = landed.counts.into_iter().map(|(k, (held, _))| (k, held)).collect();
    let screens = if camera.sure() { [0, 1].map(|k| (camera.position[k] - start.position[k] + SCREEN[k] / 2).div_euclid(SCREEN[k])) } else { [0, 0] };
    let memories = still_plays.then(|| Memories { before, after: memory, room: at.room().filter(|_| camera.sure()), screens });
    let frames = steps as u64 * u64::from(FRAMES_PER_STEP) + refills.probe_frames + probe_frames + frames;
    let tried = Tried { start: Id::default(), held: Held::new(), gave: Gave::new(), for_a_goal: false, before: start.before, frames, came, most: sights.most, seen_bits: sights.seen_bits, began, landed, landed_by, memories };
    Ok(Segment { finds: finds.of, presses, moves, tried })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::{Entry, Kind};

    #[test]
    fn a_number_was_moved_on_if_it_still_is_when_the_view_stands_and_she_is_there() {
        // Each step: is she there, does the view stand, how far is the number
        let told = |steps: &[(bool, bool, u8)]| {
            let mut landed = Landed::default();
            for (step, &(is_there, view_stands, held)) in steps.iter().enumerate() {
                landed.look(is_there, view_stands, &vec![held]);
                if is_there {
                    landed.see(0, &vec![3], &vec![held], step + 1);
                }
            }
            landed.counts.get(&0).map(|(held, steps)| (held[0], *steps))
        };
        assert_eq!(told(&[(true, true, 3), (true, true, 5), (true, true, 5)]), Some((5, 2)));
        assert_eq!(told(&[(true, false, 5), (true, false, 5), (true, true, 5)]), Some((5, 1)), "hit while the view slid");
        assert_eq!(told(&[(true, true, 5), (true, true, 4), (true, true, 3)]), None, "it fell right back");
        assert_eq!(told(&[(true, true, 5), (true, false, 5), (false, true, 5), (true, true, 5)]), None, "she left as it moved");
        assert_eq!(told(&[(true, true, 5), (true, true, 5), (true, true, 7), (false, true, 7)]), Some((5, 1)), "a true hit, and then she left");
    }

    #[test]
    fn every_byte_that_differs_is_told_in_whichever_block_it_lies() {
        let was = vec![0; 2 * BLOCK + 10];
        let with = |set: &[usize]| { let mut now = was.clone(); set.iter().for_each(|&byte| now[byte] = 1); now };
        for set in [&[][..], &[0, BLOCK - 1, BLOCK, 2 * BLOCK + 9], &[BLOCK + 1]] {
            assert_eq!(changes(&was, &with(set)), set);
            assert_eq!(changes(&with(set), &was), set);
        }
    }

    #[test]
    fn the_room_before_is_the_last_other_one_however_often_she_goes_there_and_back() {
        let before = |line: &[i64]| {
            let mut rooms = Rooms { now: Some([line[0], 0]), before: None };
            line.iter().for_each(|&room| rooms.enter([room, 0]));
            rooms.before.map(|room| room[0])
        };
        assert_eq!([&[1][..], &[1, 1], &[1, 2, 2], &[1, 2, 1], &[1, 2, 1, 3], &[1, 2, 3, 2]].map(before), [None, None, Some(1), Some(2), Some(1), Some(3)]);
    }

    #[test]
    fn a_try_keeps_a_find_unless_one_of_its_own_at_that_place_makes_it_unnecessary() {
        let hoard = Hoard(vec![Entry { byte: 0, mask: 255, kind: Kind::Proven }]);
        let mut finds = Finds::default();
        let mut keep = |cell, amount, length| {
            let visit = Visit { held: [amount].into(), length };
            let find = Find { held: vec![amount], length, position: [0, 0], before: None, look: 0, state: Vec::new() };
            finds.keep(&hoard, Place::Scroll { room: [0, 0], cell: [cell, 0], pushed: None }, &visit, || find)
        };
        assert_eq!([(1, 1, 3), (1, 1, 5), (1, 2, 9), (2, 1, 5), (1, 1, 1)].map(|(cell, amount, length)| keep(cell, amount, length)), [true, false, true, true, false]);
        assert_eq!(finds.of.iter().map(|(_, finds)| finds.iter().map(|find| find.length).collect()).collect::<Vec<Vec<u64>>>(), [vec![9], vec![5]]);
    }

    #[test]
    fn what_she_held_longest_is_told_whether_or_not_she_let_go_of_it_and_never_start() {
        let start = PRESSES.len() as u8 - 1;
        assert_eq!([&[][..], &[start, start], &[start, start, 0], &[3, 7, 7, 3, 3], &[3, 7, 7, 7, 3]].map(held_longest), [None, None, Some(0), Some(3), Some(7)]);
    }

    #[test]
    fn even_odds_press_all_that_is_neither_tapped_nor_start() {
        let mut pressed: Vec<u16> = even_odds(&mut Dice::new(&[1]), 20_000).into_iter().map(buttons).collect();
        pressed.sort_unstable();
        pressed.dedup();
        assert!(pressed.iter().all(|press| press & TURBO == 0 && *press != START));
        assert_eq!(pressed.len() + 1, PRESSES.iter().filter(|&press| press & TURBO == 0).count());
    }
}
