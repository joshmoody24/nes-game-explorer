//! Whether the game listens to the buttons: a freeze, what was picked up in it, the end; and whether a refill lasts. All are found by playing on from a copy of the moment, and count the frames that cost.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet};

use anyhow::Result;
use rustc_hash::FxHashSet;
use serde::Deserialize;

use crate::console::{Console, A, B, DOWN, LEFT, RIGHT, SELECT, START, UP};
use crate::news::Steps;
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
    listen_every: i64,
    listen_steps: i64,
    long_freeze: i64,
    rise_steps: i64,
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

/// Whether the game ignores input and holds the picture still. A pickup's jingle leaves 2 bytes apart, play 44-469 (Metroid); a door's scroll ignores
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

/// The steps the game, left alone from state, takes to listen again, if it does in time; and the frames that took.
fn listens_again(console: &mut Console, patience: &Patience, state: &[u8]) -> Result<(Option<i64>, u64)> {
    console.load(state)?;
    let mut frames = 0;
    for turn in 1..=patience.listen_steps / patience.listen_every {
        console.hold(0, patience.listen_every as u32 * FRAMES_PER_STEP);
        frames += patience.listen_every as u64 * u64::from(FRAMES_PER_STEP) + patience.probe_frames();
        let here = console.now()?;
        if !frozen(console, patience, &here)? {
            return Ok((Some(turn * patience.listen_every), frames));
        }
    }
    Ok((None, frames))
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
/// 27-36% of the time near one.
pub type WaitsEnd = FxHashSet<Option<Point>>;

/// Whether a try's last step beat the game, and the frames that took. changed: how many bytes that step did (None: the try's first).
pub fn beaten_at_end(console: &mut Console, patience: &Patience, state: &[u8], room: Option<Point>, changed: Option<usize>, waits_end: &mut WaitsEnd) -> Result<(bool, u64)> {
    if changed.is_none_or(|changed| changed > patience.quiet_changes) || waits_end.contains(&room) {
        return Ok((false, 0));
    }
    let (wait, frames) = wait(console, patience, state)?;
    if wait == Wait::Passes && frames > patience.probe_frames() {
        waits_end.insert(room);
    }
    Ok((wait == Wait::Ends, frames))
}

/// What a try picks up: bytes that rose while the game froze, once it listens again by itself.
#[derive(Default)]
pub struct Pickups {
    pub acquired: Vec<(u32, u8)>,
    waiting: Vec<(u32, u8)>,
    frozen_at: i64,
    frozen_since: i64,
    pub probe_frames: u64,
    rose: BTreeMap<i64, Vec<u32>>, // by the step they rose at
}

impl Pickups {
    pub fn step(&mut self, console: &mut Console, patience: &Patience, state: &[u8], step: i64, news: &Steps) -> Result<()> {
        if !news.rose().is_empty() {
            self.rose.insert(step, news.rose().to_vec());
        }
        self.rose.retain(|at, _| step - at < patience.rise_steps);
        if !self.rose.is_empty() && news.changed().len() <= patience.quiet_changes {
            self.probe_frames += patience.probe_frames();
            if frozen(console, patience, state)? {
                if self.waiting.is_empty() {
                    self.frozen_since = step;
                }
                self.frozen_at = step;
                let risen: BTreeSet<u32> = self.rose.values().flatten().copied().collect();
                self.waiting.extend(risen.into_iter().map(|byte| (byte, news.memory()[byte as usize])));
            } else {
                self.decide(news.memory(), step - self.frozen_since >= patience.long_freeze);
            }
            self.rose.clear();
        } else if !self.waiting.is_empty() && step - self.frozen_at >= patience.listen_every {
            self.probe_frames += patience.probe_frames();
            if frozen(console, patience, state)? {
                self.frozen_at = step;
            } else {
                self.decide(news.memory(), step - self.frozen_since >= patience.long_freeze);
            }
        }
        Ok(())
    }

    /// The game listens again after a freeze, a long one or not.
    fn decide(&mut self, memory: &[u8], long: bool) {
        let waited = std::mem::take(&mut self.waiting);
        self.acquired.extend(waited.into_iter().filter(|&(byte, value)| long && memory[byte as usize] == value));
    }

    pub fn end(&mut self, console: &mut Console, patience: &Patience, state: &[u8], step: i64) -> Result<()> {
        if !self.waiting.is_empty() {
            let (idled, frames) = listens_again(console, patience, state)?;
            self.probe_frames += frames;
            let now = console.now()?;
            self.decide(&console.whole_memory(&now), idled.is_some_and(|idled| step + idled - self.frozen_since >= patience.long_freeze));
        }
        Ok(())
    }

    /// Whether a try presses START: the game waits, and not in what may be a pickup's jingle, which START would cut short. A game over waits however long,
    /// so START still comes. What waited is then given up.
    pub fn starts(&mut self, patience: &Patience, idle_steps: u32, step: i64) -> bool {
        let starts = idle_steps >= patience.idle_steps && (self.waiting.is_empty() || step - self.frozen_since >= patience.listen_steps);
        if starts {
            self.waiting.clear();
        }
        starts
    }
}

/// Item bytes that change with no freeze after (a clock, a list that records other events too): no items.
#[derive(Default)]
pub struct ItemsInPlay {
    unexplained: BTreeMap<u32, i64>, // -> the step they changed at
    pub in_play: BTreeSet<u32>,
    pub probe_frames: u64,
}

impl ItemsInPlay {
    pub fn step(&mut self, console: &mut Console, patience: &Patience, state: &[u8], step: i64, changed: Vec<u32>) -> Result<()> {
        self.unexplained.extend(changed.into_iter().filter(|byte| !self.in_play.contains(byte)).map(|byte| (byte, step)));
        if !self.unexplained.is_empty() {
            self.probe_frames += patience.probe_frames();
            if frozen(console, patience, state)? {
                self.unexplained.clear();
            }
            self.in_play.extend(self.unexplained.iter().filter(|(_, &at)| step - at >= patience.rise_steps).map(|(byte, _)| byte));
            self.unexplained.retain(|byte, _| !self.in_play.contains(byte));
        }
        Ok(())
    }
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
            console.load(state)?;
            console.hold(0, patience.settle_steps * FRAMES_PER_STEP);
            let settled = console.now()?;
            let settled = hoard.held(&console.whole_memory(&settled));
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
