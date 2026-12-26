//! Which visits at a place are worth keeping (keep.py's rule for tries), and the archive's visits as a try's finds are held against them.
#![forbid(unsafe_code)]
use std::fs::File;
use std::os::unix::fs::FileExt;
use std::path::Path;

use anyhow::{ensure, Context, Result};
use blake2::digest::consts::U8;
use blake2::{Blake2b, Digest};
use rustc_hash::FxHashMap;

use crate::place::Place;

#[derive(Clone, PartialEq)]
pub struct Visit {
    /// What the save holds of each hoarded byte
    pub held: Vec<f64>,
    pub length: u64,
}

impl Visit {
    /// Whether it makes other unnecessary: at least as much of everything, and more of something or a path no longer.
    pub fn beats(&self, other: &Visit) -> bool {
        self.held.iter().zip(&other.held).all(|(mine, its)| mine >= its) && (self.held != other.held || self.length <= other.length)
    }
}

/// The archive's kept visits: a snapshot all workers share (shared_places.write), and what this worker was told since.
#[derive(Default)]
pub struct Known {
    snapshot: Option<Snapshot>,
    added: FxHashMap<Place, Vec<Visit>>,
}

impl Known {
    pub fn of(snapshot: &Path) -> Result<Self> {
        Ok(Known { snapshot: Some(Snapshot::open(snapshot)?), added: FxHashMap::default() })
    }

    /// Empty: nobody was there.
    pub fn at(&self, place: &Place) -> Result<Vec<Visit>> {
        match (self.added.get(place), &self.snapshot) {
            (Some(visits), _) => Ok(visits.clone()),
            (None, Some(snapshot)) => snapshot.at(place),
            (None, None) => Ok(Vec::new()),
        }
    }

    pub fn add(&mut self, place: Place, visit: Visit) -> Result<()> {
        let mut visits = self.at(&place)?;
        visits.retain(|old| !visit.beats(old));
        visits.push(visit);
        self.added.insert(place, visits);
        Ok(())
    }
}

/// Its places' keys lie in memory, its visits are read as they are asked for: they can be hundreds of MB, and lie in /dev/shm once for all workers.
struct Snapshot {
    keys: Vec<i64>,
    starts: Vec<i64>,
    held: Table,
    lengths: Table,
}

impl Snapshot {
    fn open(folder: &Path) -> Result<Self> {
        let table = |name: &str| Table::open(&folder.join(name));
        let whole = |table: Table| table.words(0, table.rows).map(|words| words.into_iter().map(|word| word as i64).collect());
        Ok(Snapshot { keys: whole(table("keys.npy")?)?, starts: whole(table("starts.npy")?)?, held: table("supplies.npy")?, lengths: table("lengths.npy")? })
    }

    fn at(&self, place: &Place) -> Result<Vec<Visit>> {
        let Ok(at) = self.keys.binary_search(&key(place)) else { return Ok(Vec::new()) };
        (self.starts[at] as usize..self.starts[at + 1] as usize)
            .map(|row| Ok(Visit { held: self.held.words(row, 1)?.into_iter().map(f64::from_bits).collect(), length: self.lengths.words(row, 1)?[0] }))
            .collect()
    }
}

/// shared_places.key.
fn key(place: &Place) -> i64 {
    (u64::from_le_bytes(Blake2b::<U8>::digest(place.text()).into()) >> 1) as i64
}

/// A numpy file of 8-byte numbers, one or two axes.
struct Table {
    file: File,
    begins: u64,
    rows: usize,
    width: usize,
}

impl Table {
    fn open(path: &Path) -> Result<Self> {
        let file = File::open(path).with_context(|| format!("{}", path.display()))?;
        let mut head = [0; 10];
        file.read_exact_at(&mut head, 0)?;
        let mut words = vec![0; u16::from_le_bytes([head[8], head[9]]) as usize];
        file.read_exact_at(&mut words, 10)?;
        let words = String::from_utf8(words)?;
        ensure!(&head[..7] == b"\x93NUMPY\x01" && (words.contains("'<i8'") || words.contains("'<f8'")) && words.contains("'fortran_order': False"), "{}: {words}", path.display());
        let shape = words.split_once("'shape': (").and_then(|(_, rest)| rest.split_once(')')).context("no shape")?.0;
        let shape = shape.split(',').map(str::trim).filter(|part| !part.is_empty()).map(str::parse).collect::<Result<Vec<usize>, _>>()?;
        Ok(Table { file, begins: 10 + words.len() as u64, rows: shape[0], width: shape.get(1).copied().unwrap_or(1) })
    }

    fn words(&self, row: usize, rows: usize) -> Result<Vec<u64>> {
        let mut bytes = vec![0; rows * self.width * 8];
        self.file.read_exact_at(&mut bytes, self.begins + (row * self.width * 8) as u64)?;
        Ok(bytes.chunks_exact(8).map(|word| u64::from_le_bytes(word.try_into().expect("8 bytes"))).collect())
    }
}
