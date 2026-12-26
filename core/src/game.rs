//! A game as its file says (games/): how to get into it, and the few facts the explorer or its reports know of it.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

use anyhow::{bail, ensure, Context, Result};
use serde::{Deserialize, Deserializer};

use crate::console::{Console, A, B, DOWN, LEFT, RIGHT, SELECT, START, UP};
use crate::place::Model;
use crate::sign::Sign;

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
