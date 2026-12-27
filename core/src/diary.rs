//! What happened, for people who look for faults: each try with the saves it made, each dream, in a file beside the run's. The run never reads it and
//! goes on as well without it. With the buttons in it every save ever made can be played again (lines.rs).
#![forbid(unsafe_code)]
use std::fs::File;
use std::io::{BufReader, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

use anyhow::{ensure, Context, Result};
use serde::{Deserialize, Serialize};

use crate::dreams::Dream;
use crate::goals::Aim;
use crate::lend::Lending;
use crate::lines::{Id, Leg, Lines};
use crate::place::{Place, Point};
use crate::play::Way;

/// Raised when an Entry changes.
const FORMAT: u64 = 2;
const LEVEL: i32 = 9; // of zstd

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub enum Entry {
    /// came: as in world.rs's Tried. presses: those that led to its saves
    Tried { start: Id, way: Way, aim: Option<Aim>, frames: u64, came: Vec<Point>, presses: Vec<u8>, saves: Vec<Made> },
    Dreamt(Vec<Dream>),
    Lent(Vec<Lending>),
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Made {
    pub id: Id,
    pub place: Place,
    /// How many of the try's presses led to it
    pub steps: usize,
}

impl Entry {
    fn frames(&self) -> u64 {
        match self {
            Entry::Tried { frames, .. } => *frames,
            Entry::Dreamt(dreams) => dreams.iter().map(|dream| dream.frames).sum(),
            Entry::Lent(lendings) => lendings.iter().map(|lending| lending.frames).sum(),
        }
    }

    /// Whether it is about the room, or came there.
    pub fn is_of(&self, room: Point) -> bool {
        match self {
            Entry::Tried { came, .. } => came.contains(&room),
            Entry::Dreamt(dreams) => dreams.iter().any(|dream| dream.room == room),
            Entry::Lent(lendings) => lendings.iter().any(|lending| lending.room == room),
        }
    }

    fn ids(&mut self) -> impl Iterator<Item = &mut u64> {
        let saves = if let Entry::Tried { saves, .. } = self { &mut saves[..] } else { &mut [] };
        saves.iter_mut().map(|save| &mut save.id.0)
    }

    /// The way to each save it made.
    pub fn legs(&self) -> Vec<(Id, Leg)> {
        match self {
            Entry::Tried { start, presses, saves, .. } => saves.iter().map(|save| (save.id, Leg { parent: *start, presses: presses[..save.steps].to_vec() })).collect(),
            _ => Vec::new(),
        }
    }
}

/// What stands before a block's entries. They are packed as one.
struct Head {
    format: u64,
    /// The run's frames when the block began and ended
    from: u64,
    to: u64,
    size: u64,
}

impl Head {
    const SIZE: u64 = 32;

    fn read(file: &mut impl Read) -> Option<Self> {
        let mut bytes = [0; Self::SIZE as usize];
        file.read_exact(&mut bytes).ok()?;
        let [format, from, to, size] = [0, 8, 16, 24].map(|at| u64::from_le_bytes(bytes[at..at + 8].try_into().expect("8 bytes")));
        Some(Head { format, from, to, size })
    }

    fn write(&self, file: &mut impl Write) -> std::io::Result<()> {
        file.write_all(&[self.format, self.from, self.to, self.size].map(u64::to_le_bytes).concat())
    }
}

fn beside(run: &Path) -> PathBuf {
    let mut name = run.as_os_str().to_owned();
    name.push(".diary");
    name.into()
}

type Block = zstd::Encoder<'static, Vec<u8>>;

pub struct Diary {
    file: File,
    /// The run's frames when the block began
    from: u64,
    block: Block,
    /// The last save told of in the block: its file has each id as the distance from the one before, for those are nearly all 1
    last: u64,
}

impl Diary {
    /// Of a run that goes on from so many frames: what is told of later never happened.
    pub fn open(run: &Path, frames: u64) -> Result<Self> {
        let mut file = File::options().read(true).write(true).create(true).truncate(false).open(beside(run))?;
        let (size, mut whole) = (file.metadata()?.len(), 0);
        while let Some(head) = Head::read(&mut file).filter(|head| head.to <= frames && whole + Head::SIZE + head.size <= size) {
            ensure!(head.format == FORMAT, "the diary's format is {} and this program's is {FORMAT}: move it away to go on without", head.format);
            whole = file.seek(SeekFrom::Current(head.size as i64))?;
        }
        file.set_len(whole)?;
        file.seek(SeekFrom::Start(whole))?;
        Ok(Diary { file, from: frames, block: Block::new(Vec::new(), LEVEL)?, last: 0 })
    }

    pub fn note(&mut self, mut entry: Entry) -> Result<()> {
        entry.ids().for_each(|id| *id -= std::mem::replace(&mut self.last, *id));
        Ok(self.block.write_all(&postcard::to_stdvec(&entry)?)?)
    }

    /// Before the run's own file is written: open cuts off what that never came to know.
    pub fn end_block(&mut self, frames: u64) -> Result<()> {
        let block = std::mem::replace(&mut self.block, Block::new(Vec::new(), LEVEL)?).finish()?;
        Head { format: FORMAT, from: self.from, to: frames, size: block.len() as u64 }.write(&mut self.file)?;
        self.file.write_all(&block)?;
        (self.from, self.last) = (frames, 0);
        Ok(())
    }
}

/// Every entry from first to last, with the run's frames after it. Where the diary was away for a while, those of then are missing.
pub fn read(run: &Path) -> Result<impl Iterator<Item = Result<(u64, Entry)>>> {
    let path = beside(run);
    let mut file = BufReader::new(File::open(&path).with_context(|| format!("{}", path.display()))?);
    let blocks = std::iter::from_fn(move || {
        Head::read(&mut file).map(|head| {
            ensure!(head.format == FORMAT, "the diary's format is {} and this program's is {FORMAT}", head.format);
            let mut block = vec![0; head.size as usize];
            file.read_exact(&mut block)?;
            Ok((head.from, zstd::decode_all(&block[..])?))
        })
    });
    Ok(blocks.flat_map(|block| {
        let (mut frames, bytes, mut failed) = block.map_or_else(|error| (0, Vec::new(), Some(error)), |(from, bytes)| (from, bytes, None));
        let (mut at, mut last) = (0, 0);
        std::iter::from_fn(move || {
            if let Some(error) = failed.take() {
                return Some(Err(error));
            }
            (at < bytes.len()).then(|| {
                let (mut entry, left) = postcard::take_from_bytes::<Entry>(&bytes[at..])?;
                entry.ids().for_each(|id| { last += *id; *id = last; });
                at = bytes.len() - left.len();
                frames += entry.frames();
                Ok((frames, entry))
            })
        })
    }))
}

/// Adds the way to every save the diary tells of, if there is one.
pub fn recall(run: &Path, lines: &mut Lines) -> Result<()> {
    if beside(run).exists() {
        for entry in read(run)? {
            entry?.1.legs().into_iter().for_each(|(id, leg)| lines.recall(id, leg));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_diary_of_another_format_is_neither_gone_on_with_nor_cut() {
        let run = std::env::temp_dir().join(format!("other-diary-{}", std::process::id()));
        for (format, opens) in [(FORMAT, true), (FORMAT - 1, false)] {
            Head { format, from: 0, to: 5, size: 0 }.write(&mut File::create(beside(&run)).unwrap()).unwrap();
            assert_eq!(Diary::open(&run, 9).is_ok(), opens);
            assert_eq!(std::fs::metadata(beside(&run)).unwrap().len(), Head::SIZE);
        }
        std::fs::remove_file(beside(&run)).unwrap();
    }
}
