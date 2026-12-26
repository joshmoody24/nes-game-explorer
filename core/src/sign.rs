//! What a game's profile says of a moment (game over, a boss's death), as tables of tests in the game's file (games/).
#![forbid(unsafe_code)]
use serde::{Deserialize, Serialize};

#[derive(Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum Sign {
    /// (byte, value, mask): whether the bits of mask are value
    Byte(usize, u8, u8),
    Any(Vec<Sign>),
    All(Vec<Sign>),
    Not(Box<Sign>),
}

impl Sign {
    pub fn never() -> Self {
        Sign::Any(Vec::new())
    }

    pub fn always() -> Self {
        Sign::All(Vec::new())
    }

    pub fn holds(&self, memory: &[u8]) -> bool {
        match self {
            Sign::Byte(byte, value, mask) => memory[*byte] & mask == *value,
            Sign::Any(signs) => signs.iter().any(|sign| sign.holds(memory)),
            Sign::All(signs) => signs.iter().all(|sign| sign.holds(memory)),
            Sign::Not(sign) => !sign.holds(memory),
        }
    }
}
