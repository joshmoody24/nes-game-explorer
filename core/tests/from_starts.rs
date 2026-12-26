use std::path::{Path, PathBuf};

use explorer_core::dice::Dice;
use explorer_core::game::Game;
use explorer_core::log::{Packer, Reader, Record};
use explorer_core::player::Player;
use explorer_core::starts::{self, Start};
use explorer_core::{pool, run};

fn of_the_shell(name: &str) -> PathBuf {
    std::env::var_os(name).expect("run in the flake's shell").into()
}

#[test]
fn a_run_begins_from_the_very_states_of_its_file_and_one_that_fails_leaves_no_run() {
    let tiny = Game::read(Path::new("../games/tiny.toml")).unwrap();
    let game = pool::Game { core: of_the_shell("QUICKNES_CORE"), rom: of_the_shell("TINY_ROM"), pieces: None };
    let mut console = game.console().unwrap();
    tiny.begin(&mut console).unwrap();
    let mut dice = Dice::new(&[1]);
    let later: Vec<Start> = (0..5).map(|k| {
        (0..50).for_each(|_| console.hold(1 << (4 + dice.below(4)), 4));
        Start { name: k.to_string(), state: console.now().unwrap(), position: (k > 0).then_some([256 * k, 0]), held: vec![(0, 4)] }
    }).collect();
    let folder = tempfile::tempdir().unwrap();
    let [file, whole, failed] = ["five.starts", "whole.run", "failed.run"].map(|name| folder.path().join(name));
    let settings = tiny.settings(Some(Player { bytes: vec![771, 772], scrolled: [true, false] }), false, 100).to_string();

    starts::write(&file, &later).unwrap();
    run::begin(&whole, &settings, &game, Some(&file)).unwrap();
    let log = Reader::open(&whole).unwrap();
    let mut packer = Packer::new(&log.first().unwrap()).unwrap();
    let mut begun = Vec::new();
    log.replay(|_, record| {
        if let Record::Save(save) = record {
            begun.push((packer.unpack(&save.state)?, save.presses.len()));
        }
        Ok(())
    }).unwrap();
    assert!(begun == later.iter().map(|start| (start.state.clone(), 1)).collect::<Vec<_>>());

    starts::write(&file, &[later[0].clone(), Start { state: vec![0; 9], ..later[1].clone() }]).unwrap();
    assert!(run::begin(&failed, &settings, &game, Some(&file)).is_err());
    assert!(!failed.exists());
}
