//! Finds the player in a game nobody told us about. A byte that ends otherwise by which switch of the controller was held has to do with the player. Such
//! a byte is pushed, and nothing pressed: her sprites and every copy are written from her true position, so they follow it, and no push of a copy lasts.
#![forbid(unsafe_code)]
use anyhow::Result;
use serde::{Deserialize, Serialize};

use crate::console::{Console, SWITCHES};
use crate::dice::Dice;
use crate::place::SCREEN;

const STEP: u32 = 4; // frames
const SAVES: usize = 150;
const ROAMED: u64 = 300; // steps of random play to a save, at most
const HOLD: u32 = 6; // steps
const PUSH: u8 = 8; // px
const IDLE: u32 = 4; // steps after a push
const STACK: std::ops::Range<usize> = 0x100..0x200;
const SPRITES: usize = 0x200; // the page most games copy to the picture chip: y, tile, looks, x for each of 64
const SPRITE: usize = 4;
const SPRITE_X: usize = 3;
const SPRITE_Y: usize = 0;

/// What tells where the player is.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Whereabouts {
    /// Where the console's own memory holds x, then y; fewer where no byte answers
    pub bytes: Vec<usize>,
    /// Whether each counts on the background, which scrolls, and not on the screen
    pub scrolled: [bool; 2],
}

struct Seeker<'a> {
    console: &'a mut Console,
    saves: Vec<Vec<u8>>,
}

/// moments: of play, at most SAVES of them count.
pub fn find(console: &mut Console, moments: &[Vec<u8>], dice: &mut Dice) -> Result<Whereabouts> {
    let mut saves = Vec::new();
    for moment in moments.iter().cycle().take(SAVES) {
        console.load(moment)?;
        for _ in 0..dice.below(ROAMED) {
            let [one, other] = [(); 2].map(|()| SWITCHES[dice.below(SWITCHES.len() as u64) as usize]);
            console.hold(one | other, STEP);
        }
        saves.push(console.now()?);
    }
    let mut seeker = Seeker { console, saves };
    let followed = seeker.followed()?;
    let most_followed = |axis: usize, taken: Option<usize>| {
        let able = followed.iter().filter(|(byte, sprites)| sprites[axis] > 0 && Some(*byte) != taken);
        able.max_by_key(|(byte, sprites)| (sprites[axis], std::cmp::Reverse(*byte))).map(|(byte, _)| *byte)
    };
    let across = most_followed(0, None);
    let down = across.and_then(|across| most_followed(1, Some(across)));
    let bytes: Vec<usize> = [across, down].into_iter().flatten().collect();
    let scrolled = seeker.scrolled(&bytes)?;
    Ok(Whereabouts { bytes, scrolled })
}

impl Seeker<'_> {
    fn after(&mut self, state: &[u8], buttons: u16, steps: u32) -> Result<Vec<i64>> {
        self.console.load(state)?;
        self.console.hold(buttons, steps * STEP);
        let state = self.console.now()?;
        Ok(self.console.memory(&state)[0].iter().map(|&byte| i64::from(byte)).collect())
    }

    /// The bytes that end otherwise by which switch is held.
    fn answering(&mut self) -> Result<Vec<usize>> {
        let mut answers = Vec::new();
        for state in self.saves.clone() {
            let ends = SWITCHES.into_iter().map(|switch| self.after(&state, switch, HOLD)).collect::<Result<Vec<_>>>()?;
            answers.resize(ends[0].len(), false);
            answers.iter_mut().enumerate().for_each(|(byte, answers)| *answers |= ends.iter().any(|end| end[byte] != ends[0][byte]));
        }
        let written = STACK.start..SPRITES + SPRITE * 64;
        Ok((0..answers.len()).filter(|byte| answers[*byte] && !written.contains(byte)).collect())
    }

    /// How many sprites went along, across and down, when each answering byte was pushed and stayed so.
    fn followed(&mut self) -> Result<Vec<(usize, [usize; 2])>> {
        let mut followed: Vec<(usize, [usize; 2])> = self.answering()?.into_iter().map(|byte| (byte, [0; 2])).collect();
        let at = self.console.memory_pieces()[0].start;
        for state in self.saves.clone() {
            let still = self.after(&state, 0, IDLE)?;
            for (byte, sprites) in &mut followed {
                let mut pushed = state.clone();
                pushed[at + *byte] = pushed[at + *byte].wrapping_add(PUSH);
                let after = self.after(&pushed, 0, IDLE)?;
                let along = |byte: usize| ((after[byte] - still[byte]).rem_euclid(256) - i64::from(PUSH)).abs() <= 1;
                if along(*byte) {
                    let of = |place: usize| (0..64).filter(|sprite| along(SPRITES + sprite * SPRITE + place)).count();
                    *sprites = [sprites[0] + of(SPRITE_X), sprites[1] + of(SPRITE_Y)];
                }
            }
        }
        Ok(followed)
    }

    /// The player's sprite keeps the same distance to the byte in every save, once the byte is read the right way.
    fn scrolled(&mut self, bytes: &[usize]) -> Result<[bool; 2]> {
        let Some(&across) = bytes.first() else { return Ok([false; 2]) };
        let on_screen = |value: u8, scroll: i64, axis: usize, scrolled: bool| if scrolled { (i64::from(value) - scroll).rem_euclid(SCREEN[axis]) } else { i64::from(value) };
        let x = self.steadier(0, |memory, scroll, scrolled| {
            let x = on_screen(memory[across], scroll[0], 0, scrolled);
            nearest(memory, x).map(|sprite| i64::from(sprite[SPRITE_X]) - x)
        });
        let x = x.unwrap_or(true); // the background, when they can't tell
        let Some(&down) = bytes.get(1) else { return Ok([x; 2]) };
        let y = self.steadier(1, |memory, scroll, scrolled| {
            let sprite = nearest(memory, on_screen(memory[across], scroll[0], 0, x))?;
            Some(i64::from(sprite[SPRITE_Y]) - on_screen(memory[down], scroll[1], 1, scrolled))
        });
        Ok([x, y.unwrap_or(x)]) // where the camera barely moved that way, as across
    }

    /// Which reading keeps the steadier gap; None when neither clearly does. Saves whose picture isn't scrolled say nothing: both read the same.
    fn steadier(&self, axis: usize, gap: impl Fn(&[u8], [i64; 2], bool) -> Option<i64>) -> Option<bool> {
        let steadiness = |scrolled: bool| {
            let mut bins = [0; 64]; // 4 px each, and neighbours count together: a gap on an edge counts once
            for state in &self.saves {
                let scroll = self.console.scroll(state);
                if scroll[axis] % SCREEN[axis] != 0 {
                    gap(self.console.memory(state)[0], scroll, scrolled).into_iter().for_each(|gap| bins[(gap.rem_euclid(256) / 4) as usize] += 1);
                }
            }
            (0..64).map(|k| bins[k] + bins[(k + 63) % 64]).max().unwrap_or(0)
        };
        let (raw, scrolled) = (steadiness(false), steadiness(true));
        (4 * raw.max(scrolled) >= 5 * raw.min(scrolled) + 8).then_some(scrolled > raw) // a few odd saves decide nothing
    }
}

/// The sprite on screen nearest to x.
fn nearest(memory: &[u8], x: i64) -> Option<&[u8]> {
    let on_screen = memory[SPRITES..SPRITES + 256].chunks(4).filter(|sprite| sprite[0] < 0xEF);
    on_screen.min_by_key(|sprite| ((i64::from(sprite[3]) - x + 128).rem_euclid(256) - 128).abs())
}
