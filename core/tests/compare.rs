//! Comparisons between sides that are scripts. Alone in its file: a script just written can't be run while another thread starts a program.
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::time::Duration;

use explorer_core::compare::{rounds, Comparison, Counted, Side};
use explorer_core::verdict::Answer;

/// It is told: play ROM RUN --seed N --frames F --threads 1 [--from FILE] WORDS, and: bytes ROM RUN BYTE...
fn side(folder: &Path, name: &str, play: &str, finds: &str) -> Side {
    let program = folder.join(name);
    let bytes = r#"{"id":1,"at":0,"place":"x","bytes":[3,9]}"#;
    std::fs::write(
        &program,
        format!("#!/bin/sh\nif [ $1 = play ]; then {play}\nelse [ \"$4 $5\" = '30 80' ] || exit 1; echo '{bytes}'; {finds}; fi\n"),
    )
    .unwrap();
    std::fs::set_permissions(&program, PermissionsExt::from_mode(0o700)).unwrap();
    format!("{} --word", program.display()).parse().unwrap()
}

fn find(at: u64, mode: u8, square: u8) -> String {
    format!(r#"echo '{{"id":2,"at":{at},"place":"x","bytes":[{mode},{square}]}}'"#)
}

#[test]
fn it_plays_until_it_is_clear_goes_on_from_known_rounds_and_ends_with_a_side_that_fails() {
    let folder = tempfile::tempdir().unwrap();
    let folder = folder.path();
    let file = folder.join("counted.toml");
    std::fs::write(
        &file,
        "playing = [30, 3]\nfound = [80]\n[[stage]]\nname = 'begin'\nframes = 500\n[[stage]]\nname = 'late'\nframes = 500\nfrom = 'late.starts'\n",
    )
    .unwrap();
    let play = |sides: [Side; 2], known: &str, minutes: f64| {
        let mut out = Vec::new();
        let comparison = Comparison {
            rom: Path::new("a game"),
            sides,
            counted: Counted::read(&file).unwrap(),
            starts: Path::new("a folder"),
            within: 1.25,
            longer: 2,
        };
        let answer = comparison.play(&mut out, rounds(known).unwrap(), 40, Duration::from_secs_f64(minutes * 60.0));
        (answer, String::from_utf8(out).unwrap())
    };
    let told = folder.join("told");
    let ok = format!("echo \"$*\" >> '{}'", told.display());
    // Square 9 is where it began; 7 was seen out of play first; 8 comes twice.
    let finds = |at: u64| [find(0, 1, 7), find(at, 3, 8), find(at + 1, 3, 8), find(900, 3, 9)].join(";");
    let slow = side(folder, "slow", &ok, &finds(400));
    let fast = side(folder, "fast", &ok, &finds(200));

    let (answer, out) = play([slow.clone(), fast.clone()], "", 1.0);
    assert_eq!(answer.unwrap(), Answer::Better, "{out}");
    let seen = rounds(&out).unwrap();
    assert!(seen.len() < 9 && out.lines().last().unwrap().starts_with("BETTER: 2.00 times as fast (2.00 to 2.00)"), "{out}");
    let told = std::fs::read_to_string(told).unwrap();
    assert_eq!(told.lines().count(), 4 * seen.len());
    assert!(
        told.contains("--seed 40 --frames 1000 --threads 1 --word\n")
            && told.contains("--seed 41 --frames 1000 --threads 1 --from a folder/late.starts --word\n"),
        "{told}"
    );

    let (answer, again) = play([slow.clone(), fast.clone()], &out, 1.0);
    assert_eq!((answer.unwrap(), rounds(&again).unwrap().len()), (Answer::Better, 0), "clear already");
    let two: String = out.lines().take(2).map(|line| format!("{line}\n")).collect();
    let (_, rest) = play([slow.clone(), fast.clone()], &two, 1.0);
    let line = |out: &str, n: usize| out.lines().nth(n).unwrap().split(' ').nth(1).unwrap().to_string();
    assert_eq!(line(&rest, 0), line(&out, 2), "the next dice");

    assert_eq!(play([fast.clone(), slow.clone()], "", 1.0).0.unwrap(), Answer::Worse);
    let (answer, out) = play([fast.clone(), fast.clone()], "", 1.0);
    assert!(answer.unwrap() == Answer::Same && out.contains("the change did nothing here"), "{out}");
    assert!(play([slow.clone(), fast.clone()], "round 1 0 0\n", 1.0).0.is_err(), "rounds of other stages");
    let (answer, out) =
        play([slow.clone(), fast.clone()], "round 1 0 0 1\nround 2 0 0 0\nround 3 0 0 1\nround 4 0 0 0\nround 5 0 0 1\nround 6 0 0 0\n", 0.0);
    assert_eq!(answer.unwrap(), Answer::TooClose);
    assert!(out.contains("not more than 2.") && out.contains("times faster and not more than 1."), "{out}");

    for failing in [0, 1] {
        let playing = folder.join("playing");
        let _ = std::fs::remove_file(&playing);
        let fails = side(folder, "fails", &format!("until [ -s '{0}' ]; do sleep 0.01; done; echo it is broken; exit 1", playing.display()), "true");
        let mut sides = [fails, side(folder, "plays", &format!("echo $$ > '{}'; exec sleep 300", playing.display()), "true")];
        sides.rotate_left(failing);
        let error = play(sides, "", 1.0).0.unwrap_err().to_string();
        assert!(error.contains("seed 40, ") && error.contains("it is broken"), "{error}");
        let process = Path::new("/proc").join(std::fs::read_to_string(&playing).unwrap().trim());
        assert!(!process.exists(), "the other side still plays");
    }
}
