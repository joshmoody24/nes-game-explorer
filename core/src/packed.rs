//! Saved states made small in memory. States of one game are much alike, so a few of them tell most of every other: at first the one a run
//! begins with, then those it came to since.
#![forbid(unsafe_code)]
use std::collections::BTreeMap;
use std::hash::Hasher;
use std::sync::{Arc, Mutex};

use anyhow::{Context, Error, Result};
use rustc_hash::{FxHashMap, FxHasher};
use serde::{Deserialize, Serialize, Serializer};
use zstd::zstd_safe::{compress_bound, get_error_name, CCtx, CDict, DCtx, DDict};

const LEVEL: i32 = 3; // of zstd
const STATES: usize = 64; // in a dictionary
const SPREAD: u64 = 4; // each dictionary is of states so many times as far apart as those of the one before, for the later a state, the less the first tell of it

/// For a map in a file: like keys side by side pack small, and the same map is always the same bytes.
pub fn in_order<K: Ord + Serialize, V: Serialize, S: Serializer>(map: &FxHashMap<K, V>, to: S) -> std::result::Result<S::Ok, S::Error> {
    to.collect_map(map.iter().collect::<BTreeMap<_, _>>())
}

/// States laid end to end that others are packed against
struct Dictionary {
    pack: CDict<'static>,
    unpack: DDict<'static>,
}

impl Dictionary {
    fn of(states: &[u8]) -> Result<Self> {
        let made = CDict::try_create(states, LEVEL).zip(DDict::try_create(states));
        made.map(|(pack, unpack)| Dictionary { pack, unpack }).context("no dictionary can be made of these states")
    }
}

#[derive(Clone, Default, Serialize, Deserialize)]
pub struct Packed {
    /// Of the state itself, however it is packed
    sum: u32,
    bytes: Arc<[u8]>,
    /// None: the run's first state
    #[serde(skip_deserializing, skip_serializing_if = "Option::is_none", serialize_with = "refuse")]
    by: Option<Arc<Dictionary>>,
}

/// Files hold no dictionary: nobody could unpack it again.
fn refuse<S: Serializer>(_: &Option<Arc<Dictionary>>, _: S) -> std::result::Result<S::Ok, S::Error> {
    Err(serde::ser::Error::custom("a state for a file must be packed by the run's first alone (Packer::new)"))
}

impl Packed {
    /// The same state always has the same.
    pub fn sum(&self) -> u32 {
        self.sum
    }
}

/// Of a state
pub fn sum(state: &[u8]) -> u32 {
    let mut sum = FxHasher::default();
    sum.write(state);
    sum.finish() as u32
}

/// Whether they are the same state, however each is packed.
impl PartialEq for Packed {
    fn eq(&self, other: &Self) -> bool {
        self.sum == other.sum
    }
}

impl std::fmt::Debug for Packed {
    fn fmt(&self, to: &mut std::fmt::Formatter) -> std::fmt::Result {
        write!(to, "a state of sum {} in {} bytes", self.sum, self.bytes.len())
    }
}

/// What packers learn together. What was packed by an earlier dictionary stays as it is and holds on to that one.
#[derive(Default)]
struct Learning {
    latest: Option<Arc<Dictionary>>,
    made: u32,
    /// States for the next
    sample: Vec<u8>,
    packed: u64,
}

impl Learning {
    fn next(&mut self, state: &[u8]) -> Result<Option<Arc<Dictionary>>> {
        self.packed += 1;
        if self.packed.is_multiple_of(SPREAD.pow(self.made)) {
            self.sample.extend(state);
        }
        if self.sample.len() == STATES * state.len() {
            self.latest = Some(Arc::new(Dictionary::of(&std::mem::take(&mut self.sample))?));
            self.made += 1;
        }
        Ok(self.latest.clone())
    }
}

pub struct Packer {
    size: usize,
    first: Arc<Dictionary>,
    learning: Option<Arc<Mutex<Learning>>>,
    pack: CCtx<'static>,
    unpack: DCtx<'static>,
}

impl Packer {
    /// Packs by first alone, for files. Any packer of a run unpacks what another packed.
    pub fn new(first: &[u8]) -> Result<Self> {
        Ok(Packer { size: first.len(), first: Arc::new(Dictionary::of(first)?), learning: None, pack: CCtx::default(), unpack: DCtx::default() })
    }

    /// So many that pack smaller by all they were given together. No file can hold that.
    pub fn learning(first: &[u8], packers: usize) -> Result<Vec<Self>> {
        let learning = Some(Arc::default());
        (0..packers).map(|_| Ok(Packer { learning: learning.clone(), ..Packer::new(first)? })).collect()
    }

    pub fn pack(&mut self, state: &[u8]) -> Result<Packed> {
        let by = self.learning.as_ref().map(|learning| learning.lock().expect("a thread died").next(state)).transpose()?.flatten();
        let mut bytes = Vec::with_capacity(compress_bound(state.len()));
        self.pack.compress_using_cdict(&mut bytes, state, &by.as_ref().unwrap_or(&self.first).pack).map_err(said)?;
        Ok(Packed { sum: sum(state), bytes: bytes.into(), by })
    }

    pub fn unpack(&mut self, packed: &Packed) -> Result<Vec<u8>> {
        let mut state = Vec::with_capacity(self.size);
        self.unpack.decompress_using_ddict(&mut state, &packed.bytes, &packed.by.as_ref().unwrap_or(&self.first).unpack).map_err(said)?;
        Ok(state)
    }
}

fn said(error: usize) -> Error {
    Error::msg(get_error_name(error))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::dice::Dice;

    #[test]
    fn a_state_has_the_sum_that_files_know_it_by() {
        let state: Vec<u8> = (0..=255).cycle().take(1000).collect();
        let mut packer = Packer::new(&[7; 1000]).unwrap();
        let packed = packer.pack(&state).unwrap();
        assert_eq!(packer.unpack(&packed).unwrap(), state);
        assert_eq!(packed.sum(), 3382480088, "sums changed: no file from before can be gone on with, so raise FORMAT (file.rs)");
    }

    /// One that nothing before it tells of: random bytes, but for a few of its own.
    fn state(like: i64, own: u8) -> Vec<u8> {
        let mut dice = Dice::new(&[like]);
        (0..1000).map(|k| if k < 9 { own } else { dice.below(256) as u8 }).collect()
    }

    #[test]
    fn states_unlike_the_first_pack_small_once_a_dictionary_was_made_since() {
        let first = state(0, 0);
        let (mut packers, mut alone) = (Packer::learning(&first, 2).unwrap(), Packer::new(&first).unwrap());
        let states: Vec<Vec<u8>> = (0..400).map(|k| state(if k < 64 { 1 } else { 2 }, k as u8)).collect();
        let packed: Vec<Packed> = states.iter().enumerate().map(|(k, state)| packers[k % 2].pack(state).unwrap()).collect();
        assert!(packed.iter().zip(&states).all(|(packed, state)| [&mut alone, &mut packers[0]].into_iter().all(|packer| packer.unpack(packed).unwrap() == *state)));
        let turns: Vec<usize> = (1..packed.len()).filter(|&k| (packed[k].bytes.len() < 100) != (packed[k - 1].bytes.len() < 100)).collect();
        assert_eq!(turns, [STATES - 1, 64, STATES + STATES * SPREAD as usize - 1]);
        assert!(alone.pack(&states[399]).unwrap() == packed[399] && packed[398] != packed[399]);
    }

    #[test]
    fn only_what_the_first_alone_packed_can_be_written_to_a_file() {
        let (first, other) = (state(0, 0), state(1, 0));
        let packed = Packer::new(&first).unwrap().pack(&other).unwrap();
        let read: Packed = rmp_serde::from_slice(&rmp_serde::to_vec_named(&packed).unwrap()).unwrap();
        assert_eq!(Packer::new(&first).unwrap().unpack(&read).unwrap(), other);
        let mut learning = Packer::learning(&first, 1).unwrap().remove(0);
        let written = |packed: Packed| rmp_serde::to_vec_named(&packed).is_ok();
        let in_turn: Vec<bool> = (0..STATES).map(|_| written(learning.pack(&other).unwrap())).collect();
        assert!(in_turn[0] && !in_turn[STATES - 1], "a dictionary that no file holds");
    }
}
