//! Where she is: the camera's position in the world, reckoned step by step from the picture's scroll, and the place that makes.
#![forbid(unsafe_code)]
use anyhow::Context;
use rustc_hash::FxHashMap;
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::dreams::{level, Boss};

pub type Point = [i64; 2];
/// What each look of the screen says: where the picture's corner lay at its first sighting (position less scroll), or that rooms share it.
pub type Anchors = FxHashMap<u32, Option<Point>>;

pub const SCREEN: Point = [256, 240]; // px of one name table
const ROOM: i64 = 256; // px of a room's side
const BLOCK: i64 = 16;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub enum Place {
    Beaten,
    /// health: in a boss's room, the byte that holds his and how much is left
    Scroll { room: Point, cell: Point, health: Option<(usize, u8)> },
}

impl Place {
    pub fn room(&self) -> Option<Point> {
        match self {
            Place::Beaten => None,
            Place::Scroll { room, .. } => Some(*room),
        }
    }

    pub fn without_health(self) -> Self {
        match self {
            Place::Beaten => self,
            Place::Scroll { room, cell, .. } => Place::Scroll { room, cell, health: None },
        }
    }
}

/// What a run goes by to say where its player is.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Whereabouts {
    pub cut: i64,
    pub settle_steps: u32,
    player: Vec<usize>,
    y_on_screen: bool,
    x_scrolled: bool,
    /// px of a place's side
    cell: i64,
}

impl Whereabouts {
    pub fn place(&self, camera: Point, scroll: Point, memory: &[u8], bosses: &[Boss]) -> Place {
        let mut at = camera;
        for (k, &byte) in self.player.iter().take(2).enumerate() {
            let on_screen = i64::from(memory[byte]);
            let scrolled = self.x_scrolled && (k == 0 || !self.y_on_screen);
            at[k] += if scrolled { (on_screen - scroll[k]).rem_euclid(SCREEN[k]) } else { on_screen };
        }
        let room = at.map(|p| p.div_euclid(ROOM));
        let health = level(bosses, room, memory);
        Place::Scroll { room, cell: at.map(|p| p.div_euclid(self.cell)), health }
    }
}

pub struct Camera<'a> {
    pub position: Point,
    pub scroll: Point,
    /// Whether a save may be kept there
    pub sure: bool,
    /// Looks first seen on this try, or found shared, in that order
    pub new_anchors: Vec<(u32, Option<Point>)>,
    settling: u32,
    still: u32,
    /// The game waited, and nobody knows yet where it went on
    lost: bool,
    where_: &'a Whereabouts,
}

impl<'a> Camera<'a> {
    pub fn new(where_: &'a Whereabouts, console: &Console, state: &[u8], position: Point) -> Self {
        Camera { position, scroll: console.scroll(state), sure: true, new_anchors: Vec::new(), settling: 0, still: 0, lost: false, where_ }
    }

    /// The game waited (a game over, a title screen, a menu).
    pub fn lose(&mut self) {
        (self.lost, self.sure) = (true, false);
    }

    pub fn step(&mut self, console: &Console, state: &[u8], anchors: &mut Anchors) {
        let scroll = console.scroll(state);
        let settle_steps = self.where_.settle_steps;
        if scroll == self.scroll && self.settling == 0 && self.still >= settle_steps {
            return; // most steps: it stood, and stands
        }
        let settled = self.settling == 1;
        if scroll != self.scroll {
            let moves = [0, 1].map(|k| (scroll[k] - self.scroll[k] + SCREEN[k]).rem_euclid(2 * SCREEN[k]) - SCREEN[k]);
            let cut = self.where_.cut;
            for (position, moved) in self.position.iter_mut().zip(moves) {
                // A jump isn't travel: only its remainder keeps position and scroll in step.
                *position += if moved.abs() <= cut { moved } else { (moved + BLOCK / 2).rem_euclid(BLOCK) - BLOCK / 2 };
            }
            (self.scroll, self.still) = (scroll, 0);
            if (0..2).any(|k| moves[k].abs() > cut && moves[k].abs() != SCREEN[k]) {
                (self.settling, self.sure) = (settle_steps, false);
                return;
            }
        } else {
            self.still += 1;
        }
        self.settling = self.settling.saturating_sub(1);
        if settled || (self.still == settle_steps && self.settling == 0) {
            let look = screen_look(console.nametable(state), scroll);
            let corner = [0, 1].map(|k| self.position[k] - scroll[k]);
            let known = anchors.get(&look).copied();
            let mut note = |origin| {
                anchors.insert(look, origin);
                match self.new_anchors.iter_mut().find(|(noted, _)| *noted == look) {
                    Some(noted) => noted.1 = origin,
                    None => self.new_anchors.push((look, origin)),
                }
            };
            match known {
                Some(Some(origin)) if self.lost || (settled && within_a_screen(origin, corner)) => {
                    (self.position, self.lost) = ([0, 1].map(|k| origin[k] + scroll[k]), false);
                }
                _ if self.lost => {}
                None => note(Some(corner)),
                Some(Some(origin)) if !within_a_screen(origin, corner) => note(None),
                Some(_) => {}
            }
        }
        self.sure = self.settling == 0 && !self.lost;
    }
}

pub fn within_a_screen(a: Point, b: Point) -> bool {
    (0..2).all(|k| (a[k] - b[k]).abs() <= SCREEN[k])
}

/// The background on screen as one number.
fn screen_look(nametable: &[u8], scroll: Point) -> u32 {
    let [x, y] = scroll.map(|s| s as usize);
    let sideways = x % 256 != 0 || y % 240 == 0;
    crc32((0..30).flat_map(|row| (0..32).map(move |column| (row, column))).map(|(row, column)| {
        let (row, column) = if sideways { ((y / 8 + row) % 30, (x / 8 + column) % 64) } else { ((y / 8 + row) % 60, (x / 8 + column) % 32) };
        nametable[(row / 30 + column / 32) * 1024 + row % 30 * 32 + column % 32]
    }))
}

/// zlib's.
fn crc32(bytes: impl Iterator<Item = u8>) -> u32 {
    const TABLE: [u32; 256] = {
        let mut table = [0; 256];
        let mut byte = 0;
        while byte < 256 {
            let (mut value, mut bit) = (byte as u32, 0);
            while bit < 8 {
                value = if value & 1 == 1 { value >> 1 ^ 0xEDB8_8320 } else { value >> 1 };
                bit += 1;
            }
            table[byte] = value;
            byte += 1;
        }
        table
    };
    !bytes.fold(!0, |sum, byte| TABLE[((sum ^ u32::from(byte)) & 255) as usize] ^ sum >> 8)
}

/// The set of sprite tiles on screen as one number.
pub fn sprite_look(memory: &[u8]) -> i64 {
    let page = memory.get(0x200..0x300).context("no sprite page").expect("a console's memory is longer");
    let mut shown = [false; 256];
    page.as_chunks::<4>().0.iter().filter(|sprite| sprite[0] < 0xEF).for_each(|sprite| shown[sprite[1] as usize] = true);
    let tiles = (0..256u64).filter(|&tile| shown[tile as usize]);
    let mixed = tiles.clone().fold(0, |sum, tile| sum ^ ((tile ^ 89_869_747) ^ tile << 16).wrapping_mul(3_644_798_167));
    let sum = mixed ^ (tiles.count() as u64 + 1).wrapping_mul(1_927_868_237);
    let hash = (sum ^ sum >> 11 ^ sum >> 25).wrapping_mul(69_069).wrapping_add(907_133_923) as i64;
    if hash == -1 { 590_923_713 } else { hash }
}
