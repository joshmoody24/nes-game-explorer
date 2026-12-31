//! A ROM's own code as machine code: the core plays it several times faster than the interpreter does, and to the same states. Code is translated once
//! it was seen played: that is written as C++ and compiled. What was seen of a game is kept on each machine, and grows whenever its runs play much that is
//! new. The translated code is found by what it was made from, so after a change of the ROM, the core or this code an old file is never found again. Made
//! from a commercial ROM, both never go into the repo.
mod write;

use std::fs::File;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering::Relaxed};
use std::sync::Arc;
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant, SystemTime};

use anyhow::{bail, ensure, Context, Result};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::console::{Console, Interpreted, A, B, DOWN, LEFT, RIGHT, SELECT, UP};
use crate::dice::Dice;
use crate::play::FRAMES_PER_STEP;

const LIVES: usize = 80; // of a game nobody played here yet
const FRAMES_A_LIFE: u32 = 2_500;
const COMPILERS: usize = 4; // at once: 180 MB each, and runs are held to a memory cap
const FLAGS: [&str; 13] = ["-O2", "-DNDEBUG", "-fPIC", "-shared", "-w", "-fno-access-control", "-fno-exceptions", "-fno-rtti", "-fcf-protection=none",
    "-fno-tree-pre", "-fno-gcse", // these two took half the compiler's time and made nothing faster
    "-x", "c++"];
const MADE_BY: [&str; 4] = [include_str!("translate.rs"), include_str!("translate/write.rs"), include_str!("translate/pieces.h"), include_str!("translate/tables.h")];
const MOST_PROGRAM: usize = 1 << 20; // that the core counts
const A_WEEK: Duration = Duration::from_secs(7 * 86400);

/// What a file of translated code was made of, and what that took.
#[derive(Clone, Default, Serialize, Deserialize)]
struct Seen {
    played: Interpreted,
    /// Processor seconds that translating it took
    took: f64,
    /// Instructions that the interpreter plays in a processor second
    a_second: f64,
}

impl Seen {
    /// How many of the instructions played it doesn't know.
    fn lacks(&self, played: &Interpreted) -> f64 {
        played.times.iter().filter(|(at, _)| !self.played.times.contains_key(at)).map(|(_, &times)| f64::from(times)).sum()
    }
}

/// Where this machine keeps what it knows of one game.
#[derive(Clone)]
struct Shelf {
    core: PathBuf,
    rom: PathBuf,
    folder: PathBuf,
    /// The ROM file's name, and a sum of what is in it
    game: String,
    of_rom: String,
}

fn sum(parts: &[&[u8]]) -> String {
    let mut sum = Sha256::new();
    parts.iter().for_each(|part| sum.update(Sha256::digest(part)));
    sum.finalize().iter().take(8).map(|byte| format!("{byte:02x}")).collect()
}

impl Shelf {
    fn of(folder: &Path, core: &Path, rom: &Path) -> Result<Self> {
        let game = rom.file_stem().context("no ROM file")?.to_string_lossy().into_owned();
        Ok(Shelf { core: core.into(), rom: rom.into(), folder: folder.into(), game, of_rom: sum(&[&std::fs::read(rom)?]) })
    }

    /// Whoever holds it is the only one who changes what is here.
    fn lock(&self) -> Result<File> {
        Ok(File::create(self.folder.join(format!("{}.lock", self.game)))?)
    }

    fn seen_file(&self) -> PathBuf {
        self.folder.join(format!("{}-{}.seen", self.game, self.of_rom))
    }

    /// None: nothing yet, or what an older program wrote.
    fn seen(&self) -> Option<Seen> {
        rmp_serde::from_slice(&std::fs::read(self.seen_file()).ok()?).ok()
    }

    fn file(&self, seen: &Seen) -> Result<PathBuf> {
        let made_by = MADE_BY.concat();
        let name = sum(&[self.of_rom.as_bytes(), &std::fs::read(&self.core)?, made_by.as_bytes(), &postcard::to_stdvec(&seen.played)?]);
        Ok(self.folder.join(format!("{}-{name}.so", self.game)))
    }

    /// The translated code of what was seen, made if it isn't here. Only for who holds the lock.
    fn translate(&self, mut seen: Seen, compilers: usize, enough: &AtomicBool) -> Result<(PathBuf, Seen)> {
        let file = self.file(&seen)?;
        if !file.exists() {
            let began = Instant::now();
            let half_made = file.with_extension("half");
            compile(&write::sources(&program(&self.rom)?, &seen.played), &half_made, compilers, enough)?;
            let took = began.elapsed().as_secs_f64();
            seen.took = took * compilers as f64;
            self.keep(&seen)?; // first: a file that is there is never made again, so nor would this be
            std::fs::rename(&half_made, &file)?; // whole or not at all
            drop_old(&self.folder, &self.game, &file)?;
            crate::tell(std::io::stderr(), &format!("{} translated in {took:.0} s: {}", self.rom.display(), file.display()));
        }
        Ok((file, seen))
    }

    fn keep(&self, seen: &Seen) -> Result<()> {
        let half_written = self.seen_file().with_extension("half");
        std::fs::write(&half_written, rmp_serde::to_vec_named(seen)?)?;
        Ok(std::fs::rename(&half_written, self.seen_file())?)
    }
}

/// The ROM's translated code for a core, made if it isn't here. first: a state from which play shows what code to translate, if nobody played it here yet.
pub fn made(core: &Path, rom: &Path, first: &[u8]) -> Result<PathBuf> {
    made_in(&home()?.join("translated"), core, rom, first)
}

pub fn made_in(folder: &Path, core: &Path, rom: &Path, first: &[u8]) -> Result<PathBuf> {
    std::fs::create_dir_all(folder)?;
    let shelf = Shelf::of(folder, core, rom)?;
    let ready = shelf.seen().map(|seen| shelf.file(&seen)).transpose()?.filter(|file| file.exists());
    let file = match ready {
        Some(file) => file,
        None => {
            let one_maker = shelf.lock()?;
            one_maker.lock()?; // two runs that start together make it once
            let seen = shelf.seen().map_or_else(|| first_seen(core, rom, first), Ok)?;
            shelf.translate(seen, COMPILERS, &AtomicBool::new(false))?.0
        }
    };
    File::options().append(true).open(&file)?.set_modified(SystemTime::now())?; // still played: drop_old keeps it
    Ok(file)
}

/// Translates what a run plays and its file of translated code lacks, beside the run: as soon as interpreting that took as long as translating did.
pub struct Growth {
    shelf: Shelf,
    /// What the file in use was made of
    known: Seen,
    /// What the interpreter played since then
    lacks: Interpreted,
    making: Option<JoinHandle<Result<(PathBuf, Seen)>>>,
    run_is_over: Arc<AtomicBool>,
}

impl Growth {
    pub fn of(core: &Path, rom: &Path, file: &Path) -> Result<Self> {
        let shelf = Shelf::of(file.parent().context("no file")?, core, rom)?;
        let stored = shelf.seen().map(|seen| Ok::<_, anyhow::Error>((shelf.file(&seen)? == file).then_some(seen))).transpose()?.flatten();
        // Another run made a newer file meanwhile: knowing nothing costs nothing, and brings that one.
        Ok(Growth { shelf, known: stored.unwrap_or_default(), lacks: Interpreted::default(), making: None, run_is_over: Arc::default() })
    }

    /// Told what the interpreter played since the last time; the file to go on with, whenever there is a new one.
    pub fn after(&mut self, played: Vec<Interpreted>) -> Result<Option<PathBuf>> {
        played.into_iter().for_each(|played| self.lacks.add(played));
        if self.making.as_ref().is_some_and(|making| !making.is_finished()) {
            return Ok(None);
        }
        if let Some(making) = self.making.take() {
            let (file, seen) = making.join().expect("a translator's thread panicked")?;
            self.known = seen;
            return Ok(Some(file));
        }
        if self.known.lacks(&self.lacks) > self.known.took * self.known.a_second {
            self.translate()?;
        }
        Ok(None)
    }

    /// Unless another run of the game does just now: its file may have all that this one lacks.
    fn translate(&mut self) -> Result<()> {
        let one_maker = self.shelf.lock()?;
        if one_maker.try_lock().is_ok() {
            let (shelf, lacks, run_is_over) = (self.shelf.clone(), std::mem::take(&mut self.lacks), self.run_is_over.clone());
            self.making = Some(thread::spawn(move || {
                let _one_maker = one_maker;
                let mut seen = shelf.seen().unwrap_or_default();
                if seen.lacks(&lacks) > 0.0 {
                    seen.played.add(lacks);
                }
                shelf.translate(seen, 1, &run_is_over)
            }));
        }
        Ok(())
    }
}

impl Drop for Growth {
    fn drop(&mut self) {
        self.run_is_over.store(true, Relaxed);
        self.making.take().map(JoinHandle::join);
    }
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

/// What random play from there went through.
fn first_seen(core: &Path, rom: &Path, first: &[u8]) -> Result<Seen> {
    program(rom)?; // refuses what the core can't count
    let mut console = Console::open(core, rom, None)?;
    let mut dice = Dice::new(&[0]);
    let button = || [(0, 0), (UP, A), (DOWN, B), (LEFT, SELECT), (RIGHT, A | B)];
    let mut pressed = 0;
    let began = Instant::now();
    for _ in 0..LIVES {
        console.load(first)?;
        for _ in 0..FRAMES_A_LIFE / FRAMES_PER_STEP {
            if dice.chance(0.1) {
                pressed = button()[dice.below(5) as usize].0 | button()[dice.below(5) as usize].1;
            }
            console.hold(pressed, FRAMES_PER_STEP);
        }
    }
    let seconds = began.elapsed().as_secs_f64();
    let played = console.interpreted()?;
    let a_second = played.instructions() / seconds;
    Ok(Seen { played, took: 0.0, a_second })
}

/// One library from C++ texts, compiled side by side against the core's own headers, and sealed as Console::open wants it.
fn compile(sources: &[String], out: &Path, compilers: usize, enough: &AtomicBool) -> Result<()> {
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
            ensure!(!enough.load(Relaxed), "the run was over first");
            let text = folder.path().join(format!("{k}.cpp"));
            std::fs::write(&text, source)?;
            let includes = ["", "nes_emu", "libretro", "libretro/libretro-common/include"].map(|part| format!("-I{}", headers.join(part).display()));
            run(Command::new("g++").args(FLAGS).args(includes).arg("-c").arg(&text).arg("-o").arg(object(k)))?;
        }
        Ok(())
    };
    std::thread::scope(|scope| {
        let compilers: Vec<_> = (0..compilers.min(sources.len())).map(|_| scope.spawn(compile_some)).collect();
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

    fn tiny() -> [PathBuf; 2] {
        ["QUICKNES_CORE", "TINY_ROM"].map(|name| PathBuf::from(std::env::var_os(name).expect("run in the flake's shell")))
    }

    /// Ten thousand steps of our own little game (tiny/), and of whatever ROM TEST_ROM names; the first file knows only the code of a moment, and another
    /// comes in between.
    #[test]
    fn translated_code_plays_as_the_interpreter() {
        let [core, tiny] = tiny();
        for rom in [Some(tiny), std::env::var_os("TEST_ROM").map(PathBuf::from)].into_iter().flatten() {
            let mut plain = Console::open(&core, &rom, None).unwrap();
            plain.hold(0, 200);
            let home = tempfile::tempdir_in("/dev/shm").unwrap();
            let shelf = Shelf::of(home.path(), &core, &rom).unwrap();
            let little = Seen { played: plain.interpreted().unwrap(), ..Seen::default() };
            let first = shelf.translate(little, COMPILERS, &AtomicBool::default()).unwrap().0;
            let mut growth = Growth::of(&core, &rom, &first).unwrap();
            let mut fast = Console::open(&core, &rom, Some(&first)).unwrap();
            fast.hold(0, 200);
            let mut dice = Dice::new(&[1]);
            let mut pressed = 0;
            let mut at_first = 0.0;
            for step in 0..10_000 {
                if dice.chance(0.1) {
                    pressed = dice.below(1 << 9) as u16 & !(1 << 1);
                }
                plain.hold(pressed, FRAMES_PER_STEP);
                fast.hold(pressed, FRAMES_PER_STEP);
                let state = plain.now().unwrap();
                assert!(state == fast.now().unwrap(), "{} plays apart at step {step}", rom.display());
                if step == 5000 {
                    let lacked = fast.interpreted().unwrap();
                    at_first = growth.known.lacks(&lacked);
                    fast = Console::open(&core, &rom, Some(&grown(&mut growth, lacked))).unwrap();
                    fast.load(&state).unwrap();
                }
            }
            let in_the_end = growth.known.lacks(&fast.interpreted().unwrap());
            assert!(in_the_end < at_first / 10.0, "{}: {at_first} unknown instructions interpreted, then {in_the_end}", rom.display());
        }
    }

    /// The next file a run gets that lacks this, if that is anything new.
    fn grown(growth: &mut Growth, lacked: Interpreted) -> PathBuf {
        let mut played = vec![lacked];
        loop {
            if let Some(file) = growth.after(std::mem::take(&mut played)).unwrap() {
                return file;
            }
            assert!(growth.making.is_some(), "it lacks nothing, or couldn't be translated");
            thread::sleep(Duration::from_millis(10));
        }
    }

    fn lacked(times: u32) -> Interpreted {
        Interpreted { times: [((0, 0x1234), times)].into(), ram: Vec::new() }
    }

    fn files(folder: &Path) -> usize {
        std::fs::read_dir(folder).unwrap().filter(|entry| entry.as_ref().unwrap().path().extension().is_some_and(|its| its == "so")).count()
    }

    #[test]
    fn what_a_run_lacks_is_translated_once_and_for_all_runs_when_interpreting_it_took_as_long() {
        let ([core, rom], home) = (tiny(), tempfile::tempdir_in("/dev/shm").unwrap());
        let shelf = Shelf::of(home.path(), &core, &rom).unwrap();
        let mut seen = Seen { played: Interpreted { times: [((0, 0), 1)].into(), ram: Vec::new() }, ..Seen::default() };
        let began = Instant::now();
        let (first, made) = shelf.translate(seen.clone(), COMPILERS, &AtomicBool::default()).unwrap();
        let most = began.elapsed().as_secs_f64() * COMPILERS as f64;
        assert!((most / 2.0..=most).contains(&made.took));
        (seen.took, seen.a_second) = (2.0, 500.0);
        shelf.keep(&seen).unwrap();
        let [mut one, mut other] = [(); 2].map(|()| Growth::of(&core, &rom, &first).unwrap());

        let known = Interpreted { times: [((0, 0), 5000)].into(), ram: Vec::new() };
        for played in [vec![known], vec![lacked(400), lacked(600)]] {
            assert!(one.after(played).unwrap().is_none() && one.making.is_none());
        }
        let second = grown(&mut one, lacked(1));
        assert_eq!(files(home.path()), 2);
        assert!(one.after(vec![lacked(5000)]).unwrap().is_none() && one.making.is_none(), "it is translated");

        let another_makes_one = shelf.lock().unwrap();
        another_makes_one.lock().unwrap();
        assert!(other.after(vec![lacked(1001)]).unwrap().is_none() && other.making.is_none());
        another_makes_one.unlock().unwrap();
        assert_eq!(grown(&mut other, Interpreted::default()), second);
        let mut late = Growth::of(&core, &rom, &first).unwrap();
        assert_eq!(grown(&mut late, lacked(1)), second, "its file was the old one");
        assert_eq!(files(home.path()), 2);
    }

    #[test]
    fn a_run_that_ends_ends_its_translating() {
        let ([core, rom], home) = (tiny(), tempfile::tempdir_in("/dev/shm").unwrap());
        let shelf = Shelf::of(home.path(), &core, &rom).unwrap();
        let mut growth = Growth::of(&core, &rom, &home.path().join("none.so")).unwrap();
        assert!(growth.after(vec![lacked(1)]).unwrap().is_none() && shelf.lock().unwrap().try_lock().is_err());
        drop(growth);
        shelf.lock().unwrap().try_lock().unwrap();
    }

    #[test]
    fn what_could_not_be_translated_leaves_nothing() {
        let ([core, rom], home) = (tiny(), tempfile::tempdir_in("/dev/shm").unwrap());
        let mut growth = Growth::of(&core, &rom, &home.path().join("none.so")).unwrap();
        growth.run_is_over.store(true, Relaxed);
        assert!(growth.after(vec![lacked(1)]).unwrap().is_none());
        while !growth.making.as_ref().unwrap().is_finished() {
            thread::sleep(Duration::from_millis(10));
        }
        assert!(growth.after(Vec::new()).is_err());
        assert_eq!(files(home.path()), 0);
        assert!(Shelf::of(home.path(), &core, &rom).unwrap().seen().is_none());
    }

    #[test]
    fn a_program_larger_than_the_core_counts_is_refused_in_words() {
        let ([core, rom], home) = (tiny(), tempfile::tempdir_in("/dev/shm").unwrap());
        let mut game = std::fs::read(rom).unwrap();
        let program = 16..16 + usize::from(game[4]) * 0x4000;
        let large = game[program.clone()].repeat(2 * MOST_PROGRAM / program.len());
        game[4] = (large.len() / 0x4000) as u8;
        game.splice(program, large);
        let rom = home.path().join("large.nes");
        std::fs::write(&rom, game).unwrap();
        let start = Console::open(&core, &rom, None).unwrap().now().unwrap();
        let refused = made_in(home.path(), &core, &rom, &start).unwrap_err();
        assert!(format!("{refused:#}").contains("a program of 2097152 bytes"), "{refused:#}");
    }

    #[test]
    fn a_game_nobody_played_here_is_translated_once_by_random_play() {
        let ([core, rom], home) = (tiny(), tempfile::tempdir_in("/dev/shm").unwrap());
        let start = Console::open(&core, &rom, None).unwrap().now().unwrap();
        let began = Instant::now();
        let file = made_in(home.path(), &core, &rom, &start).unwrap();
        let took = began.elapsed().as_secs_f64();
        let shelf = Shelf::of(home.path(), &core, &rom).unwrap();
        let seen = shelf.seen().unwrap();
        assert_eq!(shelf.file(&seen).unwrap(), file);
        assert!(file.exists() && seen.played.times.len() > 100);
        let slowest = seen.played.instructions() / (took - seen.took / COMPILERS as f64);
        assert!((slowest..2.0 * slowest).contains(&seen.a_second), "{} a second, at least {slowest}", seen.a_second);
        assert_eq!(made_in(home.path(), &core, &rom, &start).unwrap(), file);
        assert_eq!(files(home.path()), 1);
    }
}
