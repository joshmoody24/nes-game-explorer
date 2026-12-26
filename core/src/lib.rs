//! The explorer's core in Rust. Until it plays whole runs, Python calls its pieces (news.py) or holds them to its own (checks/rust_check.py).
pub mod console;
pub mod dice;
pub mod game;
pub mod keep;
pub mod listening;
pub mod news;
pub mod place;
pub mod play;
pub mod player;
pub mod sign;
pub mod starts;
pub mod tape;
pub mod translate;
pub mod tries;
