//! `explorer clip`: a save's buttons played again from where the run began, the last of them as a video with sound.
#![forbid(unsafe_code)]
use std::fs::File;
use std::io::{BufWriter, Write};
use std::path::Path;
use std::process::{Child, Command, Stdio};

use anyhow::{ensure, Context, Result};

use crate::console::{Console, FRAMES_A_SECOND, PICTURE_WIDTH, SAMPLES_A_SECOND};
use crate::log::{Id, Packer, Reader};
use crate::play::{Rules, FRAMES_PER_STEP};

const LARGER: usize = 3; // times the console's own picture

/// first: the game's first moment of play. Refuses a replay that ends anywhere but in the save.
pub fn film(log: &Reader, console: &mut Console, rules: &Rules, first: &[u8], save: Id, seconds: f64, video: &Path) -> Result<()> {
    let presses = log.presses(save)?;
    let filmed = ((seconds * FRAMES_A_SECOND) as usize / FRAMES_PER_STEP as usize).min(presses.len());
    let (before, last) = presses.split_at(presses.len() - filmed);
    let mut root = log.save(save)?;
    while root.parent != Id(0) {
        root = log.save(root.parent)?;
    }
    // A run can begin from a save nobody knows the way to: then the clip begins there.
    let begin = if root.presses.is_empty() { Packer::new(first)?.unpack(log, &root.state)? } else { first.to_vec() };
    console.load(&begin)?;
    before.iter().for_each(|&press| console.hold(rules.presses[usize::from(press)], FRAMES_PER_STEP));
    let folder = tempfile::tempdir_in("/dev/shm")?;
    let (silent, sound) = (folder.path().join("silent.mp4"), folder.path().join("sound"));
    let mut heard = BufWriter::new(File::create(&sound)?);
    let mut encoder: Option<Child> = None;
    for &press in last {
        console.film(rules.presses[usize::from(press)], FRAMES_PER_STEP, |picture, samples| {
            if encoder.is_none() && !picture.is_empty() {
                encoder = Some(encode(picture.len(), &silent)?);
            }
            samples.iter().try_for_each(|sample| heard.write_all(&sample.to_le_bytes()))?;
            encoder.iter_mut().try_for_each(|encoder| Ok(encoder.stdin.as_mut().context("ffmpeg takes nothing")?.write_all(picture)?))
        })?;
    }
    ensure!(console.now()? == Packer::new(first)?.unpack(log, &log.save(save)?.state)?, "the buttons of save {} led somewhere else", save.0);
    heard.flush()?;
    let done = encoder.context("no picture was drawn")?.wait_with_output()?.status;
    ensure!(done.success(), "ffmpeg ended with {done}");
    let rate = SAMPLES_A_SECOND.to_string();
    let joined = ffmpeg().arg("-i").arg(&silent).args(["-f", "s16le", "-ac", "2", "-ar", &rate, "-i"]).arg(&sound).args(["-c:v", "copy"]).arg(video).status()?;
    ensure!(joined.success(), "ffmpeg ended with {joined}");
    Ok(())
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
