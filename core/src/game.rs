//! A game as its file says (games/): how to get into it, and the few facts the explorer or its reports know of it.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use anyhow::{bail, ensure, Context, Result};
use serde::{Deserialize, Deserializer};
use serde_json::{json, Value};

use crate::console::{Console, A, B, DOWN, LEFT, RIGHT, SELECT, START, TURBO, UP};
use crate::place::Model;
use crate::player::Player;
use crate::sign::Sign;

const SETTLE_STEPS: u32 = 3; // Metroid's room loads

/// Buttons held for so many frames.
pub type Press = (u16, u32);

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Game {
    /// From the folder the program is run in
    pub rom: PathBuf,
    /// From power-on to the first moment of play
    #[serde(deserialize_with = "presses")]
    pub start: Vec<Press>,
    /// A press and its opposite, by which the player is found
    #[serde(deserialize_with = "opposites")]
    pub across: [u16; 2],
    #[serde(deserialize_with = "opposites")]
    pub up_and_down: [u16; 2],
    #[serde(default = "Sign::never")]
    pub game_over: Sign,
    #[serde(default = "Sign::always")]
    pub alive: Sign,
    #[serde(default)]
    pub milestones: BTreeMap<String, Sign>,
    /// The bytes in which the game keeps the camera's position; without them it is reckoned from the picture's scroll
    pub position: Option<Model>,
    /// For people only: what a save may have
    #[serde(default)]
    pub has: BTreeMap<String, Sign>,
    /// For people only: bytes of which more is further
    #[serde(default)]
    pub most: BTreeMap<String, usize>,
}

impl Game {
    pub fn read(path: &Path) -> Result<Self> {
        let text = std::fs::read_to_string(path).with_context(|| format!("{}", path.display()))?;
        let game: Self = toml::from_str(&text).with_context(|| format!("{}", path.display()))?;
        ensure!(game.rom.exists(), "no ROM at {}, where {} says: ROMs aren't in the repo", game.rom.display(), path.display());
        Ok(game)
    }

    /// The first moment of play, on a console just switched on.
    pub fn begin(&self, console: &mut Console) -> Result<Vec<u8>> {
        self.start.iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
        console.now()
    }

    /// What a new run of it goes by all its life (run::Settings), as its file keeps it. The numbers are the same for every game.
    pub fn settings(&self, player: Option<Player>, odd_tries: bool, goals: bool, saves: usize) -> Value {
        let Player { bytes, scrolled } = player.unwrap_or_default();
        json!({
            "start": self.start,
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
                    "position": self.position,
                    "player": bytes,
                    "x_scrolled": scrolled[0],
                    "y_on_screen": !scrolled[1],
                },
                "game_over": self.game_over,
                "alive": self.alive,
                "milestones": self.milestones.iter().collect::<Vec<_>>(),
            },
        })
    }
}

/// Every direction with every way to hold the action buttons, those again with the action buttons tapped, and last START, which play never
/// presses at random: it pauses most games. SELECT stays in: without it, Metroid's red doors could never be opened.
fn random_presses() -> Vec<u16> {
    let held: Vec<u16> = [0, UP, DOWN, LEFT, RIGHT].iter().flat_map(|way| [0, A, B, A | B, SELECT].map(|action| way | action)).collect();
    let tapped = held.iter().filter(|&press| press & (A | B) != 0).map(|press| press | TURBO);
    held.iter().copied().chain(tapped).chain([START]).collect()
}

/// "A+RIGHT" as buttons, "-" as none.
pub fn buttons(text: &str) -> Result<u16> {
    text.split('+').try_fold(0, |held, name| {
        Ok(held | match name {
            "-" => 0,
            "A" => A,
            "B" => B,
            "SELECT" => SELECT,
            "START" => START,
            "UP" => UP,
            "DOWN" => DOWN,
            "LEFT" => LEFT,
            "RIGHT" => RIGHT,
            _ => bail!("no button is called {name}"),
        })
    })
}

fn presses<'de, D: Deserializer<'de>>(from: D) -> Result<Vec<Press>, D::Error> {
    let press = |text: &String| {
        let (held, frames) = text.split_once(' ').context("a press is \"BUTTONS frames\"")?;
        Ok((buttons(held)?, frames.parse()?))
    };
    Vec::<String>::deserialize(from)?.iter().map(press).collect::<Result<_>>().map_err(serde::de::Error::custom)
}

fn opposites<'de, D: Deserializer<'de>>(from: D) -> Result<[u16; 2], D::Error> {
    let [one, other] = <[String; 2]>::deserialize(from)?;
    Ok([buttons(&one).map_err(serde::de::Error::custom)?, buttons(&other).map_err(serde::de::Error::custom)?])
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_game_file_reads() {
        for file in std::fs::read_dir("../games").unwrap() {
            let path = file.unwrap().path();
            toml::from_str::<Game>(&std::fs::read_to_string(&path).unwrap()).unwrap_or_else(|wrong| panic!("{}: {wrong}", path.display()));
        }
    }

    #[test]
    fn presses_read_as_buttons() {
        assert_eq!(buttons("A+RIGHT").unwrap(), A | RIGHT);
        assert_eq!(buttons("-").unwrap(), 0);
        assert!(buttons("JUMP").is_err());
    }
}
