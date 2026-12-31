//! The explorer: it plays a game from power-on by itself (run.rs) and keeps what it knows in one file (file.rs).
#![cfg_attr(not(test), deny(clippy::print_stdout, clippy::print_stderr))] // on a full disk they end the program: tell
pub mod archive;
pub mod choice;
pub mod clip;
pub mod console;
pub mod counts;
pub mod diary;
pub mod dice;
pub mod dreams;
mod drift;
pub mod fights;
pub mod file;
pub mod game;
pub mod goals;
pub mod hands;
pub mod keep;
pub mod lend;
pub mod lines;
pub mod listening;
mod memory;
pub mod packed;
pub mod place;
pub mod play;
pub mod plan;
pub mod player;
pub mod pool;
pub mod progress;
pub mod roads;
pub mod run;
mod shared;
pub mod show;
pub mod supplies;
pub mod translate;
pub mod turns;
pub mod verdict;
pub mod walk;
pub mod wishes;
pub mod world;

/// A line for people. Whoever plays goes on though nobody can be told.
pub fn tell(mut to: impl std::io::Write, line: &str) {
    let _ = writeln!(to, "{line}");
}
