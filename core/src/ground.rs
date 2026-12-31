//! Whether what she saw a moment ago is still in the picture. If it is, the camera slid; if not, the picture was cut, and the scroll says nothing of where she is now.
#![forbid(unsafe_code)]
use serde::{Deserialize, Serialize};

use crate::place::{short_way, Point, SCREEN};

const TILE: i64 = 8; // px
const TILES: [usize; 2] = [(SCREEN[0] / TILE) as usize, (SCREEN[1] / TILE) as usize];

/// The tiles behind all that moves, as the console keeps them: a bar that stands still while the rest scrolls lies there where it always lay.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Ground {
    pub scroll: Point,
    /// Row by row from the tile at the scroll
    tiles: Vec<u8>,
}

/// Ground that somebody saw, and where the camera stood.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Seen {
    pub ground: Ground,
    pub position: Point,
}

/// Where the camera stands now, and of the tiles that both pictures would show the percentage that is the same.
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Placed {
    pub alike: usize,
    pub position: Point,
}

impl Ground {
    /// tiles: gives those from the tile at a column of 64 and a row of 60 on.
    pub fn new(scroll: Point, tiles: impl FnOnce([u32; 2], &mut [u8])) -> Self {
        let mut ground = Ground { scroll, tiles: vec![0; TILES[0] * TILES[1]] };
        tiles(scroll.map(|at| (at / TILE) as u32), &mut ground.tiles);
        ground
    }

    /// The commonest tile: where both pictures are bare says nothing.
    fn bare(&self) -> u8 {
        let mut times = [0_u16; 256];
        self.tiles.iter().for_each(|&tile| times[usize::from(tile)] += 1);
        (0..=u8::MAX).max_by_key(|&tile| times[usize::from(tile)]).expect("there are tiles")
    }

    /// So many columns and rows of it from that column and row on.
    fn part(&self, [column, row]: [usize; 2], [columns, rows]: [usize; 2]) -> impl Iterator<Item = u8> + '_ {
        self.tiles.chunks(TILES[0]).skip(row).take(rows).flat_map(move |tiles| &tiles[column..][..columns]).copied()
    }
}

impl Seen {
    /// None: most of what both would show is another, so the picture was cut.
    pub fn slid_to(&self, now: &Ground) -> Option<Placed> {
        let was = &self.ground;
        let by = [0, 1].map(|k| short_way(now.scroll[k] / TILE - was.scroll[k] / TILE, TILES[k] as i64));
        let both = [0, 1].map(|k| TILES[k] - by[k].unsigned_abs() as usize);
        let (from, to) = (by.map(|by| by.max(0) as usize), by.map(|by| (-by).max(0) as usize));
        let bare = (was.bare(), now.bare());
        let (same, all) = was.part(from, both).zip(now.part(to, both)).filter(|pair| *pair != bare)
            .fold((0, 0), |(same, all), (was, is)| (same + usize::from(was == is), all + 1));
        let position = [0, 1].map(|k| self.position[k] + by[k] * TILE + now.scroll[k] % TILE - was.scroll[k] % TILE);
        (2 * same >= all).then(|| Placed { alike: (100 * same).checked_div(all).unwrap_or(100), position })
    }
}

/// Where the camera stands by those of seen that look most like now, if more than half of them agree.
pub fn agreed(seen: impl IntoIterator<Item = Placed>) -> Option<Point> {
    let mut placed: Vec<Placed> = seen.into_iter().collect();
    let alike = placed.iter().map(|placed| placed.alike).max()?;
    placed.retain(|placed| placed.alike == alike);
    placed.iter().map(|one| one.position).find(|position| 2 * placed.iter().filter(|its| its.position == *position).count() > placed.len())
}
