//! `explorer clip`: a save's buttons played again, the last of them as a video with sound: from switching on, if all is asked for.
#![deny(unsafe_code)]
use std::fs::File;
use std::io::{BufWriter, Write};
use std::path::Path;
use std::process::{Child, Command, Stdio};

use anyhow::{ensure, Context, Result};
use tempfile::TempDir;

use crate::console::{frame_by_frame, Console, Press, FRAMES_A_SECOND, PICTURE_WIDTH, SAMPLES_A_SECOND, SWITCHES};
use crate::file::Stored;
use crate::game::{buttons, way_in};
use crate::lines::Id;
use crate::listening::game_ends;
use crate::packed;
use crate::play::FRAMES_PER_STEP;
use crate::pool::Game;

const LARGER: usize = 3; // times the console's own picture
/// Our choice for every game, as nobody can tell when an ending is over: credits may go round for ever. The last words of Metroid's stand after 2 minutes.
const AFTER_THE_END: Press = (0, 5 * 60 * 60);

/// What to hold from some moment of the game on, and what is known of where that leads.
pub struct Way {
    /// None: the game just switched on
    begin: Option<Vec<u8>>,
    held: Vec<Press>,
    /// The state's sum, if anybody wrote it down
    ends_in: Option<u32>,
    wins: bool,
}

impl Way {
    /// The earliest that is known to a save: a living one, or one on the way to one.
    pub fn to(save: Id, stored: &Stored, game: &Game) -> Result<Self> {
        let first = &stored.began.first;
        let before_play = from_switching_on(&mut game.console()?, first)?;
        let begin = before_play.is_none().then(|| first.clone());
        let play = stored.world.lines.way(save)?.into_iter().map(|press| (buttons(press), FRAMES_PER_STEP));
        let held = before_play.into_iter().flatten().chain(play).collect();
        Ok(Way { begin, held, ends_in: stored.sum(save), wins: stored.world.beaten == Some(save) })
    }

    /// A win that write wrote: whoever doubts it needs only the game and that file.
    pub fn read(file: &Path) -> Result<Self> {
        let frames = std::fs::read(file).with_context(|| format!("{}", file.display()))?;
        let held = frames.chunk_by(|a, b| a == b).map(|same| (switches(same[0]), same.len() as u32)).collect();
        Ok(Way { begin: None, held, ends_in: None, wins: true })
    }

    /// A byte for each frame, a bit for each of the console's switches, if it begins at switching on; returns whether it does.
    pub fn write(&self, file: &Path) -> Result<bool> {
        if self.begin.is_none() {
            let frames: Vec<u8> = self.held.iter().flat_map(|&press| frame_by_frame(press)).map(byte).collect();
            std::fs::write(file, frames).with_context(|| format!("{}", file.display()))?;
        }
        Ok(self.begin.is_none())
    }
}

fn byte(held: u16) -> u8 {
    SWITCHES.iter().rev().fold(0, |byte, switch| byte << 1 | u8::from(held & switch != 0))
}

fn switches(byte: u8) -> u16 {
    (0..).zip(SWITCHES).filter(|(bit, _)| byte >> bit & 1 != 0).fold(0, |held, (_, switch)| held | switch)
}

/// What to hold from switching the game on to play's first moment, if that is first.
pub fn from_switching_on(console: &mut Console, first: &[u8]) -> Result<Option<Vec<Press>>> {
    let (moment, way) = way_in(console)?;
    Ok((moment == first).then_some(way))
}

/// The last seconds of a way; if it wins, the film goes on after it. Refuses one that ends anywhere but where it should. From switching on, it is played as proof: on a console
/// that no state was ever loaded into, without translated code.
pub fn film(way: &Way, game: &Game, seconds: f64, video: &Path) -> Result<()> {
    give_back_memory();
    let until_the_end = way.held.iter().rev().scan(0, |frames, press| { *frames += press.1; Some(*frames) });
    let filmed = until_the_end.take_while(|&frames| f64::from(frames) <= seconds * FRAMES_A_SECOND).count();
    let (before, last) = way.held.split_at(way.held.len() - filmed);
    let console = &mut match &way.begin {
        None if before.is_empty() => Game { pieces: None, ..game.clone() }.console()?,
        _ => game.console()?,
    };
    if let Some(begin) = &way.begin {
        if before.is_empty() {
            crate::tell(std::io::stdout(), "nobody knows the buttons from switching on to where the film begins");
        }
        console.load(begin)?;
    }
    before.iter().for_each(|&(buttons, frames)| console.hold(buttons, frames));
    let mut reel = Reel::new()?;
    last.iter().try_for_each(|&press| reel.take(console, press))?;
    let end = console.now()?;
    ensure!(way.ends_in.is_none_or(|sum| sum == packed::sum(&end)), "the buttons led somewhere else");
    if way.wins {
        ensure!(game_ends(&mut game.console()?, &end)?, "the game doesn't end where these buttons lead");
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
