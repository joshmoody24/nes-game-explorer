//! Play written down, so that Python and Rust can play the same (checks/rust_check.py writes tapes): a line for each thing done,
//! "load <number of a start>" or "hold <buttons> <frames>".
use anyhow::{bail, Result};

use crate::console::Console;

pub enum Act {
    Load(usize),
    Hold(u16, u32),
}

pub fn read(text: &str) -> Result<Vec<Act>> {
    text.lines()
        .map(|line| match line.split(' ').collect::<Vec<_>>()[..] {
            ["load", start] => Ok(Act::Load(start.parse()?)),
            ["hold", buttons, frames] => Ok(Act::Hold(buttons.parse()?, frames.parse()?)),
            _ => bail!("not a line of a tape: {line}"),
        })
        .collect()
}

/// Plays a tape; after each hold, step sees the state and the memory in it. Returns the frames played.
pub fn play(console: &mut Console, starts: &[Vec<u8>], tape: &[Act], mut step: impl FnMut(&[u8], [&[u8]; 2]) -> Result<()>) -> Result<u64> {
    let mut state = Vec::new();
    let mut played = 0;
    for act in tape {
        match *act {
            Act::Load(start) => console.load(&starts[start])?,
            Act::Hold(buttons, frames) => {
                console.hold(buttons, frames);
                console.save(&mut state)?;
                step(&state, console.memory(&state))?;
                played += u64::from(frames);
            }
        }
    }
    Ok(played)
}
