//! What a game's profile says of a moment (game over, a boss's death), as the table of tests signs.py writes.
#![forbid(unsafe_code)]
use serde::Deserialize;

#[derive(Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Sign {
    /// (byte, value, mask): whether the bits of mask are value
    Byte(usize, u8, u8),
    Any(Vec<Sign>),
    All(Vec<Sign>),
    Not(Box<Sign>),
}

impl Sign {
    pub fn holds(&self, memory: &[u8]) -> bool {
        match self {
            Sign::Byte(byte, value, mask) => memory[*byte] & mask == *value,
            Sign::Any(signs) => signs.iter().any(|sign| sign.holds(memory)),
            Sign::All(signs) => signs.iter().all(|sign| sign.holds(memory)),
            Sign::Not(sign) => !sign.holds(memory),
        }
    }
}
