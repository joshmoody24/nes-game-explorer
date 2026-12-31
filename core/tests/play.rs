//! The play command, as people and scripts give it.
use std::path::{Path, PathBuf};
use std::process::Command;

use explorer_core::file::Stored;

fn env(name: &str) -> PathBuf {
    PathBuf::from(std::env::var_os(name).expect("run in the flake's shell"))
}

/// None: it played. Else what it said was wrong.
fn play(folder: &Path, run: &str, options: &str) -> Option<String> {
    let done = command(folder, run, options).output().unwrap();
    (!done.status.success()).then(|| String::from_utf8(done.stderr).unwrap())
}

fn command(folder: &Path, run: &str, options: &str) -> Command {
    let mut command = Command::new(env!("CARGO_BIN_EXE_explorer"));
    command.current_dir(folder).env("EXPLORER_HOME", folder).args(["play", &env("TINY_ROM").into_os_string().into_string().unwrap(), run, "--frames", "1"]).args(options.split_whitespace());
    command
}

#[test]
fn a_run_plays_though_its_log_is_on_a_full_disk() {
    let folder = tempfile::tempdir().unwrap();
    let full = || std::fs::File::options().write(true).open("/dev/full").unwrap();
    assert!(command(folder.path(), "run", "").stdout(full()).stderr(full()).status().unwrap().success());
    assert!(Stored::read(&folder.path().join("run")).unwrap().world.frames > 0);
}

#[test]
fn a_run_that_is_there_refuses_what_it_was_not_begun_with() {
    let folder = tempfile::tempdir().unwrap();
    let there = |run: &str| Stored::read(&folder.path().join(run)).unwrap();
    assert_eq!(["full", "plain"].map(|run| play(folder.path(), run, if run == "full" { "--saves 500" } else { "" })), [None, None]);
    let was = there("full");
    for (run, options) in [("full", "--saves 500"), ("full", ""), ("full", "--seed 3"), ("plain", "--saves 1000000")] {
        assert_eq!(play(folder.path(), run, options), None, "{run} {options}");
    }
    assert!(there("full").began == was.began && there("full").world == was.world);
    for (run, options, wrong) in [("full", "--saves 499", "not told to keep 499"), ("plain", "--saves 500", "not told to keep 500")] {
        let before = std::fs::read(folder.path().join(run)).unwrap();
        let said = play(folder.path(), run, options).unwrap_or_else(|| panic!("{run} went on with {options}"));
        assert!(said.contains(wrong), "{said}");
        assert!(std::fs::read(folder.path().join(run)).unwrap() == before);
    }
}

#[test]
fn a_run_that_goes_on_can_be_given_room_for_more_saves_for_good() {
    let folder = tempfile::tempdir().unwrap();
    assert_eq!(play(folder.path(), "run", "--saves 500"), None);
    assert_eq!(play(folder.path(), "run", "--saves 600"), None);
    assert_eq!(play(folder.path(), "run", ""), None);
    let said = play(folder.path(), "run", "--saves 599").expect("it holds no fewer than before");
    assert!(said.contains("may hold 600 saves"), "{said}");
}
