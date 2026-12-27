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
pub struct Packed(Arc<[u8]>);

impl Packed {
    /// The same state always has the same.
    pub fn sum(&self) -> u32 {
        let mut sum = FxHasher::default();
        sum.write(&self.0);
        sum.finish() as u32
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
        Ok(Packed(self.pack.compress(state)?.into()))
    }

    pub fn unpack(&mut self, packed: &Packed) -> Result<Vec<u8>> {
        Ok(self.unpack.decompress(&packed.0, self.size)?)
    }
}
