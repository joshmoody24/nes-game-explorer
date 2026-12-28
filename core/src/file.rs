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
use crate::play::Rules;
use crate::pool::Pool;
use crate::world::World;

/// Fields are written by name, so a later program goes on with this one's files after it dropped a field, or added one that says what it is where there was
/// none (serde's default). Raise this when a field means something else than before, or holds another type: then a file from before is refused, or put right as it is read.
pub const FORMAT: u32 = 25;

/// Until Dec 28, 2026: a dream could take a room for the one beside it (World::forget_unseen_ends).
const BY_THE_TRYS_POSITION: u32 = 24;

/// Until Dec 27, 2026: three ways of dreaming took turns (World::take_lendings).
const IN_THREE_WAYS: u32 = 23;

/// Until Dec 27, 2026: its tries were noted by what counted at the time (World::note_by_what_dreams_took).
const BY_WHAT_COUNTED: u32 = 22;

const LEVEL: i32 = 9; // of zstd

#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Began {
    pub rom: String,
    /// run::Settings as JSON
    pub settings: String,
    /// The digest of the file of starts it began from
    pub from: Option<String>,
    /// The state where play begins (Packer)
    pub first: Vec<u8>,
}

/// A run as its file has it.
#[derive(Debug, Deserialize)]
pub struct Stored {
    pub began: Began,
    /// Its saves have no states yet: played gives them
    pub world: World,
    /// Of each state that played must come to, in the order of World::states
    sums: Vec<u32>,
}

/// Stored, as it is written
#[derive(Serialize)]
struct Writing<'a> {
    began: &'a Began,
    world: &'a World,
    sums: Vec<u32>,
}

impl Stored {
    pub fn read(path: &Path) -> Result<Self> {
        Self::of(File::open(path).with_context(|| format!("{}", path.display()))?).with_context(|| format!("{}", path.display()))
    }

    fn of(mut file: File) -> Result<Self> {
        let format = format(&mut file)?;
        ensure!(
            (BY_WHAT_COUNTED..=FORMAT).contains(&format),
            "the file's format is {format} and this program's is {FORMAT}; go on with the program that began it, or one whose core/src/file.rs has \
            the file's FORMAT (some other number: from before Dec 27, 2026, when a run was a log)"
        );
        let mut reader = rmp_serde::Deserializer::new(BufReader::new(zstd::Decoder::new(file)?));
        let mut stored = Stored::deserialize(&mut reader).context("the file is damaged")?;
        let left = reader.into_inner().read_to_end(&mut Vec::new()).context("the file is damaged")?;
        ensure!(left == 0, "the file is damaged: it goes on after its end");
        if format <= IN_THREE_WAYS {
            stored.world.take_lendings();
        }
        if format == BY_WHAT_COUNTED {
            stored.world.note_by_what_dreams_took();
        }
        if format <= BY_THE_TRYS_POSITION {
            stored.world.forget_unseen_ends();
        }
        stored.world.name_bosses();
        Ok(stored)
    }

    /// The world as it was, its saves' states played again from their buttons and held to what they were; and which came out different and are gone.
    /// If most do, it isn't the saves' fault.
    pub fn played(self, pool: &Pool, rules: &Arc<Rules>) -> Result<(World, Vec<Id>)> {
        let Stored { mut world, sums, .. } = self;
        let sums: FxHashMap<Id, u32> = world.states().map(|(id, _)| id).zip(sums).collect();
        let lines = Arc::new(std::mem::take(&mut world.lines));
        let states = lines.states(pool, rules, sums.keys().copied().collect())?;
        world.lines = Arc::into_inner(lines).expect("what the threads were given is free once they told");
        world.archive.give_places();
        let count = |world: &World| [world.archive.len(), world.archive.with_sleepers().count()];
        let were = count(&world);
        let gone = world.lose(&sums.into_iter().filter(|(id, sum)| states[id].sum() != *sum).map(|(id, _)| id).collect());
        let most_are_left = count(&world).iter().zip(were).all(|(are, were)| 2 * are >= were);
        ensure!(most_are_left, "the buttons of {} saves of {} led somewhere else, save {}'s among them: is it this core and game?", gone.len(), were[1], gone[0].0);
        let living: Vec<Packed> = world.archive.with_sleepers().map(|(id, _)| states[&id].clone()).collect();
        let looks = pool.map(living, |player, state| Ok(sprite_look(&player.console.whole_memory(&player.packer.unpack(state)?))))?;
        world.give_back(&states, looks)?;
        Ok((world, gone))
    }

    /// The living saves whose state here isn't what the file was written with. If that is most of them, it isn't the saves' fault.
    pub fn led_elsewhere(&self, states: &FxHashMap<Id, Packed>) -> Result<FxHashSet<Id>> {
        let living: FxHashSet<Id> = self.world.archive.with_sleepers().map(|(id, _)| id).collect();
        let written = self.world.states().map(|(id, _)| id).zip(&self.sums).filter(|(id, _)| living.contains(id));
        let elsewhere: FxHashSet<Id> = written.filter(|(id, &sum)| states[id].sum() != sum).map(|(id, _)| id).collect();
        ensure!(2 * elsewhere.len() <= living.len(), "the buttons of {} saves of {} led somewhere else: is it this core and game?", elsewhere.len(), living.len());
        Ok(elsewhere)
    }

    /// The sum of a living save's state.
    pub fn sum(&self, id: Id) -> Option<u32> {
        self.world.states().zip(&self.sums).find(|((of, _), _)| *of == id).map(|(_, &sum)| sum)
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
        let held = Held { path: path.into(), began: stored.began.clone(), file, size };
        if format(&held.file)? != FORMAT {
            held.set_aside(stored.world.frames)?; // the program that began it can't read what this one writes
        }
        Ok((held, stored))
    }

    /// Leaves the file as it is under another name when the next is written.
    pub fn set_aside(&self, frames: u64) -> Result<PathBuf> {
        let aside = self.path.with_extension(format!("{frames}.run"));
        if !aside.exists() {
            std::fs::hard_link(&self.path, &aside).with_context(|| format!("{}", aside.display()))?;
        }
        Ok(aside)
    }

    pub fn write(&mut self, world: &World) -> Result<()> {
        let next = self.path.with_extension("next");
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
    use crate::roads::Holding;
    use super::*;
    use crate::archive::Save;
    use crate::counts::{Entry, Hoard, Kind, Pickups, Tally};
    use crate::dreams::{read_of_any_time, Again, Boss, Dream, Found, Mark, Move, A_TRY};
    use crate::lend::{End, Thing};
    use crate::packed::Packer;
    use crate::place::{Place, Point};
    use crate::play::Find;
    use crate::supplies::Evidence;
    use crate::world::{Learnt, Memories, Tried};

    const HEALTH: Move = Move::down(2);

    /// A run in which every kind of thing happened that a file tells of.
    fn stored() -> (Began, World) {
        let began = Began { rom: "rom".into(), settings: "settings".into(), from: Some("from".into()), first: vec![1; 9] };
        let mut packer = Packer::new(&began.first).unwrap();
        let mut world = World::new(vec![0; 4], &[3], 100);
        let mut tally = Tally::new(vec![0; 4]);
        tally.count(&[0; 4], &[1, 0, 0, 0], Some([5, 6]));
        let mut evidence = Evidence::default();
        evidence.add(1, &[[1, -2, 3, 0, 0, 0, 0, 4]], 14);
        let dream = Dream { room: [0, 0], found: vec![Found { number: HEALTH, marks: vec![(0, 1, 1)], wins: 9, tries: 9 }], again: vec![Again { number: HEALTH, held: 1, failed: 0 }], frames: 56, ..Dream::default() };
        world.learnt(Learnt { tally, pickups: Pickups::new(&[3]), evidence: evidence.clone(), dreams: vec![dream.clone()], made: 58 });
        let mut save = |parent, room: i64, health: u8, held: Vec<u8>| {
            let place = Place::Scroll { room: [room, 0], cell: [room, 1], health: Some((HEALTH, health)) };
            Save::new(parent, place, Find { held, length: 7, position: [4, 5], before: Some([1, 0]), look: 6, state: packer.pack(&[health; 9]).unwrap() }, vec![9, 10])
        };
        let kinds = [(0, 1, Kind::Item), (1, 255, Kind::Proven)];
        let hoard = Hoard(kinds.map(|(byte, mask, kind)| Entry { byte, mask, kind }).to_vec());
        world.judged(evidence, Some((hoard, Vec::new())));
        let first = save(Id(0), 1, 9, vec![0, 0]);
        world.begin(vec![1, 2], first.clone(), &[0, 0, 9, 0]);
        world.tried(Tried { start: Id(1), spot: Some([3, 4]), before: None, held: vec![0, 0], for_a_goal: true, frames: 27, stayed: true, acquired: vec![(0, 1)], in_play: vec![1], came: vec![[1, 0], [0, 0]], won: vec![1, 2] });
        let inside = save(Id(1), 0, 8, vec![1, 2]);
        world.found(&first, vec![3], inside.clone(), &Memories { before: vec![0, 0, 9, 0], now: vec![1, 2, 8, 0] });
        world.found(&inside, vec![4], save(Id(2), 0, 7, vec![1, 0]), &Memories { before: vec![1, 2, 8, 0], now: vec![1, 0, 7, 0] });
        let thing = Thing { byte: 0, bits: 1, least: 1 };
        world.dreamt(vec![Dream { room: [1, 0], frames: 61, seed: 5, ends: vec![End { room: [7, 7], took: vec![thing], at: 3 }], tries: Some(7), ..Dream::default() }]);
        world.dreamt(vec![dream]);
        world.forget_the_dead();
        (began, world)
    }

    #[test]
    fn files_hold_what_this_format_says() {
        let (began, world) = stored();
        assert!(world.archive.len() == 3 && !world.archive.hoard.0.is_empty() && !world.gained.is_empty() && !world.bosses.is_empty());
        let mut sum = rustc_hash::FxHasher::default();
        std::hash::Hasher::write(&mut sum, &rmp_serde::to_vec_named(&(began, world)).unwrap());
        assert_eq!(std::hash::Hasher::finish(&sum) as u32, 3486061592, "what a file holds changed: see what FORMAT says, and then put this number here");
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
    fn a_file_from_when_tries_were_noted_by_what_counted_is_read_as_if_what_it_does_not_say_was_none() {
        let (began, mut world) = stored();
        world.roads.tried(0, &Holding::default());
        let folder = tempfile::tempdir().unwrap();
        let path = folder.path().join("a.run");
        begin(&path, &began, &world).unwrap();
        assert_eq!(Stored::read(&path).unwrap().world.roads, world.roads);
        let bytes = [&BY_WHAT_COUNTED.to_le_bytes(), &std::fs::read(&path).unwrap()[4..]].concat();
        std::fs::write(&path, &bytes).unwrap();
        world.note_by_what_dreams_took();
        let (mut held, read) = Held::open(&path).unwrap();
        assert_eq!(read.world.roads, world.roads);
        held.write(&read.world).unwrap();
        drop(held);
        drop(Held::open(&path).unwrap());
        assert_eq!(Stored::read(&path).unwrap().world.roads, world.roads);
        let beside: Vec<_> = std::fs::read_dir(folder.path()).unwrap().map(|entry| entry.unwrap().path()).filter(|entry| *entry != path).collect();
        assert_eq!(beside.iter().map(|path| std::fs::read(path).unwrap()).collect::<Vec<_>>(), [bytes], "the program that began it can go on with it");
    }

    #[test]
    fn a_file_from_when_a_dream_could_count_a_room_too_far_forgets_who_came_where_nobody_stood() {
        let (began, mut world) = stored();
        let ends = |rooms: &[Point]| rooms.iter().map(|&room| End { room, took: Vec::new(), at: 1 }).collect::<Vec<_>>();
        let stood_in = *world.rooms.keys().next().unwrap();
        world.dreams = vec![Dream { room: [1, 0], ends: ends(&[[7, 7], stood_in]), tries: Some(3), ..Dream::default() }];
        let read = |format: u32| {
            let file = tempfile::NamedTempFile::new().unwrap();
            write(file.as_file(), &began, &world).unwrap();
            let bytes = [&format.to_le_bytes(), &std::fs::read(file.path()).unwrap()[4..]].concat();
            std::fs::write(file.path(), bytes).unwrap();
            Stored::read(file.path()).unwrap().world.dreams
        };
        assert_eq!(read(FORMAT), world.dreams);
        assert_eq!(read(BY_THE_TRYS_POSITION), [Dream { ends: ends(&[stood_in]), ..world.dreams[0].clone() }]);
    }

    #[test]
    fn a_save_of_a_file_that_does_not_tell_how_many_tries_stayed_has_all_her_turns() {
        let (began, world) = stored();
        assert!(world.archive.saves().any(|(_, save)| save.stayed > 0));
        let mut bytes = rmp_serde::to_vec_named(&Writing { began: &began, world: &world, sums: Vec::new() }).unwrap();
        while let Some(at) = bytes.windows(6).position(|name| name == b"stayed") {
            bytes[at..at + 6].copy_from_slice(b"untold");
        }
        let file = tempfile::NamedTempFile::new().unwrap();
        std::fs::write(file.path(), [&FORMAT.to_le_bytes()[..], &zstd::encode_all(&bytes[..], LEVEL).unwrap()].concat()).unwrap();
        let archive = Stored::read(file.path()).unwrap().world.archive;
        assert!(archive.len() == world.archive.len() && archive.saves().all(|(id, save)| save.stayed == 0 && save.tries == world.archive.get(id).unwrap().tries));
    }

    #[test]
    fn a_file_whose_bosses_lack_some_of_what_their_wins_left_has_them_named_anew() {
        let (began, world) = stored();
        let mut before = world.clone();
        before.bosses.iter_mut().for_each(|boss| boss.death = vec![(3, 1, 1)]);
        let file = tempfile::NamedTempFile::new().unwrap();
        write(file.as_file(), &began, &before).unwrap();
        assert_eq!(Stored::read(file.path()).unwrap().world.bosses, world.bosses);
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
        assert_eq!(Stored::read(file.path()).unwrap().world.lines, world.lines);
    }

    #[test]
    fn numbers_are_read_with_their_way_and_a_byte_alone_falls() {
        let both = [HEALTH, Move { byte: 0, rises: true }];
        let written = rmp_serde::to_vec(&both).unwrap();
        assert_eq!(rmp_serde::from_slice::<[Move; 2]>(&written).unwrap(), both);
        assert_eq!(rmp_serde::from_slice::<Move>(&rmp_serde::to_vec(&2usize).unwrap()).unwrap(), HEALTH);
    }

    #[test]
    fn dreams_from_before_there_was_one_way_are_read_and_price_a_passage_by_all_their_frames() {
        #[derive(Clone, Serialize)]
        struct Old { room: Point, both: bool, left: Vec<Mark>, ends: Vec<Came>, frames: u64 }
        #[derive(Clone, Serialize)]
        struct Came { room: Point, took: Vec<Thing>, without: Option<u8> }
        #[derive(Deserialize)]
        struct Read(#[serde(deserialize_with = "read_of_any_time")] Vec<Dream>);
        #[derive(Serialize)]
        struct OldWorld<'a> { #[serde(flatten)] world: &'a World, ends: Vec<Point>, lendings: Vec<Old> }
        #[derive(Serialize)]
        struct OldStored<'a> { began: &'a Began, world: OldWorld<'a>, sums: Vec<u32> }
        let old = |both, frames| Old { room: [1, 0], both, left: vec![(3, 4, 4)], ends: vec![Came { room: [7, 7], took: Vec::new(), without: None }], frames };
        let read = |old: &[Old]| rmp_serde::from_slice::<Read>(&rmp_serde::to_vec_named(old).unwrap()).unwrap().0;
        let told = |dreams: &[Dream]| dreams.iter().map(|dream| (dream.tries, dream.frames_until([7, 7]), dream.frames)).collect::<Vec<_>>();
        assert_eq!(told(&read(&[old(true, 80), old(false, 80), old(true, 3 * A_TRY)])), [(Some(1), A_TRY, 80), (None, 0, 80), (Some(3), 3 * A_TRY, 3 * A_TRY)]);

        let (began, mut world) = stored();
        let found = vec![Found { number: HEALTH, marks: vec![(0, 1, 1)], wins: 9, tries: 9 }];
        world.dreams = [1, 5].map(|frames| Dream { room: [1, 0], found: found.clone(), tries: Some(1), frames: frames * A_TRY, ..Dream::default() }).to_vec();
        world.bosses = vec![Boss { room: [1, 0], health: HEALTH, death: vec![(0, 1, 1)], signs: Vec::new() }];
        let old = OldStored { began: &began, world: OldWorld { world: &world, ends: Vec::new(), lendings: vec![old(false, 2 * A_TRY), old(false, 9 * A_TRY)] }, sums: Vec::new() };
        let file = tempfile::NamedTempFile::new().unwrap();
        std::fs::write(file.path(), [&23u32.to_le_bytes()[..], &zstd::encode_all(&rmp_serde::to_vec_named(&old).unwrap()[..], LEVEL).unwrap()].concat()).unwrap();
        let world = Stored::read(file.path()).unwrap().world;
        assert_eq!(world.dreams.iter().map(|dream| (dream.frames / A_TRY, dream.tries.unwrap())).collect::<Vec<_>>(), [(1, 1), (2, 2), (5, 1), (9, 9)], "in the order in which they were asked");
        assert_eq!(world.asked_for([7, 7], [1, 0]).len(), 4);
        assert_eq!(world.bosses, [Boss { room: [1, 0], health: HEALTH, death: vec![(0, 1, 1)], signs: vec![(0, 1, 1)] }], "a boss of before counts until he fails");
    }
}
