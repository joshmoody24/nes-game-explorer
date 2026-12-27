//! What a run did, in one file that only grows: record after record, each a Head and its bytes, packed. A save's name is where its record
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
use crate::lend::Lending;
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
    pub state: Packed,
}

/// A saved state, made small by Packer.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Packed {
    /// An earlier save whose state tells most of this one. None: the state where play begins does
    key: Option<Id>,
    bytes: Vec<u8>,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Tried {
    pub start: Id,
    /// What the start held: a better save may have taken its place since
    pub held: Held,
    /// Its start was drawn from those who go toward a goal
    pub for_a_goal: bool,
    pub frames: u64,
    pub died: bool,
    pub anchors: Vec<(u32, Option<Point>)>,
    pub acquired: Vec<(u32, u8)>,
    pub in_play: Vec<u32>,
    pub reached: Vec<String>,
    /// Rooms no try came to before: World::rooms gives them the next numbers
    pub new_rooms: Vec<Point>,
    /// Those it came to, whether or not a save was kept there: its start's, then in the order first seen, each once; none after a game over,
    /// if the game's file says how that looks: elsewhere the room a dead player is put back in counts as come to.
    /// So they tell ways from the start only: there, back and on to a third room reads like from there to the third.
    pub came: Vec<Arrival>,
}

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Arrival {
    /// In World::rooms
    pub room: u32,
    /// Hoard::levels as she came, of the last hoard before this record; not settled: a dying player can hold any amount for a moment
    pub levels: Vec<u8>,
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
    /// The file's first
    Began(Began),
    Save(SaveRecord),
    /// After the saves it found
    Tried(Tried),
    /// Another list of what is worth holding, and how much of it each save has that the archive compares (Archive::compared)
    Hoard { hoard: Hoard, held: Option<Vec<Held>>, evidence: Evidence },
    Dreamt(Vec<Dream>),
    /// Before the first save
    Learnt(Learnt),
    Lent(Vec<Lending>),
}

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Began {
    /// FORMAT, always
    pub format: u32,
    pub rom: String,
    /// run::Settings as JSON
    pub settings: String,
    /// The digest of the file of starts it began from
    pub from: Option<String>,
    /// Bytes that change while nobody plays
    pub clocks: Vec<u32>,
    /// The state where play begins (Packer)
    pub first: Vec<u8>,
}

/// Raised with every change to what the records hold or mean (a test below holds what they hold): a program goes on only with files it would have written.
/// So Began stays the first kind of Record, and its format the first thing in it.
pub const FORMAT: u32 = 5;

fn unpacked(bytes: &[u8]) -> Result<Record> {
    if let Ok(((0, format), _)) = postcard::take_from_bytes::<(u32, u32)>(bytes) {
        ensure!(
            format == FORMAT,
            "the file's format is {format} and this program's is {FORMAT}; go on with the program that began it, or one whose core/src/log.rs has \
            the file's FORMAT (64: from before Dec 26, 2026, when files had none)"
        );
    }
    let (record, left) = postcard::take_from_bytes(bytes)?;
    ensure!(left.is_empty(), "a record holds more than this program knows of: another program wrote it");
    Ok(record)
}

const LEVEL: i32 = 1; // of zstd
const HEAD: usize = 16;

fn sum(bytes: &[u8]) -> u32 {
    let mut sum = FxHasher::default();
    sum.write(bytes);
    sum.finish() as u32
}

/// What stands before a record's packed body. It has a checksum of its own: a damaged length would look like a file that ends early.
struct Head {
    length: u32,
    unpacked: u32,
    sum: u32,
}

impl Head {
    fn written(&self) -> [u8; HEAD] {
        let told: Vec<u8> = [self.length, self.unpacked, self.sum].into_iter().flat_map(u32::to_le_bytes).collect();
        let mut head = [0; HEAD];
        head[..12].copy_from_slice(&told);
        head[12..].copy_from_slice(&sum(&told).to_le_bytes());
        head
    }

    fn read(from: &[u8; HEAD], at: u64) -> Result<Self> {
        let [length, unpacked, sum] = std::array::from_fn(|k| u32::from_le_bytes(std::array::from_fn(|byte| from[4 * k + byte])));
        let head = Head { length, unpacked, sum };
        ensure!(head.written() == *from, "the record at {at} is damaged");
        Ok(head)
    }

    fn open(&self, body: &[u8], at: u64) -> Result<Record> {
        ensure!(sum(body) == self.sum, "the record at {at} is damaged");
        unpacked(&zstd::bulk::decompress(body, self.unpacked as usize)?).with_context(|| format!("the record at {at}"))
    }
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
        let head = Head::read(&read, at.0)?;
        let mut body = vec![0; head.length as usize];
        self.0.read_exact_at(&mut body, at.0 + HEAD as u64)?;
        head.open(&body, at.0)
    }

    pub fn save(&self, id: Id) -> Result<SaveRecord> {
        match self.record(id)? {
            Record::Save(save) => Ok(save),
            _ => bail!("no save at {}", id.0),
        }
    }

    /// What to pack against for the saves found from this one: a save that needed no key is the key of its line.
    pub fn key(&self, start: Id) -> Result<Option<Id>> {
        Ok(self.save(start)?.state.key.or(Some(start)))
    }

    pub fn began(&self) -> Result<Began> {
        match self.record(Id(0)).context("no run can be read from the file")? {
            Record::Began(began) => Ok(began),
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
            let head = Head::read(&read, at)?;
            let end = at + HEAD as u64 + u64::from(head.length);
            if end > size {
                break; // killed as it wrote
            }
            body.resize(head.length as usize, 0);
            file.read_exact(&mut body)?;
            each(Id(at), head.open(&body, at)?)?;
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
    /// Why a write failed: nothing may come after it
    broken: Option<String>,
}

impl Log {
    /// Goes on after the records in path that are whole. read says where they end (Reader::replay), and is called once no other program can write there.
    pub fn open<T>(path: &Path, read: impl FnOnce(&Reader) -> Result<(u64, T)>) -> Result<(Self, T)> {
        let file = OpenOptions::new().create(true).append(true).open(path).with_context(|| format!("{}", path.display()))?;
        file.try_lock().with_context(|| format!("{}: another program writes it", path.display()))?;
        let (whole, told) = read(&Reader::open(path)?)?;
        file.set_len(whole)?;
        Ok((Log { file, end: whole, waiting: Vec::new(), broken: None }, told))
    }

    pub fn append(&mut self, record: &Record) -> Result<Id> {
        self.append_bytes(&postcard::to_stdvec(record)?)
    }

    fn append_bytes(&mut self, unpacked: &[u8]) -> Result<Id> {
        let at = Id(self.end + self.waiting.len() as u64);
        let body = zstd::bulk::compress(unpacked, LEVEL)?;
        let head = Head { length: u32::try_from(body.len())?, unpacked: u32::try_from(unpacked.len())?, sum: sum(&body) };
        self.waiting.extend(head.written());
        self.waiting.extend(body);
        Ok(at)
    }

    pub fn flush(&mut self) -> Result<()> {
        if self.broken.is_none() {
            self.broken = self.file.write_all(&self.waiting).err().map(|error| error.to_string());
            if self.broken.is_some() {
                self.file.set_len(self.end)?;
            }
        }
        if let Some(why) = &self.broken {
            bail!("the run's file can't be written: {why}");
        }
        self.end += self.waiting.len() as u64;
        self.waiting.clear();
        Ok(())
    }

    pub fn size(&self) -> u64 {
        self.end
    }
}

/// Packs saved states small. States of one game are much alike, so the run's first tells most of every other, and an earlier one of its own line more still.
pub struct Packer {
    size: usize,
    pack: Compressor<'static>,
    unpack: Decompressor<'static>,
    /// The last one used
    key: Option<Key>,
}

struct Key {
    id: Id,
    pack: Compressor<'static>,
    unpack: Decompressor<'static>,
}

impl Packer {
    pub fn new(first: &[u8]) -> Result<Self> {
        Ok(Packer { size: first.len(), pack: Compressor::with_dictionary(LEVEL, first)?, unpack: Decompressor::with_dictionary(first)?, key: None })
    }

    /// key: Reader::key of the save it was found from. It is used where it halves what is stored; else this state is packed as a key to those found from it.
    pub fn pack(&mut self, log: &Reader, key: Option<Id>, state: &[u8]) -> Result<Packed> {
        let alone = self.pack.compress(state)?;
        if let Some(key) = key {
            let bytes = self.key(log, key)?.pack.compress(state)?;
            if 2 * bytes.len() < alone.len() {
                return Ok(Packed { key: Some(key), bytes });
            }
        }
        Ok(Packed { key: None, bytes: alone })
    }

    pub fn unpack(&mut self, log: &Reader, packed: &Packed) -> Result<Vec<u8>> {
        let size = self.size;
        let unpack = match packed.key {
            Some(key) => &mut self.key(log, key)?.unpack,
            None => &mut self.unpack,
        };
        Ok(unpack.decompress(&packed.bytes, size)?)
    }

    fn key(&mut self, log: &Reader, id: Id) -> Result<&mut Key> {
        if self.key.as_ref().is_none_or(|key| key.id != id) {
            let packed = log.save(id)?.state;
            ensure!(packed.key.is_none(), "save {} is no key", id.0);
            let state = self.unpack.decompress(&packed.bytes, self.size)?;
            self.key = Some(Key { id, pack: Compressor::with_dictionary(LEVEL, &state)?, unpack: Decompressor::with_dictionary(&state)? });
        }
        Ok(self.key.as_mut().expect("set above"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::{Entry, Kind};
    use crate::dreams::Found;
    use crate::lend::{End, Thing};

    #[test]
    fn records_hold_what_this_format_says() {
        let save = |place, key| Record::Save(SaveRecord {
            parent: Id(300), presses: vec![1, 2], length: 3, place, position: [4, 5], look: 6, held: vec![7, 8], style: vec![9, 10], state: Packed { key, bytes: vec![11, 12] },
        });
        let kinds = [Kind::Item, Kind::Unsure, Kind::Supply, Kind::Proven];
        let mut evidence = Evidence::default();
        evidence.add(13, &[[1, -2, 3, 0, 0, 0, 0, 4]], 14);
        let mut tally = Tally::new(vec![72]);
        tally.count(&[73], &[74], [75, 76]);
        let records = [
            Record::Began(Began { format: FORMAT, rom: "rom".into(), settings: "settings".into(), from: Some("from".into()), clocks: vec![15, 16], first: vec![17, 18] }),
            save(Place::Beaten, None),
            save(Place::Scroll { room: [19, 20], cell: [21, 22], health: Some((23, 24)) }, Some(Id(25))),
            Record::Tried(Tried {
                start: Id(26), held: vec![67], for_a_goal: true, frames: 27, died: true, anchors: vec![(28, None), (29, Some([30, 31]))], acquired: vec![(32, 33)], in_play: vec![34],
                reached: vec!["reached".into()], new_rooms: vec![[35, 36]], came: vec![Arrival { room: 37, levels: vec![38, 39] }],
            }),
            Record::Hoard { hoard: Hoard((40..).zip(kinds).map(|(byte, kind)| Entry { byte, mask: 44, kind }).collect()), held: Some(vec![vec![45, 46]]), evidence: evidence.clone() },
            Record::Dreamt(vec![Dream { room: [47, 48], played: 49, found: vec![Found { byte: 50, marks: vec![(51, 52, 53)], wins: 54, tries: 55 }], frames: 56 }]),
            Record::Learnt(Learnt { tally, pickups: Pickups::new(&[57]), evidence, dreams: Vec::new(), made: 58 }),
            Record::Lent(vec![Lending {
                room: [59, 60], looked: true, doubted: vec![Thing { byte: 70, bits: 71, least: 72 }], left: false, frames: 61,
                ends: vec![End { room: [62, 63], took: vec![Thing { byte: 64, bits: 65, least: 66 }], without: Some(Thing { byte: 67, bits: 68, least: 69 }) }],
            }]),
        ];
        assert_eq!(sum(&postcard::to_stdvec(&records).unwrap()), 2824496592, "records changed, so files from before can't be read: raise FORMAT, and then put this number here");
    }

    #[test]
    fn a_file_of_another_program_is_refused_and_left_as_it_is() {
        let began = |format| Record::Began(Began { format, rom: "f".repeat(64), settings: "{}".into(), from: None, clocks: vec![1], first: vec![2; 9] });
        let tried = Record::Tried(Tried { came: vec![Arrival { room: 300, levels: vec![5] }], ..Tried::default() });
        let bytes = |record: &Record| postcard::to_stdvec(record).unwrap();
        let longer = |record: &Record| [bytes(record), vec![0]].concat();
        // Before files had a number, the digest of the ROM came first.
        let old = bytes(&began(FORMAT)).into_iter().enumerate().filter(|&(at, _)| at != 1).map(|(_, byte)| byte).collect();
        let told = |records: [Vec<u8>; 2]| {
            let path = tempfile::NamedTempFile::new().unwrap().into_temp_path();
            let (mut log, ()) = Log::open(&path, |_| Ok((0, ()))).unwrap();
            records.iter().for_each(|record| { log.append_bytes(record).unwrap(); });
            log.flush().unwrap();
            drop(log);
            let was = std::fs::read(&path).unwrap();
            let opened = Log::open(&path, |reader| Ok((reader.replay(|_, _| Ok(()))?, ())));
            assert!(std::fs::read(&path).unwrap() == was);
            opened.map_or_else(|error| format!("{error:#}"), |_| "read".into())
        };
        assert_eq!(told([bytes(&began(FORMAT)), bytes(&tried)]), "read");
        assert!(told([bytes(&began(FORMAT)), longer(&tried)]).contains("holds more"));
        assert!(told([longer(&began(FORMAT)), bytes(&tried)]).contains("holds more"));
        assert!(told([bytes(&began(FORMAT + 1)), bytes(&tried)]).contains(&format!("the file's format is {}", FORMAT + 1)));
        assert!(told([old, bytes(&tried)]).contains("the file's format is 64"));
    }
}
