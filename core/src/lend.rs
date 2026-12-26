//! Lending: what would she do here if she held more, and what of it did it take? Copies of a room's saves are lent about half of what they lack. Where one
//! then does something the run never saw, the same buttons are pressed again with each thing taken away, and each amount halved: what it doesn't work
//! without is what it took. Two that only work together both show, as taking either away ends it. Only answers leave this module, never a state.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use rustc_hash::{FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::dice::Dice;
use crate::dreams::{Asked, Known, Player, LOOK, STEPS};
use crate::place::{Anchors, Camera, Point};
use crate::play::{Rules, FRAMES_PER_STEP};

const LOANS: u32 = 64; // tries of one asking
pub const A_TRY: u64 = ((STEPS + 2 * LOOK) * FRAMES_PER_STEP) as u64;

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

/// Something the run never saw.
#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub enum Deed {
    /// A bit of a byte that became so for good
    Left { byte: usize, bit: u8, now: u8 },
    /// A room nobody had come to
    Came(Point),
}

impl Deed {
    /// Whether to have done it is to hold this.
    pub fn gives(&self, thing: &Thing) -> bool {
        matches!(self, Deed::Left { byte, bit, now } if *byte == thing.byte && !thing.is_amount() && bit & now & thing.bits != 0)
    }
}

/// One dream that did it, and the least of each thing with which its buttons still do.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Did {
    pub deed: Deed,
    pub needs: Vec<Thing>,
}

/// One room where things were lent once.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Lending {
    pub room: Point,
    pub played: u64,
    pub tries: u32,
    pub did: Vec<Did>,
    pub frames: u64,
}

/// What most of these dreams took, and the least of it that one did with. Most, for a door may already stand open for one save.
pub fn takes(dreams: &[&Vec<Thing>]) -> Vec<Thing> {
    let mut least: BTreeMap<(usize, u8), Vec<u8>> = BTreeMap::new();
    dreams.iter().flat_map(|needs| needs.iter()).for_each(|thing| least.entry((thing.byte, thing.bits)).or_default().push(thing.least));
    let most = least.into_iter().filter(|(_, amounts)| 2 * amounts.len() > dreams.len());
    most.map(|((byte, bits), amounts)| Thing { byte, bits, least: amounts.into_iter().min().unwrap_or(0) }).collect()
}

/// So many count as few as they may well stand for: one alone as none.
pub fn surely(times: usize) -> f64 {
    times as f64 - (times as f64).sqrt()
}

/// Whether she did it often enough with nothing of note to ask no more what it takes.
fn is_free(dreams: &[&Vec<Thing>]) -> bool {
    let free = dreams.iter().filter(|needs| needs.is_empty()).count();
    surely(free) > (dreams.len() - free) as f64
}

/// things: all there is to lend, amounts at the most any save holds. before: what dreams of this room did already. positions: of the asked states.
#[allow(clippy::too_many_arguments)]
pub fn lend(console: &mut Console, rules: &Rules, known: &Known, rooms: &FxHashSet<Point>, things: &[Thing], before: &[Did], asked: &Asked, positions: &[Point], frames: u64, seed: i64) -> Lending {
    let mut lender = Lender { player: Player::new(console, rules, known.never_changed(), frames), rooms, things, did: before.to_vec(), tries: 0 };
    let mut dice = Dice::new(&[seed, asked.room[0], asked.room[1]]);
    for _ in 0..LOANS {
        let save = dice.below(asked.states.len() as u64) as usize;
        if lender.dream(&asked.states[save], positions[save], &mut dice).is_none() {
            break; // the frames are spent
        }
    }
    let Lender { player, did, tries, .. } = lender;
    Lending { room: asked.room, played: asked.played, tries, did: did[before.len()..].to_vec(), frames: player.frames }
}

struct Lender<'a> {
    player: Player<'a>,
    rooms: &'a FxHashSet<Point>,
    things: &'a [Thing],
    did: Vec<Did>,
    tries: u32,
}

/// Where the same buttons are pressed again and again.
struct Scene<'a> {
    state: &'a [u8],
    position: Point,
    seed: i64,
    /// What stands in her memory where a thing is lent
    lent: BTreeMap<usize, u8>,
    /// What was done with one byte at another value
    done: BTreeMap<(usize, u8), BTreeSet<Deed>>,
}

impl Lender<'_> {
    /// None, here and below: the frames are spent.
    fn dream(&mut self, state: &[u8], position: Point, dice: &mut Dice) -> Option<()> {
        let memory = self.player.memory_of(state);
        let mut lent = BTreeMap::new();
        for thing in self.things.iter().filter(|thing| !thing.is_in(memory[thing.byte])) {
            if dice.below(2) == 1 {
                let value = lent.entry(thing.byte).or_insert(memory[thing.byte]);
                *value = *value & !thing.bits | thing.least;
            }
        }
        let mut scene = Scene { state, position, seed: dice.throw() as i64, lent, done: BTreeMap::new() };
        for deed in self.deeds(&scene, None)? {
            if !is_free(&self.did.iter().filter(|did| did.deed == deed).map(|did| &did.needs).collect::<Vec<_>>()) {
                let needs = self.needs(&mut scene, &memory, deed)?;
                self.did.push(Did { deed, needs });
            }
        }
        self.tries += 1;
        Some(())
    }

    fn needs(&mut self, scene: &mut Scene, memory: &[u8], deed: Deed) -> Option<Vec<Thing>> {
        let mut needs = Vec::new();
        for &thing in self.things {
            let had = scene.lent.get(&thing.byte).copied().unwrap_or(memory[thing.byte]);
            if thing.is_amount() {
                if had > 1 && !self.does(scene, thing.byte, 1, deed)? { // never 0: a shot from none left makes 255
                    let (mut fails, mut works) = (1, had);
                    while works - fails > 1 {
                        let half = fails + (works - fails) / 2;
                        *if self.does(scene, thing.byte, half, deed)? { &mut works } else { &mut fails } = half;
                    }
                    needs.push(Thing { least: works, ..thing });
                }
            } else if thing.is_in(had) && !self.does(scene, thing.byte, had & !thing.bits, deed)? {
                needs.push(thing);
            }
        }
        Some(needs)
    }

    fn does(&mut self, scene: &mut Scene, byte: usize, value: u8, deed: Deed) -> Option<bool> {
        if !scene.done.contains_key(&(byte, value)) {
            let done = self.deeds(scene, Some((byte, value)))?;
            scene.done.insert((byte, value), done);
        }
        Some(scene.done[&(byte, value)].contains(&deed))
    }

    /// What the scene's buttons do that the run never saw, she alive after; and not by itself, no button pressed. but: one byte otherwise than lent.
    fn deeds(&mut self, scene: &Scene, but: Option<(usize, u8)>) -> Option<BTreeSet<Deed>> {
        let player = &mut self.player;
        player.pays(2 * (STEPS + 2 * LOOK) + 2 * player.rules.patience.frozen_steps)?;
        let mut set = scene.lent.clone();
        set.extend(but);
        let (start, dice) = (player.poked(scene.state, set.clone()), &mut Dice::new(&[scene.seed]));
        let (mut camera, mut anchors) = (Camera::new(&player.rules.whereabouts, player.console, &start, scene.position), Anchors::default());
        let mut came = BTreeSet::new();
        player.load(&start);
        for button in player.any_buttons(STEPS, dice) {
            player.press(button);
            let now = player.now();
            camera.step(player.console, &now, &mut anchors);
            let room = player.rules.whereabouts.place(camera.position, camera.scroll, &player.memory_of(&now), &[]).room();
            came.extend(room.filter(|room| camera.sure && !self.rooms.contains(room)));
        }
        let (was, memory) = (player.memory_of(&start), player.memory());
        let mut new: Vec<u8> = was.iter().zip(&memory).zip(&player.still).map(|((was, is), still)| (was ^ is) & still).collect();
        let own = player.memory_of(scene.state);
        set.iter().for_each(|(&byte, value)| new[byte] &= !(value ^ own[byte]));
        for _ in 0..2 {
            if came.is_empty() && new.iter().all(|&bits| bits == 0) {
                return Some(BTreeSet::new());
            }
            player.press_any(LOOK, dice);
            player.memory().iter().zip(&memory).zip(&mut new).for_each(|((now, then), new)| *new &= !(now ^ then));
        }
        if player.over() {
            return Some(BTreeSet::new());
        }
        if new.iter().any(|&bits| bits != 0) {
            player.load(&start);
            (0..STEPS + 2 * LOOK).for_each(|_| player.press(0));
            player.memory().iter().zip(&memory).zip(&mut new).for_each(|((idle, then), new)| *new &= idle ^ then);
        }
        let bits = (0..memory.len()).flat_map(|byte| (0..8).map(move |bit| (byte, 1 << bit))).filter(|&(byte, bit)| new[byte] & bit != 0);
        let left = bits.map(|(byte, bit)| Deed::Left { byte, bit, now: memory[byte] & bit });
        Some(left.chain(came.into_iter().map(Deed::Came)).collect())
    }
}

/// How many tries each room was lent in.
pub fn tries(lendings: &[Lending]) -> FxHashMap<Point, u32> {
    let mut tries = FxHashMap::default();
    lendings.iter().for_each(|lending| *tries.entry(lending.room).or_default() += lending.tries);
    tries
}
