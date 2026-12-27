//! Saved states made small in memory. States of one game are much alike, so the run's first tells most of every other.
#![forbid(unsafe_code)]
use std::hash::Hasher;
use std::sync::Arc;

use anyhow::Result;
use rustc_hash::FxHasher;
use serde::{Deserialize, Serialize};
use zstd::bulk::{Compressor, Decompressor};

const LEVEL: i32 = 1; // of zstd

#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
pub struct Packed {
    /// Of the state itself, however it is packed
    sum: u32,
    bytes: Arc<[u8]>,
}

impl Packed {
    /// The same state always has the same.
    pub fn sum(&self) -> u32 {
        self.sum
    }
}

pub struct Packer {
    size: usize,
    pack: Compressor<'static>,
    unpack: Decompressor<'static>,
}

impl Packer {
    pub fn new(first: &[u8]) -> Result<Self> {
        Ok(Packer { size: first.len(), pack: Compressor::with_dictionary(LEVEL, first)?, unpack: Decompressor::with_dictionary(first)? })
    }

    pub fn pack(&mut self, state: &[u8]) -> Result<Packed> {
        let mut sum = FxHasher::default();
        sum.write(state);
        Ok(Packed { sum: sum.finish() as u32, bytes: self.pack.compress(state)?.into() })
    }

    pub fn unpack(&mut self, packed: &Packed) -> Result<Vec<u8>> {
        Ok(self.unpack.decompress(&packed.bytes, self.size)?)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_state_has_the_sum_that_files_know_it_by() {
        let state: Vec<u8> = (0..=255).cycle().take(1000).collect();
        let mut packer = Packer::new(&[7; 1000]).unwrap();
        let packed = packer.pack(&state).unwrap();
        assert_eq!(packer.unpack(&packed).unwrap(), state);
        assert_eq!(packed.sum(), 3382480088, "sums changed: no file from before can be gone on with, so raise FORMAT (file.rs)");
    }
}
