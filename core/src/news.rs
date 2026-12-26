//! What a step of play changed in the game's memory. It doesn't know what the bytes mean or what is done about it: every byte carries marks, bits that
//! mean something to the caller only.
#![forbid(unsafe_code)]
use std::ops::Range;

use crate::console::Console;

const BLOCK: usize = 64; // bytes compared at once: most steps change a few dozen of ~10,000

#[derive(Clone, Copy, PartialEq)]
enum Before {
    Nothing,
    OneStep,
    Changes,
}

/// begin a try, then step after each step; the rest tells of the last one. After a try's first step, which has nothing before it: nothing changed, all
/// marks touched.
pub struct Steps {
    pieces: [Range<usize>; 2],
    state_size: usize,
    before: Before,
    memory: Vec<u8>,
    marks: Vec<u8>,
    seen: Seen,
    changed: Vec<u32>,
    changed_before: Vec<u32>,
    rose: Vec<u32>,
    same: bool,
    touched: u8,
}

/// Every value that each byte ever had, in any try: the bits, and the highest.
struct Seen {
    bits: Vec<u8>,
    highest: Vec<u8>,
}

impl Seen {
    /// Whether a byte's value is new beside its earlier ones: higher, or holding a bit none had. Metroid's items are bits of one
    /// byte, so the Bombs (16 -> 17) on a lineage without the Long Beam (20) is lower than the highest yet a pickup.
    fn adds(&mut self, byte: usize, value: u8) -> bool {
        let (bits, highest) = (&mut self.bits[byte], &mut self.highest[byte]);
        let new = value > *highest || value & !*bits != 0;
        *bits |= value;
        *highest = value.max(*highest);
        new
    }
}

impl Steps {
    pub fn new(console: &Console) -> Self {
        let pieces = console.memory_pieces();
        let size = pieces[0].len() + pieces[1].len();
        Steps {
            pieces,
            state_size: console.state_size(),
            before: Before::Nothing,
            memory: vec![0; size],
            marks: vec![0; size],
            seen: Seen { bits: vec![0; size], highest: vec![0; size] },
            changed: Vec::with_capacity(size),
            changed_before: Vec::with_capacity(size),
            rose: Vec::with_capacity(size),
            same: false,
            touched: 0,
        }
    }

    /// A try begins from state: what it holds is nothing new. marked: the bytes that carry each mark, the first mark being 1, the next 2.
    pub fn begin(&mut self, state: &[u8], marked: &[Vec<usize>; 2]) {
        self.marks.fill(0);
        for (k, bytes) in marked.iter().enumerate() {
            bytes.iter().for_each(|&byte| self.marks[byte] |= 1 << k);
        }
        self.read_whole(state);
        for (byte, &value) in self.memory.iter().enumerate() {
            self.seen.adds(byte, value);
        }
        self.before = Before::Nothing;
    }

    /// The try's next step led to state.
    pub fn step(&mut self, state: &[u8]) {
        std::mem::swap(&mut self.changed, &mut self.changed_before);
        self.changed.clear();
        self.rose.clear();
        if self.before == Before::Nothing {
            self.read_whole(state);
            (self.before, self.same, self.touched) = (Before::OneStep, false, u8::MAX);
            return;
        }
        self.touched = 0;
        let all = self.before == Before::OneStep; // the first step's bytes all count
        let mut first = 0;
        for piece in self.pieces.clone() {
            for (k, now) in state[piece.clone()].chunks(BLOCK).enumerate() {
                let start = first + k * BLOCK;
                let was = &mut self.memory[start..start + now.len()];
                if !all && *now == *was {
                    continue;
                }
                for (byte, (&value, was)) in (start..).zip(now.iter().zip(was)) {
                    let changed = value != *was;
                    if changed {
                        *was = value;
                        self.changed.push(byte as u32);
                        self.touched |= self.marks[byte];
                    }
                    if (changed || all) && self.seen.adds(byte, value) {
                        self.rose.push(byte as u32);
                    }
                }
            }
            first += piece.len();
        }
        self.same = !all && self.changed == self.changed_before;
        self.before = Before::Changes;
    }

    fn read_whole(&mut self, state: &[u8]) {
        assert_eq!(state.len(), self.state_size, "not a state of this game");
        let (first, second) = self.memory.split_at_mut(self.pieces[0].len());
        first.copy_from_slice(&state[self.pieces[0].clone()]);
        second.copy_from_slice(&state[self.pieces[1].clone()]);
    }

    pub fn memory(&self) -> &[u8] {
        &self.memory
    }
    pub fn changed(&self) -> &[u32] {
        &self.changed
    }
    /// The changed bytes whose value was new.
    pub fn rose(&self) -> &[u32] {
        &self.rose
    }
    /// Whether exactly those bytes changed that the step before changed.
    pub fn same(&self) -> bool {
        self.same
    }
    /// The marks of all that changed.
    pub fn touched(&self) -> u8 {
        self.touched
    }

    /// The changed bytes that carry mark.
    pub fn carrying(&self, mark: u8) -> Vec<u32> {
        self.changed.iter().copied().filter(|&byte| self.marks[byte as usize] & mark != 0).collect()
    }
}
