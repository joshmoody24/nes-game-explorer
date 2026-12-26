//! The explorer: it plays a game from power-on by itself (run.rs) and writes all it did into one file (log.rs).
pub mod archive;
pub mod choice;
pub mod console;
pub mod counts;
pub mod dice;
pub mod dreams;
pub mod keep;
pub mod listening;
pub mod log;
pub mod news;
pub mod place;
pub mod play;
pub mod pool;
pub mod run;
pub mod sign;
pub mod supplies;
pub mod tape;
pub mod world;

/// Scratch: which variants play (VARIANT, by commas).
pub fn variant(name: &str) -> bool {
    static V: std::sync::OnceLock<Vec<String>> = std::sync::OnceLock::new();
    V.get_or_init(|| std::env::var("VARIANT").unwrap_or_default().split(',').map(String::from).collect()).iter().any(|v| v == name)
}
