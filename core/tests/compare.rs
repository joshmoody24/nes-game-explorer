//! Comparisons between sides that are scripts. Alone in its file: a script just written can't be run while another thread starts a program.
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::time::Duration;

use explorer_core::compare::{pairs, Comparison, Counted, Side};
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

fn find(at: u64, mode: u8, square: u8, place: &str) -> String {
    format!(r#"echo '{{"id":2,"at":{at},"place":"{place}","bytes":[{mode},{square}]}}'"#)
}

#[test]
fn it_plays_until_it_is_clear_goes_on_from_known_pairs_and_ends_with_a_side_that_fails() {
    let folder = tempfile::tempdir().unwrap();
    let folder = folder.path();
    let file = folder.join("counted.toml");
    std::fs::write(&file, "playing = [30, 3]\nfound = [80]\n[[stage]]\nname = 'begin'\n[[stage]]\nname = 'late'\nfrom = 'late.starts'\n").unwrap();
    let play = |sides: [Side; 2], known: &str, minutes: f64| {
        let mut out = Vec::new();
        let comparison = Comparison {
            rom: Path::new("a game"),
            sides,
            counted: Counted::read(&file).unwrap(),
            starts: Path::new("a folder"),
            within: 1.25,
            frames: 1000,
        };
        let answers = comparison.play(&mut out, pairs(known).unwrap(), 40, Duration::from_secs_f64(minutes * 60.0));
        (answers, String::from_utf8(out).unwrap())
    };
    let told = folder.join("told");
    let ok = format!("echo \"$*\" >> '{}'", told.display());
    // Square 9 is where it began; 7 was seen out of play first; 8 comes twice, and before that where a try got lost.
    let finds = |at: u64| [find(0, 1, 7, "x"), find(100, 3, 8, "Lost"), find(at, 3, 8, "x"), find(at + 1, 3, 8, "x"), find(900, 3, 9, "x")].join(";");
    let slow = side(folder, "slow", &format!("{ok}; sleep 0.2"), &finds(400));
    let fast = side(folder, "fast", &ok, &finds(200));

    let (answers, out) = play([slow.clone(), fast.clone()], "", 1.0);
    assert_eq!(answers.unwrap(), [Answer::Better; 2], "{out}");
    assert!(out.contains("late            BETTER: 2.00 times as fast (2.00 to 2.00), "), "{out}");
    let last = out.lines().last().unwrap();
    assert!(last.starts_with("BETTER: begin BETTER 2.00 at ") && last.contains(" times the frames a second, late BETTER 2.00 at "), "{out}");
    assert!(
        out.lines().filter_map(|line| line.strip_prefix("pair ")).all(|pair| pair.rsplit(' ').next().unwrap().parse::<f64>().unwrap() > 0.0),
        "{out}"
    );
    let seen = pairs(&out).unwrap();
    let told = std::fs::read_to_string(told).unwrap();
    assert!(seen.len() < 20 && told.lines().count() == 2 * seen.len());
    let games: std::collections::BTreeSet<&str> = told.lines().map(|line| line.split_once("--seed ").unwrap().1).collect();
    assert_eq!(games.len(), seen.len(), "every pair has dice of its own");
    assert!(
        games.contains("40 --frames 1000 --threads 1 --word") && games.contains("41 --frames 1000 --threads 1 --from a folder/late.starts --word"),
        "{told}"
    );

    let (answers, again) = play([slow.clone(), fast.clone()], &out, 1.0);
    assert_eq!((answers.unwrap(), pairs(&again).unwrap().len()), (vec![Answer::Better; 2], 0), "clear already");
    let begin_is_clear: String = (0..9).map(|seed| format!("pair 0 {seed} 0 0\n")).collect();
    let (answers, rest) = play([slow.clone(), fast.clone()], &(begin_is_clear + "pair 1 40 0.7 0\n"), 1.0);
    assert!(
        matches!(answers.unwrap()[..], [Answer::Same, Answer::Better]) && rest.starts_with("pair 1 41 "),
        "only what is open, with the next dice: {rest}"
    );
    assert!(rest.contains("the change did nothing here"), "{rest}");

    assert_eq!(play([fast.clone(), slow.clone()], "", 1.0).0.unwrap(), [Answer::Worse; 2]);
    assert!(play([slow.clone(), fast.clone()], "pair 2 1 0 0\n", 1.0).0.is_err(), "pairs of other stages");
    let noisy: String = (0..24).map(|seed| format!("pair {} {seed} {} 0.7\n", seed % 2, seed / 2 % 2)).collect();
    let (answers, out) = play([slow.clone(), fast.clone()], &noisy, 0.0);
    assert_eq!(answers.unwrap(), [Answer::TooClose; 2]);
    let begin = "begin           TOO CLOSE: 1.65 times as fast (0.88 to 3.08), 12 pairs; not more than 3.08 times faster, not more than 1.13 times slower; 2.01 times";
    assert!(out.contains(begin) && out.lines().last().unwrap().starts_with("TOO CLOSE: "), "{out}");
    let (_, out) = play([slow.clone(), fast.clone()], "pair 0 1 0.5 0\n", 0.0);
    assert!(
        out.contains("begin           TOO CLOSE: 1.65 times as fast (too few pairs for a range), 1 pairs; 1.00 times the frames")
            && !out.contains("did nothing"),
        "{out}"
    );

    let endless = side(folder, "endless", "exec sleep 300", "true");
    let (answers, out) = play([fast.clone(), endless], "", 0.01);
    assert_eq!((answers.unwrap(), pairs(&out).unwrap().len()), (vec![Answer::TooClose; 2], 0), "stopped in time, and nothing made up");

    for failing in [0, 1] {
        let playing = folder.join("playing");
        let _ = std::fs::remove_file(&playing);
        let fails = side(folder, "fails", &format!("until [ -s '{0}' ]; do sleep 0.01; done; echo it is broken; exit 1", playing.display()), "true");
        let mut sides = [fails, side(folder, "plays", &format!("echo $$ >> '{}'; exec sleep 300", playing.display()), "true")];
        sides.rotate_left(failing);
        let error = play(sides, "", 1.0).0.unwrap_err().to_string();
        assert!(error.contains("seed 4") && error.contains("it is broken"), "{error}");
        let processes = std::fs::read_to_string(&playing).unwrap();
        assert!(!processes.lines().any(|process| Path::new("/proc").join(process).exists()), "another game still plays");
    }
}
