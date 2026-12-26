//! A race between sides that are scripts. Alone in its file: a script just written can't be run while another thread starts a program.
use std::os::unix::fs::PermissionsExt;
use std::path::Path;

use explorer_core::race::{run, Side};

#[test]
fn a_side_that_fails_ends_the_other_and_the_seeds_before_it_are_told() {
    for failing in [0, 1] {
        let folder = tempfile::tempdir().unwrap();
        let playing = folder.path().join("playing");
        // They are told: play ROM RUN --seed N, and: show ROM RUN --names FILE
        let side = |name: &str, on_seed_2: String| {
            let program = folder.path().join(name);
            std::fs::write(&program, format!("#!/bin/sh\nif [ $1 = show ]; then [ \"$4 $5\" = '--names a file' ] && echo rooms: 3; elif [ $5 = 2 ]; then {on_seed_2}; fi\n")).unwrap();
            std::fs::set_permissions(&program, PermissionsExt::from_mode(0o700)).unwrap();
            Side { name: name.into(), program: program.to_str().unwrap().into(), told: Vec::new() }
        };
        let file = playing.display();
        let mut sides = [side("fails", format!("until [ -s {file} ]; do sleep 0.01; done; exit 1")), side("plays", format!("echo $$ > {file}; exec sleep 300"))];
        sides.rotate_left(failing);
        let mut out = Vec::new();
        let ended = run(&mut out, Path::new("a game"), Some(Path::new("a file")), &sides, &[1, 2, 3], &[], folder.path());
        assert!(ended.unwrap_err().to_string().contains("seed 2"));
        let process = Path::new("/proc").join(std::fs::read_to_string(&playing).unwrap().trim());
        assert!(!process.exists(), "the other side still plays");
        let told = String::from_utf8(out).unwrap();
        assert!(told.contains("seed 1") && told.contains("3 | 3") && !told.contains("seed 2"), "{told}");
    }
}
