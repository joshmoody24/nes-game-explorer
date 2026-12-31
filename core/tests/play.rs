//! The program's commands, as people and scripts give them.
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use explorer_core::file::Stored;
use explorer_core::lines::Id;

fn env(name: &str) -> PathBuf {
    PathBuf::from(std::env::var_os(name).expect("run in the flake's shell"))
}

/// The program, told this, in a folder where it keeps all it makes.
fn explorer(folder: &Path, told: &str) -> Command {
    let mut command = Command::new(env!("CARGO_BIN_EXE_explorer"));
    command.current_dir(folder).env("EXPLORER_HOME", folder).args(told.split_whitespace().map(|word| if word == "ROM" { env("TINY_ROM") } else { word.into() }));
    command
}

/// None: it played. Else what it said was wrong.
fn play(folder: &Path, run: &str, options: &str) -> Option<String> {
    let done = explorer(folder, &format!("play ROM {run} --frames 1 {options}")).output().unwrap();
    (!done.status.success()).then(|| String::from_utf8(done.stderr).unwrap())
}

#[test]
fn a_run_plays_though_its_log_is_on_a_full_disk() {
    let folder = tempfile::tempdir().unwrap();
    let full = || std::fs::File::options().write(true).open("/dev/full").unwrap();
    assert!(explorer(folder.path(), "play ROM run --frames 1").stdout(full()).stderr(full()).status().unwrap().success());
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

#[test]
fn what_a_run_did_is_told_to_whoever_asks() {
    let folder = tempfile::tempdir().unwrap();
    let told = |does: &str, stdin: Stdio| {
        let done = explorer(folder.path(), does).stdin(stdin).output().unwrap();
        assert!(done.status.success(), "{does}: {}", String::from_utf8_lossy(&done.stderr));
        String::from_utf8(done.stdout).unwrap()
    };
    told("play ROM m.run --frames 600000 --threads 4", Stdio::null());
    let world = Stored::read(&folder.path().join("m.run")).unwrap().world;

    let bytes = |options: &str| -> BTreeMap<Id, Vec<u8>> {
        let saves = told(&format!("bytes ROM m.run 770 774 {options}"), Stdio::null());
        let save = |line: &str| { let save: serde_json::Value = serde_json::from_str(line).unwrap(); (Id(save["id"].as_u64().unwrap()), serde_json::from_value(save["bytes"].clone()).unwrap()) };
        saves.lines().map(save).collect()
    };
    let (every, living) = (bytes(""), bytes("--living"));
    assert_eq!(every.len() as u64, world.made);
    assert!(living.keys().copied().eq(world.archive.saves().map(|(id, _)| id)));
    assert!(living.iter().all(|(id, held)| *held == every[id] && held.len() == 2 && held[0] < 12), "her room and her energy: {living:?}");

    let tries = |options: &str| told(&format!("diary m.run {options}"), Stdio::null()).lines().filter(|line| line.contains("\"Tried\"")).count() as u64;
    assert_eq!(tries(""), world.tries);
    assert!((1..world.tries).contains(&tries("--start 1")));
    assert!(told("show ROM m.run", Stdio::null()).contains(&format!("live saves: {}", living.len())));

    let pairs = folder.path().join("pairs");
    std::fs::write(&pairs, "1 4\n1 5\n".repeat(4)).unwrap();
    assert!(told("verdict", std::fs::File::open(pairs).unwrap().into()).starts_with("BETTER"));
}
