//! What happened, for people who look for faults: each try with the saves it made, each dream, in a file beside the run's. The run never reads it and
//! goes on as well without it. With the buttons in it every save ever made can be played again (lines.rs).
#![forbid(unsafe_code)]
use std::fs::File;
use std::io::{BufReader, Read, Seek, SeekFrom, Write};
use std::os::unix::fs::FileExt;
use std::path::{Path, PathBuf};

use anyhow::{anyhow, Context, Result};
use serde::{Deserialize, Serialize};

use crate::dreams::Dream;
use crate::file;
use crate::goals::{Aim, Goal};
use crate::lines::{Id, Leg, Lines};
use crate::place::{Place, Point};
use crate::play::How;
use crate::progress::Progress;

/// Raised when an Entry changes. Some diaries of format 7 are from branches of Dec 30: `halvings` is another number there (FINDINGS, "Few groups, the nearest first").
const FORMAT: u64 = 15;
const LEVEL: i32 = 9; // of zstd

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub enum Entry {
    /// came: as in play.rs's Tried. presses: those that led to its saves. won: as World::tried tells
    Tried { start: Id, aim: Option<Aim>, how: How, frames: u64, came: Vec<Point>, presses: Vec<u8>, saves: Vec<Made>, won: Vec<Goal> },
    Dreamt(Vec<Dream>),
    /// Her goals from here on: none, or as who goes was found anew. The tries since tell by their aims how many went for each
    Goals(Vec<Progress>),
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
            Entry::Goals(_) => 0,
        }
    }

    /// Whether it is about the room, or came there.
    pub fn is_of(&self, room: Point) -> bool {
        match self {
            Entry::Tried { came, .. } => came.contains(&room),
            Entry::Dreamt(dreams) => dreams.iter().any(|dream| dream.room == room),
            Entry::Goals(goals) => goals.iter().any(|one| one.goal.room() == Some(room)),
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

    fn bytes(&self) -> Vec<u8> {
        [self.format, self.from, self.to, self.size].map(u64::to_le_bytes).concat()
    }
}

fn beside(run: &Path) -> PathBuf {
    file::beside(run, "diary")
}

type Block = zstd::Encoder<'static, Vec<u8>>;

fn new_block() -> Result<Block> {
    let mut block = Block::new(Vec::new(), LEVEL)?;
    block.include_checksum(true)?;
    Ok(block)
}

pub struct Diary {
    file: File,
    /// Where its last whole block ends
    whole: u64,
    /// Whole blocks that the file couldn't take yet
    unwritten: Vec<u8>,
    /// The run's frames when the block began
    from: u64,
    block: Block,
    /// The last save told of in the block: its file has each id as the distance from the one before, for those are nearly all 1
    last: u64,
}

impl Diary {
    /// Of a run that goes on from so many frames: what is told of later never happened. From where it can't be read, as after a power cut, it is set aside.
    pub fn open(run: &Path, frames: u64) -> Result<Self> {
        let mut file = File::options().read(true).write(true).create(true).truncate(false).open(beside(run))?;
        let size = file.metadata()?.len();
        let (mut starts, mut whole, mut goes_on_later) = (Vec::new(), 0, false);
        while let Some(head) = Head::read(&mut file).filter(|head| head.format == FORMAT && head.size <= size - whole - Head::SIZE) {
            if head.to > frames {
                goes_on_later = true;
                break;
            }
            starts.push(whole);
            whole = file.seek(SeekFrom::Current(head.size as i64))?;
        }
        while let Some(start) = starts.pop() {
            file.seek(SeekFrom::Start(start + Head::SIZE))?;
            if std::io::copy(&mut zstd::Decoder::new((&file).take(whole - start - Head::SIZE))?, &mut std::io::sink()).is_ok() {
                break;
            }
            (whole, goes_on_later) = (start, false);
        }
        if whole < size && !goes_on_later {
            let aside = beside(run).with_extension(format!("diary-from-{frames}"));
            file.seek(SeekFrom::Start(whole))?;
            std::io::copy(&mut file, &mut File::create(&aside)?)?;
            crate::tell(std::io::stdout(), &format!("the diary can't be read from byte {whole} of {size} on by this program: that part is set aside in {}", aside.display()));
        }
        if whole < size {
            file.set_len(whole)?;
        }
        Ok(Diary { file, whole, unwritten: Vec::new(), from: frames, block: new_block()?, last: 0 })
    }

    pub fn note(&mut self, mut entry: Entry) -> Result<()> {
        entry.ids().for_each(|id| *id -= std::mem::replace(&mut self.last, *id));
        Ok(self.block.write_all(&postcard::to_stdvec(&entry)?)?)
    }

    /// Before the run's own file is written: open cuts off what that never came to know. If it fails, the block is written with the next.
    pub fn end_block(&mut self, frames: u64) -> Result<()> {
        let block = std::mem::replace(&mut self.block, new_block()?).finish()?;
        let head = Head { format: FORMAT, from: std::mem::replace(&mut self.from, frames), to: frames, size: block.len() as u64 };
        self.last = 0;
        self.unwritten.extend([head.bytes(), block].concat());
        let written = self.file.write_all_at(&self.unwritten, self.whole).and_then(|()| self.file.sync_data());
        if written.is_err() {
            let _ = self.file.set_len(self.whole);
        }
        written?;
        self.whole += self.unwritten.len() as u64;
        self.unwritten.clear();
        Ok(())
    }
}

/// Every entry from first to last, with the run's frames after it. Where the diary was away for a while, those of then are missing. It ends where zeros or a
/// part of a block do, as a power cut leaves them.
pub fn read(run: &Path) -> Result<impl Iterator<Item = Result<(u64, Entry)>>> {
    let path = beside(run);
    let mut file = BufReader::new(File::open(&path).with_context(|| format!("{}", path.display()))?);
    let blocks = std::iter::from_fn(move || {
        let head = Head::read(&mut file).filter(|head| head.format != 0)?;
        if head.format != FORMAT {
            return Some(Err(anyhow!("the diary's format is {} and this program's is {FORMAT}", head.format)));
        }
        let mut block = Vec::new();
        let read = (&mut file).take(head.size).read_to_end(&mut block);
        let is_whole = block.len() as u64 == head.size;
        (read.is_err() || is_whole).then(|| { read?; Ok((head.from, zstd::decode_all(&block[..])?)) })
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

/// As read, and nothing where there is no diary.
fn read_if_there(run: &Path) -> Result<impl Iterator<Item = Result<(u64, Entry)>>> {
    Ok(beside(run).exists().then(|| read(run)).transpose()?.into_iter().flatten())
}

/// Adds the way to every save the diary tells of, if there is one.
pub fn recall(run: &Path, lines: &mut Lines) -> Result<()> {
    for entry in read_if_there(run)? {
        entry?.1.legs().into_iter().for_each(|(id, leg)| lines.recall(id, leg));
    }
    Ok(())
}

/// Every save the diary tells of, if there is one, with the run's frames when it was made.
pub fn saves(run: &Path) -> Result<Vec<(u64, Made)>> {
    let mut saves = Vec::new();
    for entry in read_if_there(run)? {
        if let (frames, Entry::Tried { saves: made, .. }) = entry? {
            saves.extend(made.into_iter().map(|made| (frames, made)));
        }
    }
    Ok(saves)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::counts::{self, Kind};
    use crate::goals::Sent;
    use crate::dreams::{Again, Found, Less, Move};
    use crate::lend::{End, Thing};
    use crate::progress::{KnownWay, Need, Saver, Took};

    fn told(run: &Path) -> Vec<u64> {
        read(run).unwrap().map(|entry| entry.unwrap().0).collect()
    }

    /// One of each kind, and in them something of all that they can tell.
    fn entries() -> [Entry; 3] {
        let numbers = [Move::down(300), Move { byte: 300, rises: true }];
        let found = numbers.map(|number| Found { number, marks: vec![(1, 2, 2)], wins: 7, tries: 8, at: Some(3), before: None, began: None }).to_vec();
        let took = vec![Thing { byte: 300, bits: 255, least: 4 }];
        let ends = vec![End { room: [0, 0], took, at: 2, through: vec![[-1, 2]] }];
        let dream = Dream { room: [-1, 2], asked_at: 3, ends, found, again: vec![Again { number: numbers[0], held: 5, failed: 6 }], tries: Some(16), less: Some(Less { end: [1, 2], lent: vec![Thing { byte: 3, bits: 255, least: 7 }] }), frames: 9, seed: -5 };
        let there = Place::Scroll { room: [1, 2], cell: [3, 4], pushed: Some((numbers[1], 5)) };
        let saves = [(1, there), (3, Place::Beaten)].map(|(id, place)| Made { id: Id(id), place, steps: 1 }).to_vec();
        let aim = Some(Aim { end: [7, 8], next: Some([6, 8]), first: Some((300, 2)), sent: Sent::Nearest { price: 400, halvings: 5 } });
        let number = Goal::Hold { what: counts::Entry { byte: 300, mask: 255, kind: Kind::Down }, least: 9, only_in: Some([1, 2]), from: None };
        let way = KnownWay { room: [7, 7], moves: Some(number), took: vec![Took { items: [number].into(), dreams: 3, held_by: 400 }] };
        let saver = Saver { id: Id(3), room: [6, 7], price: 400, lacks: [number].into() };
        let goal = Progress { goal: Goal::Stand([7, 8]), ways: vec![way.clone()], needs: vec![Need { goal: number, held_by: 400, ways: vec![way] }], going: 300, next_door: 20, lost: 2, left_out: Some(500), foremost: Some(saver.clone()), fullest: Some(saver) };
        [Entry::Dreamt(vec![dream]), Entry::Tried { start: Id(9), aim, how: How::Hands, frames: 7, came: vec![[1, 2]], presses: vec![255], saves, won: vec![Goal::Stand([1, 2]), number] }, Entry::Goals(vec![goal])]
    }

    #[test]
    fn diaries_hold_what_this_format_says() {
        let mut sum = rustc_hash::FxHasher::default();
        std::hash::Hasher::write(&mut sum, &postcard::to_stdvec(&entries()).unwrap());
        assert_eq!(std::hash::Hasher::finish(&sum) as u32, 153669588, "what a diary holds changed, and it is read by position, whatever a field's default: raise FORMAT, and then put this number here");
    }

    #[test]
    fn how_a_try_went_reads_as_whether_hands_played_it_did() {
        assert_eq!(postcard::to_stdvec(&[How::Random, How::Hands]).unwrap(), postcard::to_stdvec(&[false, true]).unwrap());
    }

    /// A block that tells of the frame before this many.
    fn end_block(diary: &mut Diary, frames: u64) -> Result<()> {
        diary.note(Entry::Dreamt(vec![Dream { frames: 1, ..Dream::default() }])).unwrap();
        diary.end_block(frames)
    }

    fn with_blocks(run: &Path, count: u64) -> Diary {
        let mut diary = Diary::open(run, 0).unwrap();
        (1..=count).for_each(|frames| end_block(&mut diary, frames).unwrap());
        diary
    }

    /// What was set aside in the folder, which has nothing else but the diary.
    fn aside(folder: &Path) -> Vec<Vec<u8>> {
        let files = std::fs::read_dir(folder).unwrap().map(|file| file.unwrap().path());
        files.filter(|file| file.extension().unwrap() != "diary").map(|file| { let bytes = std::fs::read(&file).unwrap(); std::fs::remove_file(file).unwrap(); bytes }).collect()
    }

    #[test]
    fn a_diary_goes_on_from_its_last_whole_block_and_what_cannot_be_read_is_set_aside() {
        let folder = tempfile::tempdir().unwrap();
        let run = folder.path().join("run");
        with_blocks(&run, 3);
        let whole = std::fs::read(beside(&run)).unwrap();
        let block = whole.len() / 3;
        assert_eq!(block * 3, whole.len());
        let zeroed = |from: usize, to: usize| [&whole[..from], &vec![0; to - from], &whole[to..]].concat();
        let (head, end) = (Head::SIZE as usize, whole.len());
        let of_another_format = [&Head { format: FORMAT - 1, from: 0, to: 1, size: 0 }.bytes()[..], &whole].concat();
        let cases = [
            (vec![0; 64], 0), (whole[..9].to_vec(), 0), (zeroed(0, end), 0), ([&whole[..], &[0; 64]].concat(), 3), ([&whole[..], &[7; 64]].concat(), 3), (whole[..end - 1].to_vec(), 2),
            (zeroed(2 * block + head, end), 2), (zeroed(block + head, end), 1), (zeroed(end - 1, end), 2), (zeroed(block, block + head), 1), (of_another_format, 0), (whole.clone(), 3),
        ];
        for (bytes, left) in cases {
            std::fs::write(beside(&run), &bytes).unwrap();
            let mut diary = Diary::open(&run, 3).unwrap();
            assert_eq!(told(&run), (1..=left).collect::<Vec<_>>(), "of {bytes:?}");
            let cut = bytes[left as usize * block..].to_vec();
            assert_eq!(aside(folder.path()), if cut.is_empty() { vec![] } else { vec![cut] });
            end_block(&mut diary, 4).unwrap();
            assert_eq!(told(&run), (1..=left).chain([4]).collect::<Vec<_>>());
        }
    }

    #[test]
    fn what_is_told_of_later_than_the_runs_file_never_happened() {
        let folder = tempfile::tempdir().unwrap();
        let run = folder.path().join("run");
        with_blocks(&run, 3);
        Diary::open(&run, 2).unwrap();
        assert_eq!((told(&run), aside(folder.path())), (vec![1, 2], vec![]));
    }

    #[test]
    fn a_diary_can_be_read_up_to_where_a_power_cut_left_it() {
        let folder = tempfile::tempdir().unwrap();
        let run = folder.path().join("run");
        with_blocks(&run, 3);
        let whole = std::fs::read(beside(&run)).unwrap();
        for (bytes, left) in [([&whole[..], &[0; 99]].concat(), 3), (whole[..whole.len() - 1].to_vec(), 2), (whole[..whole.len() / 3 + 5].to_vec(), 1)] {
            std::fs::write(beside(&run), &bytes).unwrap();
            assert_eq!(told(&run), (1..=left).collect::<Vec<_>>());
        }
    }

    #[test]
    fn a_block_that_cannot_be_written_is_written_with_the_next() {
        let folder = tempfile::tempdir().unwrap();
        let run = folder.path().join("run");
        let mut diary = with_blocks(&run, 2);
        let writable = std::mem::replace(&mut diary.file, File::open(beside(&run)).unwrap());
        assert!(end_block(&mut diary, 3).is_err());
        diary.file = writable;
        end_block(&mut diary, 4).unwrap();
        assert_eq!(told(&run), [1, 2, 3, 4]);
    }

    #[test]
    fn what_was_told_is_read_as_it_was() {
        let folder = tempfile::tempdir().unwrap();
        let run = folder.path().join("run");
        let mut diary = Diary::open(&run, 0).unwrap();
        entries().into_iter().for_each(|entry| diary.note(entry).unwrap());
        diary.end_block(16).unwrap();
        assert_eq!(read(&run).unwrap().map(|entry| entry.unwrap().1).collect::<Vec<_>>(), entries());
    }
}
