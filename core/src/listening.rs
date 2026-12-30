//! Whether the game listens to the buttons: a freeze, the end; and whether a refill lasts. All are found by playing on from a copy of the moment, and count the frames that cost.
#![forbid(unsafe_code)]
use anyhow::Result;
use rustc_hash::FxHashSet;
use serde::Deserialize;

use crate::console::{Console, A, B, DOWN, LEFT, RIGHT, SELECT, START, UP};
use crate::place::Point;
use crate::counts::{Held, Hoard, Kind};
use crate::play::FRAMES_PER_STEP;

const HUNG_CHANGES: usize = 4;

/// The numbers that listening goes by (game.rs).
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Patience {
    pub idle_steps: u32,
    pub settle_steps: u32,
    quiet_changes: usize,
    pub frozen_diff: usize,
    pub frozen_steps: u32,
    beaten_steps: u32,
    start_every: u32,
}

impl Patience {
    pub fn probe_frames(&self) -> u64 {
        u64::from(2 * self.frozen_steps * FRAMES_PER_STEP)
    }
}

pub fn apart(a: &[u8], b: &[u8]) -> usize {
    a.iter().zip(b).filter(|(a, b)| a != b).count()
}

/// How many bytes of memory two different inputs leave apart, and whether the picture moved; puts the game back to state.
pub fn probe(console: &mut Console, patience: &Patience, state: &[u8]) -> Result<(usize, bool)> {
    let mut ends = Vec::new();
    for buttons in [RIGHT, LEFT | A] {
        console.load(state)?;
        console.hold(buttons, patience.frozen_steps * FRAMES_PER_STEP);
        let end = console.now()?;
        ends.push((console.whole_memory(&end), console.scroll(&end)));
    }
    console.load(state)?;
    let before = console.scroll(state);
    Ok((apart(&ends[0].0, &ends[1].0), ends.iter().any(|(_, scroll)| *scroll != before)))
}

/// Whether the game ignores input and holds the picture still. An item's jingle leaves 2 bytes apart, play 44-469 (Metroid); a door's scroll ignores
/// input too, but moves the picture.
pub fn frozen(console: &mut Console, patience: &Patience, state: &[u8]) -> Result<bool> {
    let (apart, moved) = probe(console, patience, state)?;
    Ok(apart <= patience.frozen_diff && !moved)
}

/// Whether START takes the game somewhere: out of a game over, a title, a menu; and the frames that asking took. Puts the game back to state.
pub fn start_leads_on(console: &mut Console, patience: &Patience, state: &[u8]) -> Result<(bool, u64)> {
    let leads = some_differ(console, patience, state, &[0, START].map(|first| [(first, 1), (0, patience.start_every - 1)]))?;
    console.load(state)?;
    Ok((leads, u64::from(2 * patience.start_every * FRAMES_PER_STEP)))
}

/// Whether the game heeds the buttons.
pub fn listens(console: &mut Console, patience: &Patience, state: &[u8]) -> Result<bool> {
    Ok(probe(console, patience, state)?.0 > patience.frozen_diff)
}

/// Whether some of these ways to play on from state ends elsewhere than the first; each way is buttons and how long they are held.
fn some_differ<const N: usize>(console: &mut Console, patience: &Patience, state: &[u8], ways: &[[(u16, u32); N]]) -> Result<bool> {
    let mut ends = Vec::new();
    for way in ways {
        console.load(state)?;
        way.iter().for_each(|&(buttons, steps)| console.hold(buttons, steps * FRAMES_PER_STEP));
        let end = console.now()?;
        ends.push(console.whole_memory(&end));
    }
    Ok(ends[1..].iter().any(|end| apart(end, &ends[0]) > patience.frozen_diff))
}

#[derive(PartialEq)]
enum Wait {
    /// The game listens by itself, now or after a while, or it hangs
    Passes,
    /// START or SELECT changes something, now or after a while: that is being played
    Asks,
    /// The game is beaten: for a long while no button changes anything, START and SELECT among them, and it goes on by itself
    Ends,
}

/// What the game waits for at state, and the frames it took to tell.
fn wait(console: &mut Console, patience: &Patience, state: &[u8]) -> Result<(Wait, u64)> {
    let step = u64::from(FRAMES_PER_STEP);
    let mut frames = 0;
    console.load(state)?;
    let mut waited = 0;
    let last = loop {
        let here = console.now()?;
        frames += patience.probe_frames();
        if probe(console, patience, &here)?.0 > patience.frozen_diff {
            return Ok((Wait::Passes, frames));
        }
        if waited == patience.beaten_steps {
            break here;
        }
        frames += 3 * u64::from(patience.start_every) * step;
        if some_differ(console, patience, &here, &[0, SELECT, START].map(|first| [(first, 1), (0, patience.start_every - 1)]))? {
            return Ok((Wait::Asks, frames));
        }
        waited += patience.start_every;
    };
    let ways = [0, UP, DOWN, LEFT, RIGHT, A, B].map(|button| [(button, patience.frozen_steps), (0, patience.frozen_steps)]);
    frames += ways.len() as u64 * 2 * u64::from(patience.frozen_steps) * step;
    if some_differ(console, patience, &last, &ways)? {
        return Ok((Wait::Passes, frames));
    }
    let moves = moves_by_itself(console, state, patience.beaten_steps * FRAMES_PER_STEP)?;
    Ok((if moves { Wait::Ends } else { Wait::Passes }, frames + u64::from(patience.beaten_steps) * step))
}

/// Whether the game goes on alone: another picture, and more of its memory changed than a hung game's clocks change.
fn moves_by_itself(console: &mut Console, state: &[u8], frames: u32) -> Result<bool> {
    console.load(state)?;
    let picture = console.picture();
    console.hold(0, frames - 2);
    let later = console.picture();
    let end = console.now()?;
    Ok(apart(&console.whole_memory(&end), &console.whole_memory(state)) > HUNG_CHANGES && picture != later)
}

/// Rooms where a try ended ignoring input and the game listened again by itself (an elevator, a jingle): it isn't asked there again, which had cost
/// 27-36% of the time near one. Begun anew each round: such a room may by then be where the game ends.
pub type WaitsEnd = FxHashSet<Option<Point>>;

/// Whether a try's last step beat the game, and the frames that took. changed: how many bytes that step did.
pub fn beaten_at_end(console: &mut Console, patience: &Patience, state: &[u8], room: Option<Point>, changed: usize, waits_end: &mut WaitsEnd) -> Result<(bool, u64)> {
    if changed > patience.quiet_changes || waits_end.contains(&room) {
        return Ok((false, 0));
    }
    let (wait, frames) = wait(console, patience, state)?;
    if wait == Wait::Passes && frames > patience.probe_frames() {
        waits_end.insert(room);
    }
    Ok((wait == Wait::Ends, frames))
}

/// What state holds of hoard once the game was left alone for a moment.
pub fn settled(console: &mut Console, patience: &Patience, state: &[u8], hoard: &Hoard) -> Result<Held> {
    console.load(state)?;
    console.hold(0, patience.settle_steps * FRAMES_PER_STEP);
    Ok(hoard.held(&console.whole_memory(&console.now()?)))
}

/// A proven supply that rises counts only if it is still higher once the game was left alone for a moment. A killing blow wraps Metroid's energy to
/// 990-999 for one step before it reads 0, and a save of that step was the healthiest of its place for good.
pub struct Refills {
    pub trusted: Held,
    pub probe_frames: u64,
}

impl Refills {
    /// Whether a save of state, holding held, may be kept.
    pub fn hold(&mut self, console: &mut Console, patience: &Patience, state: &[u8], held: &[u8], hoard: &Hoard) -> Result<bool> {
        let risen: Vec<usize> = hoard.of(Kind::Proven).filter(|&k| held[k] > self.trusted[k]).collect();
        if !risen.is_empty() {
            let settled = settled(console, patience, state, hoard)?;
            console.load(state)?;
            self.probe_frames += u64::from(patience.settle_steps * FRAMES_PER_STEP);
            if risen.iter().any(|&k| settled[k] <= self.trusted[k]) {
                return Ok(false);
            }
        }
        self.trusted = held.to_vec();
        Ok(true)
    }
}
