//! The way into a game nobody told us anything about, and the numbers every game's run goes by.
#![forbid(unsafe_code)]
use std::collections::BTreeSet;

use anyhow::{bail, Result};
use serde_json::{json, Value};

use crate::console::{Console, Press, A, B, DOWN, LEFT, RIGHT, SELECT, START, SWITCHES, TURBO, UP};
use crate::listening::apart;
use crate::player::Player;

const SETTLE_STEPS: u32 = 3; // Metroid's room loads
const HELD: u32 = 16; // frames a switch is held on the way into play, and then let go
const ANSWERS: usize = 3; // more than a title's: it starts the game, and its cursor moves
const LONGEST_WAY_IN: usize = 1000; // switches: some 9 minutes

/// The first moment of play.
pub fn enter(console: &mut Console) -> Result<Vec<u8>> {
    Ok(way_in(console)?.0)
}

/// From power-on to the first moment of play, always pressing what changes most; that moment, and what was held until then. While the game shows a title,
/// a film or a pause, hardly any switch shows on the picture; in play several do, each in another way.
pub fn way_in(console: &mut Console) -> Result<(Vec<u8>, Vec<Press>)> {
    let mut way = Vec::new();
    for _ in 0..LONGEST_WAY_IN {
        let here = console.now()?;
        let mut after = |switch| -> Result<(Vec<u8>, Vec<u8>)> {
            console.load(&here)?;
            console.hold(switch, HELD);
            console.hold(0, HELD);
            Ok((console.now()?, console.picture()))
        };
        let (untouched, picture) = after(0)?;
        let ends = SWITCHES.into_iter().map(after).collect::<Result<Vec<_>>>()?;
        if ends.iter().map(|(_, shown)| shown).filter(|shown| **shown != picture).collect::<BTreeSet<_>>().len() >= ANSWERS {
            console.load(&untouched)?;
            way.push((0, 2 * HELD));
            return Ok((untouched, way));
        }
        let (switch, (furthest, _)) = SWITCHES.iter().zip(&ends).max_by_key(|(_, (end, _))| apart(end, &untouched)).expect("there are switches");
        console.load(furthest)?;
        way.extend([(*switch, HELD), (0, HELD)]);
    }
    bail!("nothing pressed since power-on led into play")
}

/// What a new run goes by all its life (run::Settings), as its file keeps it.
pub fn settings(player: Player, odd_tries: bool, goals: bool, saves: usize) -> Value {
    json!({
        "budget": saves,
        "goals": goals,
        "rules": {
            "presses": random_presses(),
            "odd_tries": odd_tries,
            "repeat_probability": 0.99, // FINDINGS "Long holds" (Metroid's shafts and long jumps)
            "repeat_spread": 0.09,
            "long_try_share": 0.1, // a pause (an item's jingle, a door) can outlast a normal try
            "long_try_factor": 4,
            "patience": {
                "idle_steps": 30, // a Metroid game over idled at once
                "settle_steps": SETTLE_STEPS,
                "quiet_changes": 24, // Metroid's freezes against its play
                "frozen_diff": 4,
                "frozen_steps": 4,
                // An item's jingle freezes Metroid for some 56 steps and ends by itself; a game over waits for START however long; a door 6 to 12
                "listen_every": 8,
                "listen_steps": 128,
                "long_freeze": 32,
                "rise_steps": 3,
                "beaten_steps": 1000, // the longest wait in play was 272 (elevators, doors, a boss's death); Metroid's ending took 1,504 and more
                "start_every": 8,
            },
            "whereabouts": {
                "cut": 32, // px a step: at 16, falls counted as jumps (FINDINGS "Two tracking bugs")
                "settle_steps": SETTLE_STEPS,
                "cell": 16,
                "player": player,
            },
        },
    })
}

/// Every direction with every way to hold the action buttons, those again with the action buttons tapped, and last START, which play never
/// presses at random: it pauses most games. SELECT stays in: without it, Metroid's red doors could never be opened.
fn random_presses() -> Vec<u16> {
    let held: Vec<u16> = [0, UP, DOWN, LEFT, RIGHT].iter().flat_map(|way| [0, A, B, A | B, SELECT].map(|action| way | action)).collect();
    let tapped = held.iter().filter(|&press| press & (A | B) != 0).map(|press| press | TURBO);
    held.iter().copied().chain(tapped).chain([START]).collect()
}
