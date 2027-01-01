//! Whether she can use up what the goal takes as she stands there: the weapon may be off, or something keeps her from it.
use std::collections::BTreeSet;

use anyhow::Result;
use explorer_core::{console::Console, counts::Hoard, game};

const HELD: u32 = 16; // frames; the press and nothing beside it, as long

pub fn can_use_up(console: &mut Console, state: &[u8], hoard: &Hoard, supplies: &BTreeSet<usize>) -> Result<bool> {
    console.load(state)?;
    console.hold(0, explorer_core::play::FRAMES_PER_STEP); // a button held from before hides the next press
    let free = console.now()?;
    let mut left_by = |press: u16| -> Result<Vec<u8>> {
        console.load(&free)?;
        console.hold(press, HELD);
        console.hold(0, HELD);
        let held = hoard.held(&console.whole_memory(&console.now()?));
        Ok(supplies.iter().map(|&byte| hoard.of_byte(&held, byte)).collect())
    };
    let by_nothing = left_by(0)?;
    for &press in &game::PRESSES[..game::PRESSES.len() - 1] { // as in play, not START
        if left_by(press)?.iter().zip(&by_nothing).any(|(left, plain)| left < plain) { return Ok(true) }
    }
    Ok(supplies.is_empty())
}
