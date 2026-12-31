//! Where she is: the camera's position in the world, reckoned step by step from the picture's scroll, and the place that makes.
#![forbid(unsafe_code)]
use std::hash::BuildHasher;
use std::sync::Arc;

use rustc_hash::FxBuildHasher;
use serde::{Deserialize, Serialize};

use crate::console::Console;
use crate::dreams::{still_to_go, Level, Pushed};
use crate::game::CELL;
use crate::ground::{Ground, Placed, Seen};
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

impl Whereabouts {
    pub fn place(&self, camera: Point, scroll: Point, memory: &[u8], pushed: &[Pushed]) -> Place {
        let mut at = camera;
        for (k, byte) in (0..2).filter_map(|k| Some((k, self.bytes[k]?))) {
            let value = i64::from(memory[byte]);
            at[k] += if self.scrolled[k] { (value - scroll[k]).rem_euclid(SCREEN[k]) } else { value };
        }
        let room = [0, 1].map(|k| at[k].div_euclid(SCREEN[k]));
        let pushed = still_to_go(pushed, room, memory);
        Place::Scroll { room, cell: at.map(|p| p.div_euclid(CELL)), pushed }
    }
}

/// What a step showed.
enum Sees {
    /// Ground she knows
    Known,
    Nothing,
    /// Ground that none of landings is, as if it had always been at [0, 0]
    Strange(Seen),
    /// Such ground that stands still
    Landed(Ground),
}

/// While what she saw is still there, she goes as the picture slides. Once it is cut she is where that very picture was seen before; if it is among none of landings, nobody knows yet.
pub struct Camera {
    here: Seen,
    landings: Arc<Vec<Seen>>,
    sees: Sees,
}

impl Camera {
    /// position: where who sees ground is known to stand. Its picture has to be shown (Console::shows), or she seems elsewhere when it comes back.
    pub fn new(ground: Ground, position: Point, landings: Arc<Vec<Seen>>) -> Self {
        Camera { here: Seen { ground, position }, landings, sees: Sees::Known }
    }

    /// Where she was last known to be.
    pub fn position(&self) -> Point {
        self.here.position
    }

    /// The picture's scroll there
    pub fn scroll(&self) -> Point {
        self.here.ground.scroll
    }

    /// Whether she is there now, so that a save may be kept.
    pub fn sure(&self) -> bool {
        matches!(self.sees, Sees::Known)
    }

    /// The strange ground that the picture was cut to and stands on.
    pub fn landed(&self) -> Option<&Ground> {
        if let Sees::Landed(ground) = &self.sees { Some(ground) } else { None }
    }

    /// The console has to stand at state.
    pub fn step(&mut self, console: &Console, state: &[u8]) {
        self.sees(console.shows(state).then(|| console.ground(state)));
    }

    fn sees(&mut self, now: Option<Ground>) {
        let Some(now) = now else {
            self.sees = Sees::Nothing;
            return;
        };
        let known = || self.landings.iter().filter_map(|seen| seen.slid_to(&now)).max_by_key(|placed| placed.alike);
        self.sees = if let Some(Placed { position, .. }) = self.here.slid_to(&now).or_else(known) {
            self.here = Seen { ground: now, position };
            Sees::Known
        } else if matches!(&self.sees, Sees::Strange(before) if before.slid_to(&now).is_some_and(|placed| placed.position == before.position)) {
            Sees::Landed(now)
        } else {
            Sees::Strange(Seen { ground: now, position: [0, 0] })
        };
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

    /// A picture 64 tiles across and 60 down that shows a tile of its own nearly everywhere; number: which.
    fn picture(number: u64, scroll: Point) -> Ground {
        Ground::new(scroll, |[column, row], tiles| for (k, tile) in tiles.iter_mut().enumerate() {
            let [x, y] = [(u64::from(column) + k as u64 % 32) % 64, (u64::from(row) + k as u64 / 32) % 60];
            *tile = (FxBuildHasher.hash_one((number, x, y)) >> 32) as u8;
        })
    }

    /// Where the camera stands after each of these pictures, and whether that is sure.
    fn stands(from: Point, shown: &[(u64, Point)]) -> Vec<(Point, bool)> {
        let mut camera = Camera::new(picture(0, from.map(|p| p.rem_euclid(480))), from, Arc::default());
        shown.iter().map(|&(number, scroll)| { camera.sees(Some(picture(number, scroll))); (camera.position(), camera.sure()) }).collect()
    }

    fn slid(from: Point, scrolls: &[Point]) -> Vec<(Point, bool)> {
        stands(from, &scrolls.iter().map(|&scroll| (0, scroll)).collect::<Vec<_>>())
    }

    #[test]
    fn the_camera_goes_as_the_picture_slides() {
        assert_eq!(slid([0, 0], &[[8, 0], [40, 0], [8, 0], [504, 0], [100, 0]]), [([8, 0], true), ([40, 0], true), ([8, 0], true), ([-8, 0], true), ([100, 0], true)]);
        assert_eq!(slid([0, 470], &[[0, 478], [0, 6], [3, 7]]), [([0, 478], true), ([0, 486], true), ([3, 487], true)]);
    }

    #[test]
    fn a_cut_moves_nobody_and_the_old_picture_brings_her_back() {
        let menu = [(1, [128, 0]), (1, [128, 0]), (2, [100, 200]), (0, [128, 120]), (0, [0, 0])];
        assert_eq!(stands([0, 0], &menu), [([0, 0], false), ([0, 0], false), ([0, 0], false), ([-128, -120], true), ([0, 0], true)]);
        let mut camera = Camera::new(picture(0, [0, 0]), [0, 0], Arc::default());
        camera.sees(None);
        assert!(!camera.sure());
    }

    #[test]
    fn she_lands_on_strange_ground_once_it_stands_and_on_known_ground_at_once() {
        let landings = Arc::new(vec![Seen { ground: picture(1, [0, 0]), position: [5120, 0] }]);
        let mut camera = Camera::new(picture(0, [0, 0]), [0, 0], landings);
        let mut sees = |number, scroll| { camera.sees(Some(picture(number, scroll))); (camera.position(), camera.sure(), camera.landed().is_some()) };
        assert_eq!([(2, [0, 0]), (2, [8, 0]), (3, [8, 0]), (3, [8, 0])].map(|(number, scroll)| sees(number, scroll)), [false, false, false, true].map(|landed| ([0, 0], false, landed)));
        assert_eq!(sees(1, [16, 0]), ([5136, 0], true, false));
    }

    #[test]
    fn while_no_picture_is_shown_nobody_knows_where_it_stands() {
        let mut console = crate::console::tests::tiny().1;
        let start = crate::game::enter(&mut console).unwrap();
        let mut camera = Camera::new(console.ground(&start), [0, 0], Arc::default());
        let steps: Vec<_> = (0..60).map(|_| {
            console.hold(crate::console::RIGHT, 4); // on into the next room, which is drawn first
            let (was, state) = (camera.scroll(), console.now().unwrap());
            camera.step(&console, &state);
            (console.shows(&state), camera.sure(), camera.scroll() == was)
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
