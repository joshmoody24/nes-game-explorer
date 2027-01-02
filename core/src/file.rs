//! A run's file: what the run knew when it was last written, and what she pressed to each living save. It holds no states but those the run began from:
//! the others are played again. It is written whole, beside the old one and then in its place, so a kill leaves one or the other.
#![forbid(unsafe_code)]
use std::fs::File;
use std::io::{BufReader, BufWriter, Read, Write};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use anyhow::{ensure, Context, Result};
use rustc_hash::{FxHashMap, FxHashSet};
use serde::{Deserialize, Serialize};

use crate::lines::Id;
use crate::packed::Packed;
use crate::place::sprite_look;
use crate::player::Whereabouts;
use crate::pool::Pool;
use crate::world::World;

/// Fields are written by name, so a later program goes on with this one's files after it dropped a field, or added one that says what it is where there was
/// none (serde's default). Raise this when a field anywhere means something else than before, or holds another type, or game.rs's
/// PRESSES or CELL changed: then a file from before is refused.
/// Format 37 files from before counted items were recorded whole-byte relearn those pickup rooms on new tries.
pub const FORMAT: u32 = 37;

const LEVEL: i32 = 9; // of zstd

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Began {
    pub rom: String,
    pub whereabouts: Whereabouts,
    /// The state where play begins (Packer)
    pub first: Vec<u8>,
}

/// A run as it was read from its file.
#[derive(Debug)]
pub struct Stored {
    pub began: Began,
    /// Its saves have no states yet: played gives them
    pub world: World,
    /// Of each state that played must come to
    sums: FxHashMap<Id, u32>,
}

#[derive(Serialize)]
struct Writing<'a> {
    began: &'a Began,
    world: &'a World,
    /// In the order of World::states
    sums: Vec<u32>,
}

/// Writing, as it is read
#[derive(Deserialize)]
struct Written {
    began: Began,
    world: World,
    sums: Vec<u32>,
}

impl Stored {
    pub fn read(path: &Path) -> Result<Self> {
        Self::of(File::open(path).with_context(|| format!("{}", path.display()))?).with_context(|| format!("{}", path.display()))
    }

    fn of(mut file: File) -> Result<Self> {
        let format = format(&mut file)?;
        ensure!(
            format == FORMAT,
            "the file's format is {format} and this program's is {FORMAT}; go on with the program that began it, or one whose core/src/file.rs has \
            the file's FORMAT (some other number: from before Dec 27, 2026, when a run was a log)"
        );
        let mut reader = rmp_serde::Deserializer::new(BufReader::new(zstd::Decoder::new(file)?));
        let Written { began, mut world, sums } = Written::deserialize(&mut reader).context("the file is damaged")?;
        let left = reader.into_inner().read_to_end(&mut Vec::new()).context("the file is damaged")?;
        ensure!(left == 0, "the file is damaged: it goes on after its end");
        let sums = world.states().map(|(id, _)| id).zip(sums).collect();
        world.archive.give_places();
        world.learn_pushed();
        Ok(Stored { began, world, sums })
    }

    /// The world as it was, its saves' states played again from their buttons and held to what they were; and which came out different and are gone.
    pub fn played(mut self, pool: &Pool) -> Result<(World, Vec<Id>)> {
        let known = self.world.states().map(|(id, _)| id).collect();
        let lines = Arc::new(std::mem::take(&mut self.world.lines));
        let states = lines.states(pool, known)?;
        self.world.lines = Arc::into_inner(lines).expect("what the threads were given is free once they told");
        let elsewhere = self.led_elsewhere(&states)?;
        let Stored { mut world, .. } = self;
        let gone = world.lose(&elsewhere);
        let living: Vec<Packed> = world.archive.saves().map(|(id, _)| states[&id].clone()).collect();
        let looks = pool.map(living, |player, state| Ok(sprite_look(&player.console.whole_memory(&player.packer.unpack(state)?))))?;
        world.give_back(&states, looks)?;
        Ok((world, gone))
    }

    /// The saves whose state here isn't what the file was written with. If that is most of the living, it isn't the saves' fault.
    pub fn led_elsewhere(&self, states: &FxHashMap<Id, Packed>) -> Result<FxHashSet<Id>> {
        let elsewhere: FxHashSet<Id> = self.sums.iter().filter(|(id, &sum)| states.get(id).is_some_and(|state| state.sum() != sum)).map(|(id, _)| *id).collect();
        let (all, gone) = (self.world.archive.len(), self.world.archive.saves().filter(|(id, _)| elsewhere.contains(id)).count());
        ensure!(2 * gone <= all, "the buttons of {gone} saves of {all} led somewhere else: is it this core and game?");
        Ok(elsewhere)
    }

    /// The sum of a living save's state.
    pub fn sum(&self, id: Id) -> Option<u32> {
        self.sums.get(&id).copied()
    }
}

fn format(mut file: impl Read) -> Result<u32> {
    let mut format = [0; 4];
    file.read_exact(&mut format).context("no run can be read from the file")?;
    Ok(u32::from_le_bytes(format))
}

/// Returns the file's size.
fn write(file: &File, began: &Began, world: &World) -> Result<u64> {
    let sums = world.states().map(|(_, state)| state.sum()).collect();
    let mut packed = zstd::Encoder::new(file, LEVEL)?;
    packed.get_mut().write_all(&FORMAT.to_le_bytes())?;
    packed.include_checksum(true)?;
    let mut packed = BufWriter::with_capacity(1 << 17, packed);
    Writing { began, world, sums }.serialize(&mut rmp_serde::Serializer::new(&mut packed).with_struct_map())?;
    packed.into_inner().map_err(|error| error.into_error())?.finish()?.sync_all()?;
    Ok(file.metadata()?.len())
}

/// Writes a new run's file, unless one is there already.
pub fn begin(path: &Path, began: &Began, world: &World) -> Result<()> {
    let folder = path.parent().filter(|folder| *folder != Path::new("")).unwrap_or(Path::new("."));
    let file = tempfile::NamedTempFile::new_in(folder)?;
    write(file.as_file(), began, world)?;
    file.persist_noclobber(path).with_context(|| format!("{} is there already", path.display()))?;
    Ok(())
}

/// Another file of the run. Its whole name goes before, for runs seed.1 and seed.2 must share none.
pub fn beside(run: &Path, what: &str) -> PathBuf {
    let mut name = run.as_os_str().to_owned();
    name.push(format!(".{what}"));
    name.into()
}

/// A run's file while a program plays the run: no other can.
pub struct Held {
    path: PathBuf,
    began: Began,
    file: File,
    pub size: u64,
}

impl Held {
    pub fn open(path: &Path) -> Result<(Self, Stored)> {
        let other = || format!("{}: another program plays it", path.display());
        let file = File::open(path).with_context(|| format!("{}", path.display()))?;
        file.try_lock().with_context(other)?;
        // Whoever held it may have put another in its place since it was opened.
        ensure!(file.metadata()?.ino() == std::fs::metadata(path)?.ino(), other());
        let stored = Stored::read(path)?;
        let size = file.metadata()?.len();
        Ok((Held { path: path.into(), began: stored.began.clone(), file, size }, stored))
    }

    /// Leaves the file as it is under another name when the next is written.
    pub fn set_aside(&self, frames: u64) -> Result<PathBuf> {
        let aside = beside(&self.path, &format!("{frames}.run"));
        if !aside.exists() {
            std::fs::hard_link(&self.path, &aside).with_context(|| format!("{}", aside.display()))?;
        }
        Ok(aside)
    }

    pub fn write(&mut self, world: &World) -> Result<()> {
        let next = beside(&self.path, "next");
        let written = || -> Result<(File, u64)> {
            let file = File::create(&next)?;
            file.try_lock()?;
            let size = write(&file, &self.began, world)?;
            std::fs::rename(&next, &self.path)?;
            Ok((file, size))
        }();
        if written.is_err() {
            let _ = std::fs::remove_file(&next);
        }
        (self.file, self.size) = written.with_context(|| format!("{} can't be written, and stays as it was", self.path.display()))?;
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::archive::Save;
    use crate::counts::{Entry, Hoard, Kind, Memories, Tally};
    use crate::fights::{Costs, Taken};
    use crate::game::{CELL, PRESSES};
    use crate::dreams::{Again, Dream, Found, Move};
    use crate::lend::{End, Thing};
    use crate::loans::lent;
    use crate::packed::Packer;
    use crate::place::{Place, Point};
    use crate::play::{Find, Tried};
    use crate::supplies::Evidence;

    const NUMBER: Move = Move::down(2);

    /// A run in which every kind of thing happened that a file tells of.
    fn stored() -> (Began, World) {
        let began = Began { rom: "rom".into(), whereabouts: Whereabouts::default(), first: vec![1; 9] };
        let mut packer = Packer::new(&began.first).unwrap();
        let mut world = World::new(vec![0; 4], &[3], 100);
        let mut tally = Tally::new(vec![0; 4], &[3]);
        tally.count(&[0; 4], &[1, 0, 0, 0], Some([5, 6]));
        let mut evidence = Evidence::default();
        evidence.add(1, &[[1, -2, 3, 0, 0, 0, 0, 0, 4]], vec![([1, -2], Some(3))], 14);
        let dream = Dream { room: [0, 0], found: vec![Found { number: NUMBER, marks: vec![(0, 1, 1)], wins: 9, tries: 9, at: None, before: None, began: None }], again: vec![Again { number: NUMBER, held: 2, failed: 0 }], frames: 56, ..Dream::default() };
        (world.tally, world.made) = (tally, 58);
        world.dreamt(vec![(dream.clone(), None)]);
        let mut save = |parent, room: i64, left: u8, held: Vec<u8>| {
            let place = Place::Scroll { room: [room, 0], cell: [room, 1], pushed: Some((NUMBER, left)) };
            Save::new(parent, place, Find { held, length: 7, position: [4, 5], before: Some([1, 0]), look: 6, state: packer.pack(&[left; 9]).unwrap() })
        };
        let kinds = [(0, 1, Kind::Item), (1, 255, Kind::Proven)];
        let hoard = Hoard(kinds.map(|(byte, mask, kind)| Entry { byte, mask, kind }).to_vec());
        world.judged(evidence, Some((hoard, Vec::new())));
        let first = save(Id(0), 1, 9, vec![0, 0]);
        world.begin(first.clone(), &[0, 0, 9, 0]);
        world.tried(Tried { start: Id(1), before: None, held: vec![0, 0], gave: [((1, 255), [1, 0])].into(), for_a_goal: true, frames: 27, came: vec![[1, 0], [0, 0]], began: vec![0, 0], most: vec![1, 2], seen_bits: vec![1, 2], landed: Default::default(), landed_by: Default::default(), memories: Some(Memories { before: vec![0, 0, 9, 0], after: vec![1, 2, 8, 0], room: Some([0, 0]), screens: [2, 0] }) });
        let inside = save(Id(1), 0, 8, vec![1, 2]);
        world.found(&first, vec![3], inside.clone(), &[1, 2, 8, 0]);
        world.found(&inside, vec![4], save(Id(2), 0, 7, vec![1, 0]), &[1, 0, 7, 0]);
        let thing = Thing { byte: 0, bits: 1, least: 1 };
        world.dreamt(vec![(Dream { room: [1, 0], frames: 61, seed: 5, asked_at: 27, ends: vec![End { room: [7, 7], at: 3, through: vec![[1, 0]] }], drawn: true, tries: Some(7), ..Dream::default() }, Some(lent(&[thing], &[thing])))]);
        world.dreamt(vec![(dream, None)]);
        world.lent.see(&[thing], 28);
        let costs = Costs { supplies: [(1, Taken { gone: -4, steps: 2, tries: [[6, 1], [5, 3]] })].into(), made_by: [7, 7, 5].into() };
        world.costs.insert(([0, 0], Entry { byte: 2, mask: 255, kind: Kind::Down }), costs);
        world.forget_the_dead();
        (began, world)
    }

    #[test]
    fn files_hold_what_this_format_says() {
        let (began, world) = stored();
        assert!(world.archive.len() == 3 && !world.archive.hoard.0.is_empty() && !world.pushed.is_empty());
        let mut sum = rustc_hash::FxHasher::default();
        std::hash::Hasher::write(&mut sum, &rmp_serde::to_vec_named(&(began, world, &*PRESSES, CELL)).unwrap());
        assert_eq!(std::hash::Hasher::finish(&sum) as u32, 3092880371, "what a file holds changed: see what FORMAT says, and then put this number here");
    }

    #[test]
    fn runs_whose_names_differ_after_a_dot_are_written_side_by_side() {
        let folder = tempfile::tempdir().unwrap();
        let (began, world) = stored();
        let [mut one, mut other] = ["seed.1", "seed.2"].map(|name| {
            let path = folder.path().join(name);
            begin(&path, &began, &world).unwrap();
            Held::open(&path).unwrap().0
        });
        let half_written = File::create(beside(&other.path, "next")).unwrap();
        one.write(&world).unwrap();
        assert_eq!(half_written.metadata().unwrap().nlink(), 1, "nobody took it");
        assert_ne!(one.set_aside(9).unwrap(), other.set_aside(9).unwrap());
        other.write(&world).unwrap();
    }

    #[test]
    fn a_file_of_another_program_is_refused() {
        let folder = tempfile::tempdir().unwrap();
        let path = folder.path().join("a.run");
        let (began, world) = stored();
        begin(&path, &began, &world).unwrap();
        let whole = std::fs::read(&path).unwrap();
        let told = |bytes: Vec<u8>| {
            std::fs::write(&path, bytes).unwrap();
            Stored::read(&path).map_or_else(|error| format!("{error:#}"), |_| "read".into())
        };
        let packed = |bytes: &[u8]| [&FORMAT.to_le_bytes()[..], &zstd::encode_all(bytes, LEVEL).unwrap()].concat();
        let inside = zstd::decode_all(&whole[4..]).unwrap();
        assert_eq!(told(packed(&inside)), "read");
        assert!(told(packed(&[&inside[..], &[0]].concat())).contains("goes on after its end"));
        assert!(told([&(FORMAT + 1).to_le_bytes(), &whole[4..]].concat()).contains(&format!("the file's format is {}", FORMAT + 1)));
        assert!(told(Vec::new()).contains("no run can be read"));
    }

    #[test]
    #[should_panic(expected = "once it was played again")]
    fn nobody_reckons_turns_by_a_file_whose_saves_were_not_played_again() {
        let (began, world) = stored();
        let folder = tempfile::tempdir().unwrap();
        let path = folder.path().join("a.run");
        begin(&path, &began, &world).unwrap();
        let archive = Stored::read(&path).unwrap().world.archive;
        archive.saves().for_each(|one| drop(crate::choice::weights(&[one])));
    }

    #[test]
    fn a_file_whose_saves_have_places_by_a_number_that_counts_no_more_is_read_without_them() {
        let (began, mut world) = stored();
        let sums: Vec<_> = world.archive.saves().map(|(id, save)| (id, save.state.sum())).collect();
        world.dreams.clear();
        assert!(world.archive.split_by_numbers() > 0);
        let folder = tempfile::tempdir().unwrap();
        let path = folder.path().join("a.run");
        begin(&path, &began, &world).unwrap();
        let read = Stored::read(&path).unwrap();
        assert_eq!(read.world.archive.split_by_numbers(), 0);
        assert!(sums.into_iter().all(|(id, sum)| read.sum(id) == Some(sum)));
    }

    #[test]
    fn a_file_with_a_field_nobody_knows_is_read() {
        #[derive(Serialize)]
        struct More<'a> {
            dropped_since: Vec<Option<Point>>,
            #[serde(flatten)]
            stored: Writing<'a>,
        }
        let (began, world) = stored();
        let more = More { dropped_since: vec![Some([1, 2]), None], stored: Writing { began: &began, world: &world, sums: Vec::new() } };
        let bytes = [&FORMAT.to_le_bytes()[..], &zstd::encode_all(&rmp_serde::to_vec_named(&more).unwrap()[..], LEVEL).unwrap()].concat();
        let file = tempfile::NamedTempFile::new().unwrap();
        std::fs::write(file.path(), bytes).unwrap();
        let read = Stored::read(file.path()).unwrap().world;
        assert_eq!((read.lines, read.pushed), (world.lines, world.pushed));
    }
}
