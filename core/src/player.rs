//! Finds the player in a game nobody told us about: the bytes that answer the buttons. From saves random play reached, one button is held and,
//! apart from it, its opposite, a short and a longer while. A byte that moves the same way each time, and further the longer the hold, is where
//! the player is, or a copy of it. Which of them is no copy, a push tells: copies are written from the true one, so they follow it.
#![forbid(unsafe_code)]
use anyhow::Result;

use crate::console::{Console, A, B, DOWN, LEFT, RIGHT, UP};
use crate::dice::Dice;

const STEP: u32 = 4; // frames
const SAVES: usize = 150;
const ROAMED: u64 = 300; // steps of random play to a save, at most
const SHORT: u32 = 3; // steps of a hold
const LONG: u32 = 6;
const PUSH: u8 = 8; // px
const PUSHED_IN: usize = 32; // saves
const IDLE: u32 = 4; // steps after a push
const STACK: std::ops::Range<usize> = 0x100..0x200;
const SPRITES: usize = 0x200; // the page most games copy to the picture chip: y, tile, looks, x for each of 64
const SCREEN: [i64; 2] = [256, 240];

#[derive(Default)]
pub struct Player {
    /// Where the console's own memory holds x, then y; fewer where no byte answers
    pub bytes: Vec<usize>,
    /// Whether each counts on the background, which scrolls, and not on the screen
    pub scrolled: [bool; 2],
}

struct Seeker<'a> {
    console: &'a mut Console,
    saves: Vec<Vec<u8>>,
}

pub fn find(console: &mut Console, start: &[u8], axes: [[u16; 2]; 2], dice: &mut Dice) -> Result<Player> {
    let mut saves = Vec::new();
    for _ in 0..SAVES {
        console.load(start)?;
        for _ in 0..dice.below(ROAMED) {
            let one_of = |buttons: [u16; 5], dice: &mut Dice| buttons[dice.below(5) as usize];
            let pressed = one_of([0, UP, DOWN, LEFT, RIGHT], dice) | one_of([0, 0, A, B, A | B], dice);
            console.hold(pressed, STEP);
        }
        saves.push(console.now()?);
    }
    let mut seeker = Seeker { console, saves };
    let mut bytes: Vec<usize> = Vec::new();
    for axis in axes {
        match seeker.byte_of(axis, &bytes)? {
            Some(byte) => bytes.push(byte),
            None => break,
        }
    }
    let scrolled = seeker.scrolled(&bytes)?;
    Ok(Player { bytes, scrolled })
}

impl Seeker<'_> {
    fn after(&mut self, state: &[u8], buttons: u16, steps: u32) -> Result<Vec<i64>> {
        self.console.load(state)?;
        self.console.hold(buttons, steps * STEP);
        let state = self.console.now()?;
        Ok(self.console.memory(&state)[0].iter().map(|&byte| i64::from(byte)).collect())
    }

    /// The byte that answers a press and its opposite, and that others follow when it is pushed.
    fn byte_of(&mut self, [press, opposite]: [u16; 2], known: &[usize]) -> Result<Option<usize>> {
        let (mut agree, mut grew) = (Vec::new(), Vec::new());
        for state in self.saves.clone() {
            let mut moved = |steps| -> Result<Vec<i64>> {
                Ok(self.after(&state, press, steps)?.iter().zip(self.after(&state, opposite, steps)?).map(|(one, other)| one - other).collect())
            };
            let (short, long) = (moved(SHORT)?, moved(LONG)?);
            agree.resize(long.len(), 0);
            grew.resize(long.len(), 0);
            for (byte, (short, long)) in short.into_iter().zip(long).enumerate() {
                agree[byte] += long.signum();
                grew[byte] += i64::from(long.abs() > short.abs());
            }
        }
        let score = |byte: usize| if STACK.contains(&byte) || known.contains(&byte) { 0 } else { agree[byte].abs().min(grew[byte]) };
        let best = (0..agree.len()).map(score).max().unwrap_or(0);
        // The true one can answer less well than its place on screen: it stops at a wall, the camera doesn't. Two thirds named it most often (three games).
        let listed: Vec<usize> = (0..agree.len()).filter(|&byte| score(byte) > 0 && 3 * score(byte) >= 2 * best).collect();
        let mut followed = vec![0; listed.len()];
        let saves = self.saves[..PUSHED_IN].to_vec();
        for state in saves {
            let still = self.after(&state, 0, IDLE)?;
            for (byte, followed) in listed.iter().zip(&mut followed) {
                *followed += self.followers(&state, &still, *byte)?;
            }
        }
        let best = listed.iter().zip(followed).filter(|(_, followed)| *followed > 0);
        Ok(best.max_by_key(|&(&byte, followed)| (followed, score(byte), std::cmp::Reverse(byte))).map(|(&byte, _)| byte))
    }

    /// How many bytes end further along when this one is put there and nothing is pressed; 0 if it doesn't stay there itself. The pushed copies end here.
    fn followers(&mut self, state: &[u8], still: &[i64], byte: usize) -> Result<usize> {
        let mut pushed = state.to_vec();
        let at = self.console.memory_pieces()[0].start + byte;
        pushed[at] = pushed[at].wrapping_add(PUSH);
        let after = self.after(&pushed, 0, IDLE)?;
        let along = |byte: usize| ((after[byte] - still[byte]).rem_euclid(256) - i64::from(PUSH)).abs() <= 1;
        Ok(if along(byte) { (0..after.len()).filter(|&byte| along(byte)).count() } else { 0 })
    }

    /// The player's sprite keeps the same distance to the byte in every save, once the byte is read the right way.
    fn scrolled(&mut self, bytes: &[usize]) -> Result<[bool; 2]> {
        let Some(&across) = bytes.first() else { return Ok([false; 2]) };
        let on_screen = |value: u8, scroll: i64, axis: usize, scrolled: bool| if scrolled { (i64::from(value) - scroll).rem_euclid(SCREEN[axis]) } else { i64::from(value) };
        let x = self.steadier(0, |memory, scroll, scrolled| {
            let x = on_screen(memory[across], scroll[0], 0, scrolled);
            nearest(memory, x).map(|sprite| i64::from(sprite[3]) - x)
        });
        let x = x.unwrap_or(true); // the background, when they can't tell
        let Some(&down) = bytes.get(1) else { return Ok([x; 2]) };
        let y = self.steadier(1, |memory, scroll, scrolled| {
            let sprite = nearest(memory, on_screen(memory[across], scroll[0], 0, x))?;
            Some(i64::from(sprite[0]) - on_screen(memory[down], scroll[1], 1, scrolled))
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
