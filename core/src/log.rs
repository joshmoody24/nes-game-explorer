//! What a run did, in one file that only grows: record after record, each its length, a checksum and its bytes. A save's name is where its record
//! lies, so its state, its buttons and the save it came from are found without a table. A run that was killed goes on from what is whole.
#![forbid(unsafe_code)]
use std::fs::{File, OpenOptions};
use std::hash::Hasher;
use std::io::{BufReader, Read, Write};
use std::os::unix::fs::FileExt;
use std::path::Path;
use std::sync::Arc;

use anyhow::{bail, ensure, Context, Result};
use rustc_hash::FxHasher;
use serde::{Deserialize, Serialize};
use zstd::bulk::{Compressor, Decompressor};

use crate::counts::{Held, Hoard, Pickups, Tally};
use crate::dreams::Dream;
use crate::place::{Place, Point};
use crate::supplies::Evidence;

/// The later the save was made, the higher.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Hash, PartialOrd, Ord, Serialize, Deserialize)]
pub struct Id(pub u64);

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct SaveRecord {
    /// Id(0): the run began here
    pub parent: Id,
    /// Since the parent, a position in the rules' presses for each step
    pub presses: Vec<u8>,
    pub length: u64,
    pub place: Place,
    pub position: Point,
    pub look: i64,
    pub held: Held,
    pub style: Vec<i16>,
    /// Packed (Packer)
    pub state: Vec<u8>,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Tried {
    pub start: Id,
    pub frames: u64,
    pub died: bool,
    pub anchors: Vec<(u32, Option<Point>)>,
    pub acquired: Vec<(u32, u8)>,
    pub in_play: Vec<u32>,
    pub reached: Vec<String>,
}

/// What another run had learnt of the game, for one that begins from its saves.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Learnt {
    pub tally: Tally,
    pub pickups: Pickups,
    pub evidence: Evidence,
    /// played: 0, for the new run has played nowhere
    pub dreams: Vec<Dream>,
    /// Saves it made beside those handed over
    pub made: u64,
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub enum Record {
    /// The file's first. settings: run::Settings as JSON; clocks: bytes that change while nobody plays; first: the state where play begins (Packer)
    Began { rom: String, settings: String, clocks: Vec<u32>, first: Vec<u8> },
    Save(SaveRecord),
    /// After the saves it found
    Tried(Tried),
    /// Another list of what is worth holding, and how much of it each save has that the archive compares (Archive::compared)
    Hoard { hoard: Hoard, held: Option<Vec<Held>>, evidence: Evidence },
    Dreamt(Vec<Dream>),
    /// Before the first save
    Learnt(Learnt),
}

const HEAD: usize = 8;

fn head(body: &[u8]) -> [u8; HEAD] {
    let mut sum = FxHasher::default();
    sum.write(body);
    let (length, sum) = ((body.len() as u32).to_le_bytes(), (sum.finish() as u32).to_le_bytes());
    std::array::from_fn(|k| if k < 4 { length[k] } else { sum[k - 4] })
}

/// Reads from anywhere in the file; any number at once.
#[derive(Clone)]
pub struct Reader(Arc<File>);

impl Reader {
    pub fn open(path: &Path) -> Result<Self> {
        Ok(Reader(Arc::new(File::open(path).with_context(|| format!("{}", path.display()))?)))
    }

    pub fn record(&self, at: Id) -> Result<Record> {
        let mut read = [0; HEAD];
        self.0.read_exact_at(&mut read, at.0)?;
        let mut body = vec![0; u32::from_le_bytes(read[..4].try_into()?) as usize];
        self.0.read_exact_at(&mut body, at.0 + HEAD as u64)?;
        ensure!(head(&body) == read, "no whole record at {}", at.0);
        Ok(postcard::from_bytes(&body)?)
    }

    pub fn save(&self, id: Id) -> Result<SaveRecord> {
        match self.record(id)? {
            Record::Save(save) => Ok(save),
            _ => bail!("no save at {}", id.0),
        }
    }

    /// The state where play begins.
    pub fn first(&self) -> Result<Vec<u8>> {
        match self.record(Id(0)).context("the file holds no run")? {
            Record::Began { first, .. } => Ok(first),
            _ => bail!("the file's first record isn't a run's"),
        }
    }

    /// From the run's start to the save.
    pub fn presses(&self, id: Id) -> Result<Vec<u8>> {
        let mut parts = Vec::new();
        let mut at = id;
        while at != Id(0) {
            let save = self.save(at)?;
            parts.push(save.presses);
            at = save.parent;
        }
        Ok(parts.into_iter().rev().flatten().collect())
    }

    /// Where the file's whole records end, each handed to each as it is read.
    pub fn replay(&self, mut each: impl FnMut(Id, Record) -> Result<()>) -> Result<u64> {
        let size = self.0.metadata()?.len();
        let mut file = BufReader::with_capacity(1 << 20, OffsetReader { file: &self.0, at: 0 });
        let (mut at, mut read, mut body) = (0, [0; HEAD], Vec::new());
        while at + HEAD as u64 <= size {
            file.read_exact(&mut read)?;
            let length = u32::from_le_bytes(read[..4].try_into()?) as usize;
            let end = at + (HEAD + length) as u64;
            if end > size {
                break; // killed as it wrote
            }
            body.resize(length, 0);
            file.read_exact(&mut body)?;
            ensure!(head(&body) == read, "the record at {at} is damaged");
            each(Id(at), postcard::from_bytes(&body)?)?;
            at = end;
        }
        Ok(at)
    }
}

struct OffsetReader<'a> {
    file: &'a File,
    at: u64,
}

impl Read for OffsetReader<'_> {
    fn read(&mut self, into: &mut [u8]) -> std::io::Result<usize> {
        let read = self.file.read_at(into, self.at)?;
        self.at += read as u64;
        Ok(read)
    }
}

pub struct Log {
    file: File,
    end: u64,
    /// Written together by flush, so that a try's records cost one write
    waiting: Vec<u8>,
}

impl Log {
    /// Goes on after the records in path that are whole (Reader::replay). One program at a time.
    pub fn open(path: &Path, whole: u64) -> Result<Self> {
        let file = OpenOptions::new().create(true).append(true).open(path).with_context(|| format!("{}", path.display()))?;
        file.try_lock().with_context(|| format!("{}: another program writes it", path.display()))?;
        file.set_len(whole)?;
        Ok(Log { file, end: whole, waiting: Vec::new() })
    }

    pub fn append(&mut self, record: &Record) -> Result<Id> {
        let at = Id(self.end + self.waiting.len() as u64);
        let body = postcard::to_stdvec(record)?;
        self.waiting.extend(head(&body));
        self.waiting.extend(body);
        Ok(at)
    }

    pub fn flush(&mut self) -> Result<()> {
        self.file.write_all(&self.waiting)?;
        self.end += self.waiting.len() as u64;
        self.waiting.clear();
        Ok(())
    }

    pub fn size(&self) -> u64 {
        self.end
    }
}

/// Packs saved states small: states of one game are much alike, so the run's first tells most of every other.
pub struct Packer {
    size: usize,
    pack: Compressor<'static>,
    unpack: Decompressor<'static>,
}

impl Packer {
    pub fn new(first: &[u8]) -> Result<Self> {
        Ok(Packer { size: first.len(), pack: Compressor::with_dictionary(1, first)?, unpack: Decompressor::with_dictionary(first)? })
    }

    pub fn pack(&mut self, state: &[u8]) -> Result<Vec<u8>> {
        Ok(self.pack.compress(state)?)
    }

    pub fn unpack(&mut self, packed: &[u8]) -> Result<Vec<u8>> {
        Ok(self.unpack.decompress(packed, self.size)?)
    }
}
