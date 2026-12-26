//! What a step of play changed in the game's memory (news.py calls it). It knows nothing of the console, the game or what is
//! done about it: memory is one or two pieces of a save state, and every byte carries marks, bits that mean something to the caller only.
use std::ptr::{null, null_mut};
use std::slice::{from_raw_parts, from_raw_parts_mut};

use crate::console::Console;

const BLOCK: usize = 64; // bytes compared at once: most steps change a few dozen of ~10,000

/// Whether a byte's value is new beside its earlier ones: higher, or holding a bit none had. Metroid's items are bits of one
/// byte, so the Bombs (16 -> 17) on a lineage without the Long Beam (20) is lower than the highest yet a pickup.
fn is_new(value: u8, bits: u8, highest: u8) -> bool {
    value > highest || value & !bits != 0
}

/// The same for one byte outside play.
#[no_mangle]
pub extern "C" fn news_is_new(value: u8, bits: u8, highest: u8) -> bool {
    is_new(value, bits, highest)
}

#[derive(Clone, Copy, PartialEq)]
enum Before {
    Nothing,
    OneStep,
    Changes,
}

/// memory, bytes and risen are the caller's arrays, each as long as the memory; so is marks.
#[repr(C)]
pub struct News {
    starts: [usize; 2],
    lengths: [usize; 2],
    memory: *mut u8,
    bytes: *mut u32,
    risen: *mut u32,
    marks: *const u8,
    /// What the last step brought: how many bytes changed (they are in bytes) and rose (in risen), whether exactly those of the
    /// step before changed, and the marks of all that changed. After a try's first step, which has nothing before it: 0, 0, false, all marks.
    changed: u32,
    rose: u32,
    same: bool,
    touched: u8,
    inner: *mut Inner,
}

struct Inner {
    before: Before,
    last: Vec<u32>, // the bytes the step before changed
    bits: Vec<u8>,  // of every value seen in any try, and the highest
    highest: Vec<u8>,
}

/// The same for Rust, with arrays of its own. begin a try, then step after each step; the rest tells of the last one.
pub struct Steps {
    news: News,
    state_size: usize,
    memory: Vec<u8>,
    bytes: Vec<u32>,
    risen: Vec<u32>,
    marks: Vec<u8>,
}

impl Steps {
    pub fn new(console: &Console) -> Self {
        let pieces = console.memory_pieces();
        let (starts, lengths) = (pieces.clone().map(|piece| piece.start), pieces.map(|piece| piece.len()));
        let size = lengths[0] + lengths[1];
        let (memory, bytes, risen, marks) = (vec![0; size], vec![0; size], vec![0; size], vec![0; size]);
        let mut news = News { starts, lengths, memory: null_mut(), bytes: null_mut(), risen: null_mut(), marks: null(), changed: 0, rose: 0, same: false, touched: 0, inner: null_mut() };
        unsafe { news_open(&mut news) };
        Steps { news, state_size: console.state_size(), memory, bytes, risen, marks }
    }

    /// The news with today's pointers to the arrays, and state's.
    fn told(&mut self, state: &[u8]) -> (&mut News, *const u8) {
        assert_eq!(state.len(), self.state_size, "not a state of this game");
        (self.news.memory, self.news.bytes, self.news.risen) = (self.memory.as_mut_ptr(), self.bytes.as_mut_ptr(), self.risen.as_mut_ptr());
        self.news.marks = self.marks.as_ptr();
        (&mut self.news, state.as_ptr())
    }

    /// marked: the bytes that carry each mark, the first mark being 1, the next 2.
    pub fn begin(&mut self, state: &[u8], marked: &[Vec<usize>; 2]) {
        self.marks.fill(0);
        for (k, bytes) in marked.iter().enumerate() {
            bytes.iter().for_each(|&byte| self.marks[byte] |= 1 << k);
        }
        let (news, state) = self.told(state);
        unsafe { news_begin(news, state) }
    }

    pub fn step(&mut self, state: &[u8]) {
        let (news, state) = self.told(state);
        unsafe { news_step(news, state) }
    }

    pub fn memory(&self) -> &[u8] {
        &self.memory
    }
    pub fn changed(&self) -> &[u32] {
        &self.bytes[..self.news.changed as usize]
    }
    pub fn rose(&self) -> &[u32] {
        &self.risen[..self.news.rose as usize]
    }
    pub fn same(&self) -> bool {
        self.news.same
    }
    pub fn touched(&self) -> u8 {
        self.news.touched
    }

    /// The changed bytes that carry mark.
    pub fn carrying(&self, mark: u8) -> Vec<u32> {
        self.changed().iter().copied().filter(|&byte| self.marks[byte as usize] & mark != 0).collect()
    }
}

impl Drop for Steps {
    fn drop(&mut self) {
        unsafe { news_close(&mut self.news) }
    }
}

impl News {
    fn size(&self) -> usize {
        self.lengths[0] + self.lengths[1]
    }

    /// The pieces of memory in state, each with the index of its first byte.
    unsafe fn pieces(&self, state: *const u8) -> [(usize, &'static [u8]); 2] {
        [0, 1].map(|k| (k * self.lengths[0], from_raw_parts(state.add(self.starts[k]), self.lengths[k])))
    }
}

/// For the caller to hold its own copy of the struct against.
#[no_mangle]
pub extern "C" fn news_size() -> usize {
    std::mem::size_of::<News>()
}

#[no_mangle]
pub unsafe extern "C" fn news_open(news: &mut News) {
    let size = news.size();
    news.inner =
        Box::into_raw(Box::new(Inner { before: Before::Nothing, last: Vec::with_capacity(size), bits: vec![0; size], highest: vec![0; size] }));
}

#[no_mangle]
pub unsafe extern "C" fn news_close(news: &mut News) {
    drop(Box::from_raw(news.inner));
}

/// A try begins from state: what it holds is nothing new.
#[no_mangle]
pub unsafe extern "C" fn news_begin(news: &mut News, state: *const u8) {
    let inner = &mut *news.inner;
    inner.before = Before::Nothing;
    for (first, piece) in news.pieces(state) {
        from_raw_parts_mut(news.memory.add(first), piece.len()).copy_from_slice(piece);
        for (k, &value) in piece.iter().enumerate() {
            inner.bits[first + k] |= value;
            inner.highest[first + k] = inner.highest[first + k].max(value);
        }
    }
}

/// The try's next step led to state.
#[no_mangle]
pub unsafe extern "C" fn news_step(news: &mut News, state: *const u8) {
    let size = news.size();
    let inner = &mut *news.inner;
    let (bytes, risen) = (from_raw_parts_mut(news.bytes, size), from_raw_parts_mut(news.risen, size));
    let (memory, marks) = (from_raw_parts_mut(news.memory, size), from_raw_parts(news.marks, size));
    if inner.before == Before::Nothing {
        for (first, piece) in news.pieces(state) {
            memory[first..first + piece.len()].copy_from_slice(piece);
        }
        inner.before = Before::OneStep;
        (news.changed, news.rose, news.same, news.touched) = (0, 0, false, u8::MAX);
        return;
    }
    inner.last.clear();
    inner.last.extend_from_slice(&bytes[..news.changed as usize]);
    let (mut changed, mut rose, mut touched) = (0, 0, 0);
    let mut judge = |byte: usize, value: u8| {
        if is_new(value, inner.bits[byte], inner.highest[byte]) {
            inner.bits[byte] |= value;
            inner.highest[byte] = inner.highest[byte].max(value);
            risen[rose] = byte as u32;
            rose += 1;
        }
    };
    let all = inner.before == Before::OneStep; // the first step's bytes all count
    for (first, piece) in news.pieces(state) {
        for (k, (now, was)) in piece.chunks(BLOCK).zip(memory[first..].chunks_mut(BLOCK)).enumerate() {
            let was = &mut was[..now.len()];
            if !all && *now == *was {
                continue;
            }
            for (j, (&value, held)) in now.iter().zip(was).enumerate() {
                let byte = first + k * BLOCK + j;
                if value != *held {
                    *held = value;
                    bytes[changed] = byte as u32;
                    changed += 1;
                    touched |= marks[byte];
                    judge(byte, value);
                } else if all {
                    judge(byte, value);
                }
            }
        }
    }
    news.same = !all && inner.last == bytes[..changed];
    inner.before = Before::Changes;
    (news.changed, news.rose, news.touched) = (changed as u32, rose as u32, touched);
}
