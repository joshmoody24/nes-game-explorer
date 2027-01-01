//! The program's commands, as people and scripts give them.
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use explorer_core::diary::{Diary, Entry};
use explorer_core::file::Stored;
use explorer_core::goals::{Aim, Goal, Sent};
use explorer_core::lines::Id;
use explorer_core::play::How;
use explorer_core::progress::Progress;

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
fn a_run_goes_on_with_other_dice() {
    let folder = tempfile::tempdir().unwrap();
    assert_eq!(["", "", "--seed 3"].map(|options| play(folder.path(), "run", options)), [None, None, None]);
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

#[test]
fn each_goal_is_told_with_the_tries_that_went_for_it_so_far() {
    let folder = tempfile::tempdir().unwrap();
    let run = folder.path().join("run");
    let goals = [[1, 0], [2, 0]].map(|room| Progress { goal: Goal::Stand(room), ways: Vec::new(), needs: Vec::new(), going: 0, lost: 0, left_out: None, foremost: None, fullest: None });
    let tried = |end: Option<[i64; 2]>| Entry::Tried { start: Id(1), aim: end.map(|end| Aim { end, next: None, first: None, sent: Sent::Nearest { price: 1, missing: 0, shortfall: 0 } }), how: How::Random, frames: 5, came: Vec::new(), presses: Vec::new(), saves: Vec::new(), won: Vec::new() };
    let mut diary = Diary::open(&run, 0).unwrap();
    let told = || Entry::Goals(goals.to_vec());
    [told(), tried(Some([1, 0])), tried(None), tried(Some([3, 0])), tried(Some([1, 0])), told()].into_iter().for_each(|entry| diary.note(entry).unwrap());
    diary.end_block(20).unwrap();
    let lines = |options: &str| -> Vec<serde_json::Value> {
        let done = explorer(folder.path(), &format!("diary run {options}")).output().unwrap();
        assert!(done.status.success(), "{options}: {}", String::from_utf8_lossy(&done.stderr));
        String::from_utf8(done.stdout).unwrap().lines().map(|line| serde_json::from_str(line).unwrap()).collect()
    };
    let tries = |options: &str| lines(options).iter().filter(|line| !line["tries_toward_its_room"].is_null()).map(|line| (line["frames"].clone(), line["tries_toward_its_room"].clone(), line["since"].clone())).collect::<Vec<_>>();
    assert_eq!(tries(""), [(0.into(), vec![0, 0].into(), 0.into()), (20.into(), vec![2, 0].into(), 0.into())]);
    assert_eq!(tries("--room 2,0 --after 1"), [(20.into(), vec![2, 0].into(), 0.into())], "those left out count too");
    assert_eq!(tries("--room -9,0"), []);
}
