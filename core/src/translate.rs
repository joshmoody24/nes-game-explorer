//! A ROM's own code as machine code: the core plays it several times faster than the interpreter does, and to the same states. Its file is made once
//! on each machine: a moment of play shows which code is played, and that is written as C++ and compiled. It is found by what it was made from, so
//! after a change of the ROM, the core or this code an old file is never found again. Made from a commercial ROM, it never goes into the repo.
mod write;

use std::fs::File;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicUsize, Ordering::Relaxed};
use std::time::{Duration, Instant, SystemTime};

use anyhow::{bail, ensure, Context, Result};
use sha2::{Digest, Sha256};

use crate::console::{Console, A, B, DOWN, LEFT, RIGHT, SELECT, UP};
use crate::dice::Dice;
use write::{Profile, WINDOW, WINDOWS};

const LIVES: usize = 80; // played for the profile, each start at least once
const FRAMES_A_LIFE: u32 = 2_500;
const FRAMES_A_STEP: u32 = 4;
const MOST_PROGRAM: usize = 1 << 20; // profile.cpp's
const COMPILERS: usize = 4; // at once: 180 MB each, and runs are held to a memory cap
const FLAGS: [&str; 13] = ["-O2", "-DNDEBUG", "-fPIC", "-shared", "-w", "-fno-access-control", "-fno-exceptions", "-fno-rtti", "-fcf-protection=none",
    "-fno-tree-pre", "-fno-gcse", // these two took half the compiler's time and made nothing faster
    "-x", "c++"];
const MADE_BY: [&str; 5] =
    [include_str!("translate.rs"), include_str!("translate/write.rs"), include_str!("translate/profile.cpp"), include_str!("translate/pieces.h"), include_str!("translate/tables.h")];
const A_WEEK: Duration = Duration::from_secs(7 * 86400);

/// The ROM's translated code for a core, made if it isn't here. played_from: states from which play shows what code to translate.
pub fn made(core: &Path, rom: &Path, played_from: &[Vec<u8>]) -> Result<PathBuf> {
    let mut made_from = Sha256::new();
    for path in [rom, core] {
        made_from.update(Sha256::digest(std::fs::read(path)?));
    }
    MADE_BY.iter().for_each(|text| made_from.update(Sha256::digest(text)));
    let game = rom.file_stem().context("no ROM file")?.to_string_lossy();
    let folder = home()?.join("translated");
    let sum: String = made_from.finalize().iter().take(8).map(|byte| format!("{byte:02x}")).collect();
    let file = folder.join(format!("{game}-{sum}.so"));
    std::fs::create_dir_all(&folder)?;
    let one_maker = File::create(folder.join(format!("{game}.lock")))?;
    one_maker.lock()?; // two runs that start together make it once
    if !file.exists() {
        let began = Instant::now();
        let half_made = file.with_extension("half");
        compile(&write::sources(&program(rom)?, &profile(core, rom, played_from)?), &half_made)?;
        half_made.metadata().and_then(|_| std::fs::rename(&half_made, &file))?; // whole or not at all
        drop_old(&folder, &game, &file)?;
        eprintln!("{} translated in {:.0} s: {}", rom.display(), began.elapsed().as_secs_f64(), file.display());
    }
    File::options().append(true).open(&file)?.set_modified(SystemTime::now())?; // still played: drop_old keeps it
    Ok(file)
}

fn home() -> Result<PathBuf> {
    match std::env::var_os("EXPLORER_HOME") {
        Some(home) => Ok(home.into()),
        None => Ok(std::env::home_dir().context("no home folder")?.join("explorer")),
    }
}

fn drop_old(folder: &Path, game: &str, but: &Path) -> Result<()> {
    for entry in std::fs::read_dir(folder)? {
        let entry = entry?;
        let name = entry.file_name().to_string_lossy().into_owned();
        let of_game = name.strip_suffix(".so").and_then(|name| name.rsplit_once('-')).is_some_and(|(of, _)| of == game);
        if of_game && entry.path() != but && entry.metadata()?.modified()?.elapsed().is_ok_and(|age| age > A_WEEK) {
            std::fs::remove_file(entry.path())?;
        }
    }
    Ok(())
}

/// The ROM file's program: after its header, and what some have between.
fn program(rom: &Path) -> Result<Vec<u8>> {
    let data = std::fs::read(rom)?;
    ensure!(data.starts_with(b"NES\x1a"), "{} is not an NES ROM", rom.display());
    let start = 16 + if data[6] & 4 != 0 { 512 } else { 0 };
    let size = usize::from(data[4]) * 0x4000;
    ensure!((1..=MOST_PROGRAM).contains(&size), "{}: a program of {size} bytes", rom.display());
    Ok(data.get(start..start + size).with_context(|| format!("{} is cut short", rom.display()))?.to_vec())
}

/// What random play from some states went through.
fn profile(core: &Path, rom: &Path, played_from: &[Vec<u8>]) -> Result<Profile> {
    let folder = tempfile::tempdir_in("/dev/shm")?;
    let counting = folder.path().join("profile.so");
    compile(&[include_str!("translate/profile.cpp").into()], &counting)?;
    let mut console = Console::open(core, rom, Some(&counting))?;
    let mut dice = Dice::new(&[0]);
    let button = || [(0, 0), (UP, A), (DOWN, B), (LEFT, SELECT), (RIGHT, A | B)];
    let mut pressed = 0;
    for life in 0..LIVES.max(played_from.len()) {
        console.load(&played_from[life % played_from.len()])?;
        for _ in 0..FRAMES_A_LIFE / FRAMES_A_STEP {
            if dice.chance(0.1) {
                pressed = button()[dice.below(5) as usize].0 | button()[dice.below(5) as usize].1;
            }
            console.hold(pressed, FRAMES_A_STEP);
        }
    }
    let ram = console.memory(&console.now()?)[1].to_vec();
    // The names, types and sizes are profile.cpp's.
    unsafe {
        let [played, jumped] = [c"played", c"jumped"].map(|name| console.of_pieces::<[[u32; MOST_PROGRAM]; WINDOWS]>(name));
        let arrived = console.of_pieces::<[[u8; MOST_PROGRAM]; WINDOWS]>(c"arrived")?;
        Ok(Profile { played: rows(played?), jumped: rows(jumped?), arrived: rows(arrived), ram: ram[..WINDOW].to_vec() })
    }
}

fn rows<T: Copy>(table: &[[T; MOST_PROGRAM]; WINDOWS]) -> [Vec<T>; WINDOWS] {
    table.each_ref().map(|row| row.to_vec())
}

/// One library from C++ texts, compiled side by side against the core's own headers, and sealed as Console::open wants it.
fn compile(sources: &[String], out: &Path) -> Result<()> {
    let headers = PathBuf::from(std::env::var_os("QUICKNES_HEADERS").context("QUICKNES_HEADERS isn't set: the flake's shell sets it (nix develop)")?);
    let folder = tempfile::tempdir_in("/dev/shm")?; // the compiler's own files too: they wore the disk
    let run = |arguments: &mut Command| -> Result<()> {
        let done = arguments.env("TMPDIR", folder.path()).status().context("g++")?;
        if !done.success() {
            bail!("g++ ended with {done}");
        }
        Ok(())
    };
    let object = |k: usize| folder.path().join(format!("{k}.o"));
    let next = AtomicUsize::new(0);
    let compile_some = || -> Result<()> {
        while let Some((k, source)) = Some(next.fetch_add(1, Relaxed)).and_then(|k| Some((k, sources.get(k)?))) {
            let text = folder.path().join(format!("{k}.cpp"));
            std::fs::write(&text, source)?;
            let includes = ["", "nes_emu", "libretro", "libretro/libretro-common/include"].map(|part| format!("-I{}", headers.join(part).display()));
            run(Command::new("g++").args(FLAGS).args(includes).arg("-c").arg(&text).arg("-o").arg(object(k)))?;
        }
        Ok(())
    };
    std::thread::scope(|scope| {
        let compilers: Vec<_> = (0..COMPILERS.min(sources.len())).map(|_| scope.spawn(compile_some)).collect();
        compilers.into_iter().try_for_each(|thread| thread.join().expect("a compiler's thread panicked"))
    })?;
    run(Command::new("g++").arg("-shared").args((0..sources.len()).map(object)).arg("-o").arg(out))?;
    // On the disk before anybody finds it: a half-written one was once loaded, and took its process down.
    let sum = Sha256::digest(std::fs::read(out)?);
    let mut file = File::options().append(true).open(out)?;
    file.write_all(&sum)?;
    Ok(file.sync_all()?)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Ten thousand steps of our own little game (tiny/), and of whatever ROM TEST_ROM names.
    #[test]
    fn translated_code_plays_as_the_interpreter() {
        let core = PathBuf::from(std::env::var_os("QUICKNES_CORE").expect("run in the flake's shell"));
        let tiny = std::env::var_os("TINY_ROM").expect("run in the flake's shell");
        for rom in [Some(tiny), std::env::var_os("TEST_ROM")].into_iter().flatten().map(PathBuf::from) {
            let mut plain = Console::open(&core, &rom, None).unwrap();
            plain.hold(0, 200);
            let start = plain.now().unwrap();
            let home = tempfile::tempdir_in("/dev/shm").unwrap();
            let file = home.path().join("pieces.so");
            compile(&write::sources(&program(&rom).unwrap(), &profile(&core, &rom, &[start]).unwrap()), &file).unwrap();
            let mut fast = Console::open(&core, &rom, Some(&file)).unwrap();
            fast.hold(0, 200);
            let mut dice = Dice::new(&[1]);
            let mut pressed = 0;
            for step in 0..10_000 {
                if dice.chance(0.1) {
                    pressed = dice.below(1 << 9) as u16 & !(1 << 1);
                }
                plain.hold(pressed, FRAMES_A_STEP);
                fast.hold(pressed, FRAMES_A_STEP);
                assert!(plain.now().unwrap() == fast.now().unwrap(), "{} plays apart at step {step}", rom.display());
            }
        }
    }
}
