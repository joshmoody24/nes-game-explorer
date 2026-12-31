//! Where she is: the camera's position in the world, reckoned step by step from the picture's scroll, and the place that makes.
#![forbid(unsafe_code)]
use std::hash::BuildHasher;

use rustc_hash::FxBuildHasher;
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::dreams::{still_to_go, Level, Pushed};
use crate::game::{CELL, LONGEST_SLIDE, SETTLE_STEPS};
use crate::player::Whereabouts;

pub type Point = [i64; 2];

pub const SCREEN: Point = [256, 240]; // px of one name table, and of a room

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
pub enum Place {
    Beaten,
    /// Nobody's place any more: a diary tells the ones after it by their number
    Lost,
    Scroll {
        room: Point,
        cell: Point,
        /// In a room with a number worth moving on, that and how far it still is from its end
        #[serde(rename = "health")] // as files of format 28 call it
        pushed: Option<Level>,
    },
}

/// The px in the middle of a room or a cell, by its number and size
pub fn middle(at: Point, size: Point) -> Point {
    [0, 1].map(|k| at[k] * size[k] + size[k] / 2)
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

/// Its column and row of the world's screens
pub fn screen_of(at: Point) -> Point {
    [0, 1].map(|k| at[k].div_euclid(SCREEN[k]))
}

impl Whereabouts {
    /// Where she stands in the world, to the px
    pub fn stands(&self, camera: Point, scroll: Point, memory: &[u8]) -> Point {
        let mut at = camera;
        for (k, byte) in (0..2).filter_map(|k| Some((k, self.bytes[k]?))) {
            let value = i64::from(memory[byte]);
            at[k] += if self.scrolled[k] { (value - scroll[k]).rem_euclid(SCREEN[k]) } else { value };
        }
        at
    }

    pub fn place(&self, camera: Point, scroll: Point, memory: &[u8], pushed: &[Pushed]) -> Place {
        let at = self.stands(camera, scroll, memory);
        let room = screen_of(at);
        let pushed = still_to_go(pushed, room, memory);
        Place::Scroll { room, cell: at.map(|p| p.div_euclid(CELL)), pushed }
    }
}

pub struct Camera {
    pub position: Point,
    pub scroll: Point,
    /// Position and scroll when the picture last stood or slid
    stood: [Point; 2],
    /// Steps until it does again after a jump
    settling: u32,
}

impl Camera {
    /// position: where the save of state is known to stand. Its picture has to be shown (Console::shows), or she seems elsewhere when it comes back.
    pub fn new(console: &Console, state: &[u8], position: Point) -> Self {
        Self::at(position, console.scroll(state))
    }

    fn at(position: Point, scroll: Point) -> Self {
        Camera { position, scroll, stood: [position, scroll], settling: 0 }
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
        if console.shows(state) {
            self.scrolled_to(console.scroll(state));
        } else {
            self.settling = self.settling.max(SETTLE_STEPS);
        }
    }

    fn scrolled_to(&mut self, scroll: Point) {
        let jumped = (0..2).map(|k| (short_way(scroll[k] - self.scroll[k], 2 * SCREEN[k]).abs(), SCREEN[k])).any(|(moved, turned)| moved > LONGEST_SLIDE && moved != turned);
        self.settling = if self.is_lost() { u32::MAX } else if jumped { self.settling.max(SETTLE_STEPS) } else { self.settling.saturating_sub(1) };
        // A jump counts from where the picture last stood: what a redraw scrolls through on its way is no way she went.
        let [position, from] = if jumped { self.stood } else { [self.position, self.scroll] };
        self.position = [0, 1].map(|k| position[k] + short_way(scroll[k] - from[k], SCREEN[k]));
        self.scroll = scroll;
        if self.sure() {
            self.stood = [self.position, scroll];
        }
    }
}

/// d the short way round. Half a round is as short both ways: it goes d's way, so that there and back comes to nothing.
pub fn short_way(d: i64, round: i64) -> i64 {
    d.signum() * (round / 2 - (round / 2 - d.abs()).rem_euclid(round))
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

    /// Where the camera stands after each of these scrolls, and whether that is sure.
    fn stands(from: Point, scrolls: &[Point]) -> Vec<(Point, bool)> {
        let mut camera = Camera::at(from, from.map(|p| p.rem_euclid(480)));
        scrolls.iter().map(|&scroll| { camera.scrolled_to(scroll); (camera.position, camera.sure()) }).collect()
    }

    #[test]
    fn the_middle_of_a_room_lies_in_it_on_either_side_of_the_start() {
        assert_eq!([[0, 0], [2, 1], [-1, -2]].map(|room| middle(room, SCREEN)), [[128, 120], [640, 360], [-128, -360]]);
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
    fn a_menu_half_a_screen_away_moves_nobody_for_good() {
        for (k, half) in [(0, 128), (1, 120)] {
            for scroll in [half, SCREEN[k] + half] {
                let along = |at: i64| if k == 0 { [at, 7] } else { [7, at] };
                let visit = [[along(0); 5], [along(scroll); 5]].concat();
                assert_eq!(stands(along(scroll), &visit.repeat(10)).last(), Some(&(along(scroll), true)), "at {scroll} along {k}");
            }
        }
    }

    #[test]
    fn who_is_lost_stays_so() {
        let mut camera = Camera::at([0, 0], [0, 0]);
        camera.lose();
        (0..100).for_each(|_| camera.scrolled_to([0, 0]));
        assert!(!camera.sure());
    }

    #[test]
    fn while_no_picture_is_shown_nobody_knows_where_it_stands() {
        let mut console = crate::console::tests::tiny().1;
        let start = crate::game::enter(&mut console).unwrap();
        let mut camera = Camera::new(&console, &start, [0, 0]);
        let steps: Vec<_> = (0..60).map(|_| {
            console.hold(crate::console::RIGHT, 4); // on into the next room, which is drawn first
            let (was, state) = (camera.scroll, console.now().unwrap());
            camera.step(&console, &state);
            (console.shows(&state), camera.sure(), camera.scroll == was)
        }).collect();
        assert!(steps.iter().any(|(shows, ..)| !shows));
        assert!(steps.iter().all(|&(shows, sure, stood)| shows || !sure && stood), "{steps:?}");
        assert!(steps.last().unwrap().1);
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
        let room = |camera: Point| Whereabouts::default().place(camera, [0, 0], &[0, 0], &[]).room();
        for n in [-14, 0, 15] {
            assert_eq!([room([256 * n, 240 * n]), room([256 * n + 255, 240 * n + 239])], [Some([n, n]); 2]);
        }
    }
}
