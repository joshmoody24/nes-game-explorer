//! Where she is: the camera's position in the world, reckoned step by step from the picture's scroll, and the place that makes.
#![forbid(unsafe_code)]
use std::hash::BuildHasher;

use rustc_hash::FxBuildHasher;
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::dreams::{level, Pushed, Level};
use crate::player::Player;

pub type Point = [i64; 2];

pub const SCREEN: Point = [256, 240]; // px of one name table, and of a room

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
pub enum Place {
    Beaten,
    /// Nobody can say, since the game waited. Never kept, but what she holds there tells what lasts: a game over undoes what no item is
    Lost,
    Scroll {
        room: Point,
        cell: Point,
        /// In a room with a number worth moving on, that and how far it still is from its end
        #[serde(rename = "health")] // as files of format 28 call it
        pushed: Option<Level>,
    },
}

impl Place {
    pub fn room(&self) -> Option<Point> {
        match self {
            Place::Beaten | Place::Lost => None,
            Place::Scroll { room, .. } => Some(*room),
        }
    }

    pub fn plain(self) -> Self {
        match self {
            Place::Beaten | Place::Lost => self,
            Place::Scroll { room, cell, .. } => Place::Scroll { room, cell, pushed: None },
        }
    }
}

/// What a run goes by to say where its player is.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Whereabouts {
    pub cut: i64,
    pub settle_steps: u32,
    player: Player,
    /// px of a place's side
    cell: i64,
}

impl Whereabouts {
    pub fn place(&self, camera: Point, scroll: Point, memory: &[u8], pushed: &[Pushed]) -> Place {
        let mut at = camera;
        for (k, &byte) in self.player.bytes.iter().enumerate() {
            let value = i64::from(memory[byte]);
            at[k] += if self.player.scrolled[k] { (value - scroll[k]).rem_euclid(SCREEN[k]) } else { value };
        }
        let room = [0, 1].map(|k| at[k].div_euclid(SCREEN[k]));
        let pushed = level(pushed, room, memory);
        Place::Scroll { room, cell: at.map(|p| p.div_euclid(self.cell)), pushed }
    }
}

pub struct Camera<'a> {
    pub position: Point,
    pub scroll: Point,
    /// Position and scroll when the picture last stood or slid
    stood: [Point; 2],
    /// Steps until it does again after a jump
    settling: u32,
    where_: &'a Whereabouts,
}

impl<'a> Camera<'a> {
    /// position: where the save of state is known to stand.
    pub fn new(where_: &'a Whereabouts, console: &Console, state: &[u8], position: Point) -> Self {
        Self::at(where_, position, console.scroll(state))
    }

    fn at(where_: &'a Whereabouts, position: Point, scroll: Point) -> Self {
        Camera { position, scroll, stood: [position, scroll], settling: 0, where_ }
    }

    /// Whether a save may be kept there.
    pub fn sure(&self) -> bool {
        self.settling == 0
    }

    /// The game waited (a game over, a title screen, a menu), and nothing says where it goes on.
    pub fn lose(&mut self) {
        self.settling = u32::MAX;
    }

    pub fn is_lost(&self) -> bool {
        self.settling == u32::MAX
    }

    pub fn step(&mut self, console: &Console, state: &[u8]) {
        self.scrolled_to(console.scroll(state));
    }

    fn scrolled_to(&mut self, scroll: Point) {
        let jumped = (0..2).map(|k| (short_way(scroll[k] - self.scroll[k], 2 * SCREEN[k]).abs(), SCREEN[k])).any(|(moved, turned)| moved > self.where_.cut && moved != turned);
        self.settling = if self.is_lost() { u32::MAX } else if jumped { self.settling.max(self.where_.settle_steps) } else { self.settling.saturating_sub(1) };
        // A jump counts from where the picture last stood: what a redraw scrolls through on its way is no way she went.
        let [position, from] = if jumped { self.stood } else { [self.position, self.scroll] };
        self.position = [0, 1].map(|k| position[k] + short_way(scroll[k] - from[k], SCREEN[k]));
        self.scroll = scroll;
        if self.sure() {
            self.stood = [self.position, scroll];
        }
    }
}

/// d the short way round.
pub fn short_way(d: i64, round: i64) -> i64 {
    (d + round / 2).rem_euclid(round) - round / 2
}

/// The set of sprite tiles on screen as one number.
pub fn sprite_look(memory: &[u8]) -> i64 {
    let mut shown = [false; 256];
    memory[0x200..0x300].as_chunks::<4>().0.iter().filter(|sprite| sprite[0] < 0xEF).for_each(|sprite| shown[usize::from(sprite[1])] = true);
    FxBuildHasher.hash_one(shown) as i64
}

#[cfg(test)]
mod tests {
    use super::*;

    fn whereabouts() -> Whereabouts {
        Whereabouts { cut: 32, settle_steps: 3, player: Player { bytes: vec![0, 1], scrolled: [false; 2] }, cell: 16 }
    }

    /// Where the camera stands after each of these scrolls, and whether that is sure.
    fn stands(from: Point, scrolls: &[Point]) -> Vec<(Point, bool)> {
        let here = whereabouts();
        let mut camera = Camera::at(&here, from, from.map(|p| p.rem_euclid(480)));
        scrolls.iter().map(|&scroll| { camera.scrolled_to(scroll); (camera.position, camera.sure()) }).collect()
    }

    #[test]
    fn the_camera_goes_as_the_picture_slides() {
        assert_eq!(stands([0, 0], &[[8, 0], [40, 0], [8, 0], [504, 0]]), [([8, 0], true), ([40, 0], true), ([8, 0], true), ([-8, 0], true)]);
        assert_eq!(stands([0, 470], &[[0, 478], [0, 6]]), [([0, 478], true), ([0, 486], true)]);
        assert_eq!(stands([0, 0], &[[256, 240]]), [([0, 0], true)], "the other name table");
    }

    #[test]
    fn a_redraw_that_scrolls_about_moves_nobody() {
        let redrawn = stands([0, 0], &[[100, 0], [200, 90], [0, 0], [0, 0], [0, 0], [0, 0]]);
        assert_eq!(redrawn.iter().map(|(_, sure)| *sure).collect::<Vec<_>>(), [false, false, false, false, false, true]);
        assert_eq!(redrawn[5].0, [0, 0]);
    }

    #[test]
    fn a_slide_that_begins_by_turning_to_the_other_table_loses_nothing() {
        for px in [16, 32] {
            for k in [0, 1] {
                let along = |at: i64| if k == 0 { [at, 0] } else { [0, at] };
                let slid: Vec<Point> = [0].into_iter().chain((0..=(SCREEN[k] - 1) / px).rev().map(|n| n * px)).map(along).collect();
                assert_eq!(stands(along(SCREEN[k]), &slid).last(), Some(&([0, 0], true)), "{px} px a step along {k}");
            }
        }
    }

    #[test]
    fn who_is_lost_stays_so() {
        let here = whereabouts();
        let mut camera = Camera::at(&here, [0, 0], [0, 0]);
        camera.lose();
        (0..100).for_each(|_| camera.scrolled_to([0, 0]));
        assert!(!camera.sure());
    }

    #[test]
    fn a_look_is_which_tiles_the_screen_shows_not_where_or_how_often() {
        let look = |sprites: &[[u8; 2]]| {
            let mut memory = vec![0xFF; 0x800];
            sprites.iter().zip(memory[0x200..].as_chunks_mut::<4>().0).for_each(|([y, tile], sprite)| sprite[..2].copy_from_slice(&[*y, *tile]));
            sprite_look(&memory)
        };
        assert_eq!(look(&[[9, 1], [20, 7]]), look(&[[0xEE, 7], [30, 1], [40, 7], [0xEF, 2]]));
        assert_eq!([vec![], vec![[9, 1]], vec![[9, 7]], vec![[9, 1], [9, 7]]].map(|sprites| look(&sprites)).into_iter().collect::<std::collections::BTreeSet<_>>().len(), 4);
    }

    #[test]
    fn a_room_is_one_screen() {
        let here = whereabouts();
        let room = |camera: Point| here.place(camera, [0, 0], &[0, 0], &[]).room();
        for n in [-14, 0, 15] {
            assert_eq!([room([256 * n, 240 * n]), room([256 * n + 255, 240 * n + 239])], [Some([n, n]); 2]);
        }
    }
}
