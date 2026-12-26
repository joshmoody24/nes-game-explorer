//! Where she is: the camera's position in the world, step by step, by the game's own bytes (game_position.Follower) or by dead reckoning
//! (reckoning.Reckoning), and the place that makes (nes.place, dreamt.beside).
#![forbid(unsafe_code)]
use anyhow::{Context, Result};
use rustc_hash::FxHashMap;
use serde::{Deserialize, Deserializer, Serialize, Serializer};
use serde_json::{json, Value};

use crate::console::Console;

pub type Point = [i64; 2];
/// What each look of the screen says: where the picture's corner lay at its first sighting (position less scroll), or that rooms share it.
pub type Anchors = FxHashMap<u32, Option<Point>>;

const SCREEN: Point = [256, 240]; // px of one name table
const ROOM: i64 = 256; // px of a room's side
const BLOCK: i64 = 16;
const PATCHES: i64 = 1 << 14; // game_position.py: layers lie as patches on one map
const PATCH: i64 = 256;

#[derive(Clone, Copy, PartialEq, Eq, Hash)]
pub enum Place {
    Beaten,
    /// health: in a boss's room, the byte that holds his and how much is left
    Scroll { room: Point, cell: Point, health: Option<(usize, u8)> },
    /// A run's first save's, which no try makes: the player's bytes stand beside the camera's cell (explorers.place_of_state)
    First { room: Point, cell: Point, player: Point },
}

impl Place {
    /// Python's repr of its tuple.
    pub fn text(&self) -> String {
        match self {
            Place::Beaten => "('beaten',)".into(),
            Place::Scroll { room: [a, b], cell: [c, d], health: None } => format!("('scroll', {a}, {b}, {c}, {d})"),
            Place::Scroll { room: [a, b], cell: [c, d], health: Some((byte, left)) } => format!("('scroll', {a}, {b}, {c}, {d}, ({byte}, {left}))"),
            Place::First { room: [a, b], cell: [c, d], player: [e, f] } => format!("('scroll', {a}, {b}, {c}, {d}, {e}, {f})"),
        }
    }

    pub fn room(&self) -> Option<Point> {
        match self {
            Place::Beaten => None,
            Place::Scroll { room, .. } | Place::First { room, .. } => Some(*room),
        }
    }
}

impl Serialize for Place {
    fn serialize<S: Serializer>(&self, to: S) -> Result<S::Ok, S::Error> {
        match self {
            Place::Beaten => json!(["beaten"]),
            Place::Scroll { room, cell, health: None } => json!(["scroll", room[0], room[1], cell[0], cell[1]]),
            Place::Scroll { room, cell, health } => json!(["scroll", room[0], room[1], cell[0], cell[1], health]),
            Place::First { room, cell, player } => json!(["scroll", room[0], room[1], cell[0], cell[1], player[0], player[1]]),
        }
        .serialize(to)
    }
}

impl<'de> Deserialize<'de> for Place {
    fn deserialize<D: Deserializer<'de>>(from: D) -> Result<Self, D::Error> {
        let parts = Vec::<Value>::deserialize(from)?;
        let number = |k: usize| parts[k].as_i64();
        let read = || match (parts.first()?.as_str()?, parts.len()) {
            ("beaten", 1) => Some(Place::Beaten),
            ("scroll", 5 | 6) => {
                let health = parts.get(5).map(|pair| serde_json::from_value(pair.clone())).transpose().ok()?;
                Some(Place::Scroll { room: [number(1)?, number(2)?], cell: [number(3)?, number(4)?], health })
            }
            ("scroll", 7) => Some(Place::First { room: [number(1)?, number(2)?], cell: [number(3)?, number(4)?], player: [number(5)?, number(6)?] }),
            _ => None,
        };
        read().ok_or_else(|| serde::de::Error::custom(format!("not a place the core knows: {parts:?}")))
    }
}

/// What a run says of where its player is (explorers.Settings), and what of its game's profile bears on it.
#[derive(Deserialize)]
pub struct Whereabouts {
    pub cut: i64,
    pub settle_steps: u32,
    player: Vec<usize>,
    y_on_screen: bool,
    x_scrolled: bool,
    /// px of a place's side
    cell: i64,
    position: Option<Model>,
    bosses: Vec<Boss>,
}

#[derive(Deserialize)]
struct Boss {
    room: Point,
    health: usize,
    /// (byte, bits, what they are once he is dead)
    death: Vec<(usize, u8, u8)>,
}

impl Whereabouts {
    pub fn place(&self, camera: Point, scroll: Point, memory: &[u8]) -> Place {
        let mut at = camera;
        for (k, &byte) in self.player.iter().take(2).enumerate() {
            let on_screen = i64::from(memory[byte]);
            let scrolled = self.x_scrolled && (k == 0 || !self.y_on_screen);
            at[k] += if scrolled { (on_screen - scroll[k]).rem_euclid(SCREEN[k]) } else { on_screen };
        }
        let room = at.map(|p| p.div_euclid(ROOM));
        let lives = |boss: &&Boss| boss.room == room && boss.death.iter().any(|&(byte, bits, now)| memory[byte] & bits != now);
        let health = self.bosses.iter().find(lives).map(|boss| (boss.health, memory[boss.health]));
        Place::Scroll { room, cell: at.map(|p| p.div_euclid(self.cell)), health }
    }
}

/// nes.position_of: where a BLOCK-wide place's save stood.
pub fn position_of(place: &Place, scroll: Point) -> Point {
    match place {
        Place::Beaten => scroll,
        Place::Scroll { cell, .. } | Place::First { cell, .. } => [0, 1].map(|k| cell[k] * BLOCK + scroll[k] % BLOCK),
    }
}

pub struct Camera<'a> {
    pub position: Point,
    pub scroll: Point,
    /// Whether a save may be kept there
    pub sure: bool,
    /// The step at which a try that had waited stood far off at once: a game over puts the player somewhere else
    pub respawned_at: Option<i64>,
    /// Looks first seen on this try, or found shared, in that order
    pub new_anchors: Vec<(u32, Option<Point>)>,
    steps: i64,
    by: By<'a>,
    where_: &'a Whereabouts,
}

enum By<'a> {
    Reckoning { settling: u32, still: u32, lost_at: Option<Point> },
    Bytes(Follower<'a>),
}

impl<'a> Camera<'a> {
    pub fn new(where_: &'a Whereabouts, console: &Console, state: &[u8], position: Point) -> Self {
        let by = match &where_.position {
            None => By::Reckoning { settling: 0, still: 0, lost_at: None },
            Some(model) => By::Bytes(Follower {
                model,
                layer: console.bytes(state, &model.layer),
                stands: console.bytes(state, &where_.player),
                arrived: true,
                lost: None,
            }),
        };
        let mut camera = Camera { position, scroll: console.scroll(state), sure: true, respawned_at: None, new_anchors: Vec::new(), steps: -1, by, where_ };
        if matches!(camera.by, By::Bytes(_)) {
            camera.step(console, state, &mut Anchors::default());
        } else {
            camera.steps = 0;
        }
        camera
    }

    /// The game waited (a game over, a title screen, a menu).
    pub fn lose(&mut self) {
        match &mut self.by {
            By::Reckoning { lost_at, .. } if lost_at.is_none() => (*lost_at, self.sure) = (Some(self.position), false),
            By::Bytes(follower) if follower.lost.is_none() => {
                let here = follower.on_the_map(self.position);
                follower.lost = Some(Lost { at: here, stood_at: here, stood_as: follower.stands.clone() });
            }
            _ => {}
        }
    }

    pub fn step(&mut self, console: &Console, state: &[u8], anchors: &mut Anchors) {
        let scroll = console.scroll(state);
        match &mut self.by {
            By::Reckoning { .. } => self.reckon(console, state, scroll, anchors),
            By::Bytes(follower) => {
                let layer = console.bytes(state, &follower.model.layer);
                let stands = console.bytes(state, &self.where_.player);
                follower.arrived = layer == follower.layer && (follower.arrived || stands != follower.stands || stands.is_empty());
                (follower.layer, follower.stands) = (layer, stands);
                let (camera, known) = follower.model.locate(|byte| console.byte(state, byte), scroll);
                let patch = follower.patch();
                self.position = [0, 1].map(|k| camera[k] + patch[k]);
                self.scroll = [0, 1].map(|k| self.position[k].rem_euclid(SCREEN[k]));
                self.sure = known && follower.arrived;
                if self.sure && follower.respawned(self.position) && self.respawned_at.is_none() {
                    self.respawned_at = Some(self.steps);
                }
            }
        }
        self.steps += 1;
    }

    fn reckon(&mut self, console: &Console, state: &[u8], scroll: Point, anchors: &mut Anchors) {
        let By::Reckoning { settling, still, lost_at } = &mut self.by else { return };
        let settle_steps = self.where_.settle_steps;
        if scroll == self.scroll && *settling == 0 && *still >= settle_steps {
            return; // most steps: it stood, and stands
        }
        let settled = *settling == 1;
        if scroll != self.scroll {
            let moves = [0, 1].map(|k| (scroll[k] - self.scroll[k] + SCREEN[k]).rem_euclid(2 * SCREEN[k]) - SCREEN[k]);
            let cut = self.where_.cut;
            for (position, moved) in self.position.iter_mut().zip(moves) {
                // A jump isn't travel: only its remainder keeps position and scroll in step.
                *position += if moved.abs() <= cut { moved } else { (moved + BLOCK / 2).rem_euclid(BLOCK) - BLOCK / 2 };
            }
            (self.scroll, *still) = (scroll, 0);
            if (0..2).any(|k| moves[k].abs() > cut && moves[k].abs() != SCREEN[k]) {
                (*settling, self.sure) = (settle_steps, false);
                return;
            }
        } else {
            *still += 1;
        }
        *settling = settling.saturating_sub(1);
        if settled || (*still == settle_steps && *settling == 0) {
            let was_lost = *lost_at;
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
            match (known, was_lost) {
                (Some(Some(origin)), Some(_)) => (self.position, *lost_at) = ([0, 1].map(|k| origin[k] + scroll[k]), None),
                (_, Some(_)) => {}
                (None, None) => note(Some(corner)),
                (Some(Some(origin)), None) if within_a_screen(origin, corner) => {
                    if settled {
                        self.position = [0, 1].map(|k| origin[k] + scroll[k]);
                    }
                }
                (Some(Some(_)), None) => note(None),
                (Some(None), None) => {}
            }
            if let (Some(before), None, None) = (was_lost, *lost_at, self.respawned_at) {
                self.respawned_at = (!within_a_screen(before, self.position)).then_some(self.steps);
            }
        }
        self.sure = *settling == 0 && lost_at.is_none();
    }
}

fn within_a_screen(a: Point, b: Point) -> bool {
    (0..2).all(|k| (a[k] - b[k]).abs() <= SCREEN[k])
}

/// Which bytes hold the camera's position (game_position.Model).
#[derive(Deserialize, Clone)]
pub struct Model {
    axes: [Option<Axis>; 2],
    layer: Vec<usize>,
}

#[derive(Deserialize, Clone)]
struct Axis {
    page: usize,
    step: i64,
    fine: Option<usize>,
    flag: Option<usize>,
    lead: Vec<(u8, i64)>,
}

impl Model {
    /// (the camera's position without the layer's patch, whether it is known).
    fn locate(&self, byte: impl Fn(usize) -> u8, scroll: Point) -> (Point, bool) {
        let along = |k: usize| {
            let (size, Some(axis)) = (SCREEN[k], &self.axes[k]) else { return (scroll[k] % SCREEN[k], true) };
            let fine = axis.fine.map_or(scroll[k], |fine| i64::from(byte(fine))) % size;
            let mut page = i64::from(byte(axis.page));
            if let Some(flag) = axis.flag {
                page -= axis.lead.iter().filter(|(value, _)| byte(flag) == *value && fine > 0).map(|(_, screens)| axis.step * screens).sum::<i64>();
            }
            if let [Some(across), Some(down)] = &self.axes {
                let tall = across.step.abs().max(down.step.abs());
                if across.page == down.page && axis.step.abs() != tall {
                    page = page.rem_euclid(tall); // one byte holds the row and the column
                }
            }
            (floor_divided(page, axis.step) * size + fine, axis.fine.is_some() || scroll[k] % size == 0)
        };
        let ((x, known_x), (y, known_y)) = (along(0), along(1));
        ([x, y], known_x && known_y)
    }
}

fn floor_divided(a: i64, b: i64) -> i64 {
    a.div_euclid(b) - i64::from(b < 0 && a.rem_euclid(b) != 0)
}

struct Follower<'a> {
    model: &'a Model,
    layer: Vec<u8>,
    stands: Vec<u8>,
    /// The player has moved since the layer changed: a dying one stands still while Zelda's song stops
    arrived: bool,
    lost: Option<Lost>,
}

struct Lost {
    at: Point,
    stood_at: Point,
    stood_as: Vec<u8>,
}

impl Follower<'_> {
    fn patch(&self) -> Point {
        if self.model.layer.is_empty() {
            return [0, 0];
        }
        let number = i64::from(crc32(self.layer.iter().copied()));
        [number % PATCHES * PATCH * SCREEN[0], number / PATCHES % PATCHES * PATCH * SCREEN[1]]
    }

    fn on_the_map(&self, position: Point) -> Point {
        let patch = self.patch();
        [0, 1].map(|k| position[k] - patch[k])
    }

    /// After a wait: whether he stands far off at once. Once he moved on from where he stood, a leap is a door's.
    fn respawned(&mut self, position: Point) -> bool {
        let here = self.on_the_map(position);
        let Some(lost) = &mut self.lost else { return false };
        let leapt = !within_a_screen(here, lost.stood_at) && !within_a_screen(here, lost.at);
        lost.stood_at = here;
        if leapt || self.stands != lost.stood_as {
            self.lost = None;
        }
        leapt
    }
}

/// The background on screen as one number (looks.screen_look).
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

/// The set of sprite tiles on screen as one number: Python's hash of a frozenset of them, as the facts hold it (nes.sprite_look).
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
