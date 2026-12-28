//! `explorer clip`: a save's buttons played again, the last of them as a video with sound: from switching on, if all is asked for.
#![deny(unsafe_code)]
use std::fs::File;
use std::io::{BufWriter, Write};
use std::path::Path;
use std::process::{Child, Command, Stdio};

use anyhow::{ensure, Context, Result};
use tempfile::TempDir;

use crate::console::{Console, Press, FRAMES_A_SECOND, PICTURE_WIDTH, SAMPLES_A_SECOND};
use crate::file::Stored;
use crate::game::way_in;
use crate::lines::Id;
use crate::packed::Packer;
use crate::play::FRAMES_PER_STEP;
use crate::pool::Game;
use crate::run::Settings;

const LARGER: usize = 3; // times the console's own picture
/// Our choice for every game, as nobody can tell when an ending is over: credits may go round for ever. The last words of Metroid's stand after 2 minutes.
const AFTER_THE_END: Press = (0, 5 * 60 * 60);

/// save: a living one, or one on the way to one; if it beat the game, the film goes on after it. Refuses a replay that ends anywhere but in a living save.
pub fn film(stored: Stored, game: &Game, save: Id, seconds: f64, video: &Path) -> Result<()> {
    let console = &mut game.console()?;
    let Way { begin, held: way, switched_on } = way(&stored, console, save)?;
    let mut packer = Packer::new(&stored.began.first)?;
    let (comes_to, beat_the_game) = (stored.sum(save), stored.world.beaten == Some(save));
    drop(stored);
    give_back_memory();

    let until_the_save = way.iter().rev().scan(0, |frames, press| { *frames += press.1; Some(*frames) });
    let filmed = until_the_save.take_while(|&frames| f64::from(frames) <= seconds * FRAMES_A_SECOND).count();
    let (before, last) = way.split_at(way.len() - filmed);
    if before.is_empty() && !switched_on {
        println!("nobody knows the buttons from switching on to where the film begins");
    }
    console.load(&begin)?;
    before.iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
    let mut reel = Reel::new()?;
    last.iter().try_for_each(|&press| reel.take(console, press))?;
    let came_to = packer.pack(&console.now()?)?.sum();
    ensure!(comes_to.is_none_or(|sum| sum == came_to), "the buttons of save {} led somewhere else", save.0);
    if beat_the_game {
        reel.take(console, AFTER_THE_END)?;
    }
    reel.join(video)
}

/// What was dropped is the system's again: else the C library keeps the gigabytes of a run just played, and a long film needs some of its own.
#[allow(unsafe_code)]
fn give_back_memory() {
    extern "C" {
        fn malloc_trim(keep: usize) -> std::ffi::c_int;
    }
    unsafe { malloc_trim(0) };
}

struct Way {
    /// The earliest state from which it is known
    begin: Vec<u8>,
    held: Vec<Press>,
    /// Whether it begins there
    switched_on: bool,
}

/// console: just switched on.
fn way(stored: &Stored, console: &mut Console, save: Id) -> Result<Way> {
    let (rules, lines, first) = (Settings::of(&stored.began)?.rules, &stored.world.lines, &stored.began.first);
    let (root, presses) = lines.way(save)?;
    // A run can begin from a save nobody knows the way to: then the film begins there.
    let begun = Packer::new(first)?.unpack(lines.begun(root).context("a line that begins nowhere")?)?;
    let plays_from = if lines.leg(root)?.presses.is_empty() { begun } else { first.clone() };
    let from_there = if plays_from == *first { from_switching_on(console, first)? } else { None };
    let switched_on = from_there.is_some();
    let (begin, before_play) = from_there.unwrap_or((plays_from, Vec::new()));
    let play = presses.iter().map(|&press| (rules.presses[usize::from(press)], FRAMES_PER_STEP));
    Ok(Way { begin, held: before_play.into_iter().chain(play).collect(), switched_on })
}

/// The game just switched on and what to hold from there to play's first moment, if that leads to first.
pub fn from_switching_on(console: &mut Console, first: &[u8]) -> Result<Option<(Vec<u8>, Vec<Press>)>> {
    let switched_on = console.now()?;
    let (_, way) = way_in(console)?;
    console.load(&switched_on)?;
    way.iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
    Ok((console.now()? == first).then_some((switched_on, way)))
}

/// Pictures and sound as they come, each in a file of its own until both are there.
struct Reel {
    folder: TempDir,
    encoder: Option<Child>,
    heard: BufWriter<File>,
    pictures: u64,
    samples: usize,
}

impl Reel {
    fn new() -> Result<Self> {
        let folder = tempfile::tempdir()?;
        let heard = BufWriter::new(File::create(folder.path().join("sound"))?);
        Ok(Reel { folder, encoder: None, heard, pictures: 0, samples: 0 })
    }

    fn take(&mut self, console: &mut Console, (buttons, frames): Press) -> Result<()> {
        console.film(buttons, frames, |picture, samples| {
            if self.encoder.is_none() && !picture.is_empty() {
                self.encoder = Some(encode(picture.len(), &self.folder.path().join("silent.mp4"))?);
            }
            samples.iter().try_for_each(|sample| self.heard.write_all(&sample.to_le_bytes()))?;
            (self.pictures, self.samples) = (self.pictures + u64::from(!picture.is_empty()), self.samples + samples.len() / 2);
            self.encoder.iter_mut().try_for_each(|encoder| Ok(encoder.stdin.as_mut().context("ffmpeg takes nothing")?.write_all(picture)?))
        })
    }

    /// video is there once it is whole. The pictures are spread over as long as the sound lasts: the console's own rate is a little off what the core says.
    fn join(mut self, video: &Path) -> Result<()> {
        self.heard.flush()?;
        let done = self.encoder.context("no picture was drawn")?.wait_with_output()?.status;
        ensure!(done.success(), "ffmpeg ended with {done}");
        let longer = self.samples as f64 / f64::from(SAMPLES_A_SECOND) * FRAMES_A_SECOND / self.pictures as f64;
        let unfinished = video.with_file_name(format!("unfinished-{}", video.file_name().context("a film needs a file's name")?.display()));
        let joined = ffmpeg()
            .args(["-itsscale", &longer.to_string(), "-i"]).arg(self.folder.path().join("silent.mp4"))
            .args(["-f", "s16le", "-ac", "2", "-ar", &SAMPLES_A_SECOND.to_string(), "-i"]).arg(self.folder.path().join("sound"))
            .args(["-c:v", "copy"]).arg(&unfinished).status()?;
        ensure!(joined.success(), "ffmpeg ended with {joined}");
        Ok(std::fs::rename(unfinished, video)?)
    }
}

fn ffmpeg() -> Command {
    let mut ffmpeg = Command::new("ffmpeg");
    ffmpeg.args(["-loglevel", "error", "-y"]);
    ffmpeg
}

/// A process that makes a video of the pictures written to it, each of so many bytes.
fn encode(size: usize, video: &Path) -> Result<Child> {
    // The core draws 224 or 240 rows, in two bytes a dot or four.
    let (format, dot) = if size >= PICTURE_WIDTH * 224 * 4 { ("bgr0", 4) } else { ("rgb565le", 2) };
    let shape = format!("{PICTURE_WIDTH}x{}", size / PICTURE_WIDTH / dot);
    let larger = format!("scale=iw*{LARGER}:ih*{LARGER}:flags=neighbor");
    ffmpeg()
        .args(["-f", "rawvideo", "-pix_fmt", format, "-s", &shape, "-r", &FRAMES_A_SECOND.to_string(), "-i", "-"])
        .args(["-vf", &larger, "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast"])
        .arg(video)
        .stdin(Stdio::piped())
        .spawn()
        .context("ffmpeg (the flake's shell has it)")
}
