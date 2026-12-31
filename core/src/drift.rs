//! Whether a game plays on from a save as if it had never been saved. Only then do a save's buttons lead to it again.
#![forbid(unsafe_code)]
use anyhow::{ensure, Context, Result};

use crate::console::Console;
use crate::dice::Dice;
use crate::game::buttons;
use crate::play::{even_odds, FRAMES_PER_STEP};
use crate::pool::Game;

/// A cartridge whose own memory the core leaves out of its saves
const MMC5: u8 = 5;
const STEPS: usize = 1000;

/// Refuses a game that is seen to drift, played at random from first. One that isn't may still, later on.
pub fn refuse(game: &Game, first: &[u8]) -> Result<()> {
    let rom = std::fs::read(&game.rom).with_context(|| format!("{}", game.rom.display()))?;
    ensure!(rom[6] >> 4 | rom[7] & 0xF0 != MMC5, "this game can't be explored: a save of its cartridge, an MMC5, isn't whole");
    let drifted = first_drift(&mut game.console()?, &mut game.console()?, first, STEPS)?;
    ensure!(drifted.is_none(), "this game can't be explored: saving and loading changed how it plays, after {} steps", drifted.unwrap_or_default());
    Ok(())
}

/// The first step after which the two differ, one played straight on, the other loaded for each step after it was somewhere else.
fn first_drift(straight: &mut Console, loaded: &mut Console, first: &[u8], steps: usize) -> Result<Option<usize>> {
    let dice = &mut Dice::new(&[0]);
    let presses = even_odds(dice, steps).into_iter().zip(even_odds(dice, steps));
    straight.load(first)?;
    let mut state = first.to_vec();
    for (step, (press, elsewhere)) in (1..).zip(presses) {
        for press in [elsewhere, press] {
            loaded.load(&state)?;
            loaded.hold(buttons(press), FRAMES_PER_STEP);
        }
        straight.hold(buttons(press), FRAMES_PER_STEP);
        state = straight.now()?;
        if loaded.now()? != state {
            return Ok(Some(step));
        }
    }
    Ok(None)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::console::tests::{another_tiny, playing};
    use tempfile::NamedTempFile;

    fn of(rom: &NamedTempFile) -> Game {
        Game { core: std::env::var_os("QUICKNES_CORE").unwrap().into(), rom: rom.path().into(), pieces: None }
    }

    fn two(rom: &NamedTempFile) -> [Console; 2] {
        [(); 2].map(|()| of(rom).console().unwrap())
    }

    /// Counts in the cartridge's own memory and copies that into the console's.
    #[rustfmt::skip]
    const COUNTS_IN_CARTRIDGE: [u8; 17] = [
        0xA9, 0x02, 0x8D, 0x04, 0x51, // let it be written
        0xEE, 0x00, 0x5C, 0xAD, 0x00, 0x5C, 0x85, 0x10, 0x4C, 0x05, 0x03, 0x00,
    ];

    #[test]
    fn a_cartridge_that_isnt_saved_whole_drifts_and_is_refused() {
        let rom = another_tiny(|rom| rom[6] = rom[6] & 0x0F | MMC5 << 4);
        let (game, [mut straight, mut loaded]) = (of(&rom), two(&rom));
        let first = playing(&straight.now().unwrap(), &COUNTS_IN_CARTRIDGE);
        assert_eq!(first_drift(&mut straight, &mut loaded, &first, 10).unwrap(), Some(1));
        assert!(refuse(&game, &first).unwrap_err().to_string().contains("MMC5"));
    }

    #[test]
    fn the_sound_chips_interrupt_comes_when_it_would_have_without_a_load() {
        let rom = another_tiny(|rom| rom[16 + 0x7FFE..][..2].copy_from_slice(&[0x80, 0x03])); // where an interrupt leads
        let [mut straight, mut loaded] = two(&rom);
        let switched_on = straight.now().unwrap();
        let mut dice = Dice::new(&[4]);
        let mut any = |things: &[&[u8]]| things[dice.below(things.len() as u64) as usize].to_vec();
        const ANSWER: &[u8] = &[0x2C, 0x15, 0x40]; // BIT $4015
        const BEGIN_ANEW: &[u8] = &[0xA9, 0x00, 0x8D, 0x17, 0x40]; // LDA #0, STA $4017
        for game in 0..60 {
            let wait = [&[0xA2][..], &any(&[&[1], &[7], &[90], &[255]]), &[0xCA, 0xD0, 0xFD]].concat(); // LDX #, DEX, BNE back
            let on = [&[0x58, 0xE6, 0x10][..], &wait, &any(&[&[], &[], ANSWER, BEGIN_ANEW]), &[0x4C, 0x05, 0x03]].concat(); // CLI, INC $10, JMP
            let interrupt = [&[0xE6, 0x11][..], &any(&[&[], ANSWER, ANSWER, BEGIN_ANEW]), &wait, &[0x40]].concat(); // INC $11, RTI
            let mut program = [BEGIN_ANEW, &on].concat();
            program.resize(0x80, 0);
            program.extend(interrupt);
            let first = playing(&switched_on, &program);
            assert_eq!(first_drift(&mut straight, &mut loaded, &first, 50).unwrap(), None, "game {game}: {program:x?}");
        }
    }
}
