//! The play command, as people and scripts give it.
use std::path::{Path, PathBuf};
use std::process::Command;

use explorer_core::console::Console;
use explorer_core::file::Stored;
use explorer_core::starts::{self, Start};

fn env(name: &str) -> PathBuf {
    PathBuf::from(std::env::var_os(name).expect("run in the flake's shell"))
}

/// None: it played. Else what it said was wrong.
fn play(folder: &Path, run: &str, options: &str) -> Option<String> {
    let mut command = Command::new(env!("CARGO_BIN_EXE_explorer"));
    command.current_dir(folder).env("EXPLORER_HOME", folder).args(["play", &env("TINY_ROM").into_os_string().into_string().unwrap(), run, "--frames", "1"]).args(options.split_whitespace());
    let done = command.output().unwrap();
    (!done.status.success()).then(|| String::from_utf8(done.stderr).unwrap())
}

#[test]
fn a_run_that_is_there_refuses_what_it_was_not_begun_with() {
    let folder = tempfile::tempdir().unwrap();
    let mut console = Console::open(&env("QUICKNES_CORE"), &env("TINY_ROM"), None).unwrap();
    for name in ["one", "other"] {
        console.hold(0, 1000);
        starts::write(&folder.path().join(name), None, &[Start { name: name.into(), state: console.now().unwrap(), position: None, held: Vec::new(), length: 0 }]).unwrap();
    }

    let same = "--from one --odd-tries --saves 500";
    assert_eq!(play(folder.path(), "full", same), None);
    assert_eq!(play(folder.path(), "plain", ""), None);
    let was = Stored::read(&folder.path().join("full")).unwrap();
    for (run, options) in [("full", same), ("full", ""), ("full", "--seed 3"), ("plain", "--saves 1000000")] {
        assert_eq!(play(folder.path(), run, options), None, "{run} {options}");
    }
    let is = Stored::read(&folder.path().join("full")).unwrap();
    assert!(is.began == was.began && is.world == was.world);
    for (run, options, wrong) in [
        ("full", "--from other", "this --from,"), ("full", "--saves 499", "not told to keep 499"),
        ("plain", "--from one", "this --from,"), ("plain", "--odd-tries", "this --odd-tries,"), ("plain", "--saves 500", "not told to keep 500"),
    ] {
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
