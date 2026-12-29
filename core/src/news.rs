//! What a step of play changed in the game's memory. It doesn't know what the bytes mean or what is done about it.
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

/// begin a try, then step after each step; the rest tells of the last one. After a try's first step, which has nothing before it: nothing changed, but
/// what is watched counts as touched.
pub struct Steps {
    pieces: [Range<usize>; 2],
    state_size: usize,
    before: Before,
    memory: Vec<u8>,
    watched: Vec<bool>,
    changed: Vec<u32>,
    changed_before: Vec<u32>,
    same: bool,
    touched: bool,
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
            watched: vec![false; size],
            changed: Vec::with_capacity(size),
            changed_before: Vec::with_capacity(size),
            same: false,
            touched: false,
        }
    }

    /// A try begins from state.
    pub fn begin(&mut self, state: &[u8], watched: impl Iterator<Item = usize>) {
        self.watched.fill(false);
        watched.for_each(|byte| self.watched[byte] = true);
        self.read_whole(state);
        self.before = Before::Nothing;
    }

    /// The try's next step led to state.
    pub fn step(&mut self, state: &[u8]) {
        std::mem::swap(&mut self.changed, &mut self.changed_before);
        self.changed.clear();
        if self.before == Before::Nothing {
            self.read_whole(state);
            (self.before, self.same, self.touched) = (Before::OneStep, false, true);
            return;
        }
        self.touched = false;
        let mut first = 0;
        for piece in self.pieces.clone() {
            for (k, now) in state[piece.clone()].chunks(BLOCK).enumerate() {
                let start = first + k * BLOCK;
                let was = &mut self.memory[start..start + now.len()];
                if *now == *was {
                    continue;
                }
                for (byte, (&value, was)) in (start..).zip(now.iter().zip(was)) {
                    if value != *was {
                        *was = value;
                        self.changed.push(byte as u32);
                        self.touched |= self.watched[byte];
                    }
                }
            }
            first += piece.len();
        }
        self.same = self.before == Before::Changes && self.changed == self.changed_before;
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
    /// Whether exactly those bytes changed that the step before changed.
    pub fn same(&self) -> bool {
        self.same
    }
    /// Whether a watched byte changed.
    pub fn touched(&self) -> bool {
        self.touched
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_step_tells_what_changed_whether_the_same_as_before_and_whether_it_is_watched() {
        let mut steps = Steps {
            pieces: [10..210, 220..230], state_size: 240, before: Before::Nothing, memory: vec![0; 210], watched: vec![false; 210],
            changed: Vec::new(), changed_before: Vec::new(), same: false, touched: false,
        };
        let state = |set: &[(usize, u8)]| { let mut state = vec![0; 240]; set.iter().for_each(|&(at, value)| state[at] = value); state };
        let mut told = |set: &[(usize, u8)]| { steps.step(&state(set)); (steps.changed().to_vec(), steps.same(), steps.touched()) };
        assert_eq!(told(&[]), (vec![], false, true), "the first has nothing before it");
        assert_eq!(told(&[(9, 1), (215, 1)]), (vec![], false, false), "outside the memory");
        assert_eq!(told(&[(150, 1), (221, 1)]), (vec![140, 201], false, false));
        assert_eq!(told(&[(150, 2), (221, 2)]), (vec![140, 201], true, false));
        assert_eq!(told(&[(150, 3), (221, 2)]), (vec![140], false, false));
        steps.begin(&state(&[(150, 4)]), [140, 201].into_iter());
        assert_eq!(steps.memory()[140], 4);
        let mut told = |set: &[(usize, u8)]| { steps.step(&state(set)); (steps.changed().to_vec(), steps.same(), steps.touched()) };
        assert_eq!(told(&[(150, 5)]), (vec![], false, true));
        assert_eq!(told(&[(150, 6), (151, 1)]), (vec![140, 141], false, true), "one watched is enough");
        assert_eq!(told(&[(150, 6), (151, 2)]), (vec![141], false, false));
    }
}
