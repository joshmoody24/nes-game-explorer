//! The game console: a libretro core (QuickNES) with one game in it. Hides the C interface, the translated code and where a saved state keeps
//! the memory. A core keeps its state in globals, so each Console loads a copy of the core of its own, and a process can hold many.
use std::cell::{Cell, RefCell};
use std::collections::BTreeMap;
use std::ffi::{c_char, c_int, c_uint, c_void, CString};
use std::fs::File;
use std::io::Write;
use std::marker::PhantomData;
use std::ops::Range;
use std::os::fd::AsRawFd;
use std::path::Path;

use anyhow::{ensure, Context, Result};
use libloading::Library;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

/// Not a real button: the action buttons are pressed for only the first half of the frames.
pub const TURBO: u16 = 1 << 15;
const ACTION: u16 = A | B; // by libretro's numbers

pub const B: u16 = 1 << 0;
pub const SELECT: u16 = 1 << 2;
pub const START: u16 = 1 << 3;
pub const UP: u16 = 1 << 4;
pub const DOWN: u16 = 1 << 5;
pub const LEFT: u16 = 1 << 6;
pub const RIGHT: u16 = 1 << 7;
pub const A: u16 = 1 << 8;
/// All of them, for whoever needs no names: a press is any of these switches on.
pub const SWITCHES: [u16; 8] = [A, B, SELECT, START, UP, DOWN, LEFT, RIGHT];

/// Buttons held for so many frames.
pub type Press = (u16, u32);

/// The switches that are on in each of a press's frames, as hold plays it.
pub fn frame_by_frame((buttons, frames): Press) -> impl Iterator<Item = u16> {
    let held = move |frame| buttons & !TURBO & if buttons & TURBO != 0 && frame >= frames / 2 { !ACTION } else { !0 };
    (0..frames).map(held)
}

/// What a filmed frame is, and the sound with it (libretro.cpp of QuickNES).
pub const FRAMES_A_SECOND: f64 = 60.0988;
pub const SAMPLES_A_SECOND: u32 = 48_000;
pub const PICTURE_WIDTH: usize = 256;

const JOYPAD: c_uint = 1;
const GET_CAN_DUPE: c_uint = 3;
const GET_SYSTEM_DIRECTORY: c_uint = 9;
const SET_PIXEL_FORMAT: c_uint = 10;
const GET_SAVE_DIRECTORY: c_uint = 31;
const GET_AUDIO_VIDEO_ENABLE: c_uint = 47 | 0x10000;
const SOUND: c_int = 2;
const NO_SOUND: c_int = 8; // not even made

#[repr(C)]
struct GameInfo {
    path: *const c_char,
    data: *const c_void,
    size: usize,
    meta: *const c_char,
}

type RetroRun = unsafe extern "C" fn();
type RetroUnloadGame = unsafe extern "C" fn();
type RetroSerialize = unsafe extern "C" fn(*mut c_void, usize) -> bool;
type RetroUnserialize = unsafe extern "C" fn(*const c_void, usize) -> bool;

thread_local! {
    // The core asks for it by a callback that says nothing of who asks; a Console stays on its thread.
    static PRESSED: Cell<u16> = const { Cell::new(0) };
    /// The last picture as the core drew it, while one is wanted
    static DRAWN: RefCell<Option<Vec<u8>>> = const { RefCell::new(None) };
    /// What was heard, left and right by turns, while it is wanted
    static HEARD: RefCell<Option<Vec<i16>>> = const { RefCell::new(None) };
}

extern "C" fn input_state(port: c_uint, device: c_uint, _index: c_uint, button: c_uint) -> i16 {
    i16::from(port == 0 && device == JOYPAD && button < 16 && PRESSED.get() >> button & 1 == 1)
}
unsafe extern "C" fn video(data: *const c_void, _width: c_uint, height: c_uint, pitch: usize) {
    DRAWN.with_borrow_mut(|drawn| {
        if let Some(drawn) = drawn.as_mut().filter(|_| !data.is_null()) {
            *drawn = std::slice::from_raw_parts(data.cast(), height as usize * pitch).to_vec();
        }
    });
}
extern "C" fn audio_sample(_left: i16, _right: i16) {}
unsafe extern "C" fn audio_batch(data: *const i16, frames: usize) -> usize {
    HEARD.with_borrow_mut(|heard| {
        if let Some(heard) = heard {
            heard.extend_from_slice(std::slice::from_raw_parts(data, 2 * frames));
        }
    });
    frames
}
extern "C" fn input_poll() {}

unsafe extern "C" fn environment(command: c_uint, data: *mut c_void) -> bool {
    match command {
        GET_CAN_DUPE => *data.cast::<bool>() = true,
        GET_SYSTEM_DIRECTORY | GET_SAVE_DIRECTORY => *data.cast::<*const c_char>() = c"/tmp".as_ptr(),
        GET_AUDIO_VIDEO_ENABLE => {
            let (picture, sound) = (DRAWN.with_borrow(Option::is_some), HEARD.with_borrow(Option::is_some));
            *data.cast::<c_int>() = c_int::from(picture) | if sound { SOUND } else { NO_SOUND };
        }
        SET_PIXEL_FORMAT => {}
        _ => return false,
    }
    true
}

/// A library of its own, not the one another Console has.
struct Copy {
    library: Library,
    /// Open for as long as the library is in use: the loader knows libraries by their path, and a closed file's number, so its path, is given to the next.
    _file: File,
}

impl Copy {
    fn of(bytes: &[u8]) -> Result<Self> {
        let mut file = File::from(rustix::fs::memfd_create("console", rustix::fs::MemfdFlags::CLOEXEC)?);
        file.write_all(bytes)?;
        let library = unsafe { Library::new(format!("/proc/self/fd/{}", file.as_raw_fd())) }?;
        Ok(Copy { library, _file: file })
    }
}

/// The library in a file of translated code, held to the sum it ends with (translate.rs seals it): a half-written one took its process down.
fn sealed(path: &Path) -> Result<Vec<u8>> {
    let mut bytes = std::fs::read(path).with_context(|| format!("{}", path.display()))?;
    let whole = bytes.len().checked_sub(32).filter(|&end| Sha256::digest(&bytes[..end])[..] == bytes[end..]);
    bytes.truncate(whole.with_context(|| format!("{} is not whole: delete it, and the next run makes it again", path.display()))?);
    Ok(bytes)
}

/// The windows of code: at 8000, A000, C000, E000, and the cartridge's RAM at 6000, where some games copy code.
const WINDOWS: usize = 5;
pub const RAM: usize = 4;
/// pieces.patch's
type Counts = [[u32; 1 << 20]; WINDOWS];

/// What the interpreter played itself, for want of translated code.
#[derive(Clone, Default, Serialize, Deserialize)]
pub struct Interpreted {
    /// How often each instruction, by window and place in the program or the cartridge's RAM
    pub times: BTreeMap<(usize, usize), u32>,
    /// What that RAM held when code in it was first seen played
    pub ram: Vec<u8>,
}

impl Interpreted {
    pub fn add(&mut self, other: Interpreted) {
        if self.ram.is_empty() {
            self.ram = other.ram;
        }
        for (at, times) in other.times {
            let sum = self.times.entry(at).or_default();
            *sum = sum.saturating_add(times);
        }
    }

    pub fn instructions(&self) -> f64 {
        self.times.values().map(|&times| f64::from(times)).sum()
    }
}

/// Where things lie in a saved state.
#[derive(Default)]
struct Layout {
    /// The console's own ($0000-$07FF), then the cartridge's ($6000-$7FFF)
    memory: [Range<usize>; 2],
    picture_chip: Range<usize>,
    processor: Range<usize>,
}

fn layout_of(state: &[u8]) -> Result<Layout> {
    // An 8-byte header, then blocks: tag, size, data.
    let mut blocks = Vec::new();
    let mut at = 8;
    while let Some(head) = state.get(at..at + 8) {
        let size = u32::from_le_bytes(head[4..].try_into()?) as usize;
        blocks.push((&head[..4], at + 8..at + 8 + size));
        at += 8 + size;
    }
    let block = |tag: &str| {
        let found = blocks.iter().find(|(name, range)| *name == tag.as_bytes() && range.end <= state.len());
        found.map(|(_, range)| range.clone()).with_context(|| format!("these saved states have no block {tag}"))
    };
    Ok(Layout { memory: [block("LRAM")?, block("SRAM")?], picture_chip: block("PPUR")?, processor: block("CPUR")? })
}

/// pieces: Console::memory_pieces, for whoever has no console at hand.
pub fn memory_in(pieces: &[Range<usize>; 2], state: &[u8]) -> Vec<u8> {
    pieces.clone().map(|range| &state[range]).concat()
}

pub struct Console {
    run: RetroRun,
    serialize: RetroSerialize,
    unserialize: RetroUnserialize,
    unload: RetroUnloadGame,
    state_size: usize,
    layout: Layout,
    counts: *mut Counts,
    program_size: usize,
    _core: Copy, // above _pieces: the core goes first
    _pieces: Option<Copy>,
    _one_thread: PhantomData<*const ()>, // see PRESSED
}

impl Console {
    /// The game just switched on. pieces: the file of the ROM's translated code for this core; without it the interpreter plays, several times slower.
    pub fn open(core: &Path, rom: &Path, pieces: Option<&Path>) -> Result<Self> {
        let copy = Copy::of(&std::fs::read(core).with_context(|| format!("{}", core.display()))?)?;
        let pieces = pieces.map(|path| Copy::of(&sealed(path)?)).transpose()?;
        let data = std::fs::read(rom).with_context(|| format!("{}", rom.display()))?;
        let path = CString::new(rom.as_os_str().as_encoded_bytes())?;
        let library = &copy.library;
        // libretro.h's interface, and retro_use_pieces from shim/pieces.patch.
        unsafe {
            library.get::<unsafe extern "C" fn(unsafe extern "C" fn(c_uint, *mut c_void) -> bool)>(c"retro_set_environment")?(environment);
            library.get::<unsafe extern "C" fn(unsafe extern "C" fn(*const c_void, c_uint, c_uint, usize))>(c"retro_set_video_refresh")?(video);
            library.get::<unsafe extern "C" fn(extern "C" fn(i16, i16))>(c"retro_set_audio_sample")?(audio_sample);
            library.get::<unsafe extern "C" fn(unsafe extern "C" fn(*const i16, usize) -> usize)>(c"retro_set_audio_sample_batch")?(audio_batch);
            library.get::<unsafe extern "C" fn(extern "C" fn())>(c"retro_set_input_poll")?(input_poll);
            library.get::<unsafe extern "C" fn(extern "C" fn(c_uint, c_uint, c_uint, c_uint) -> i16)>(c"retro_set_input_state")?(input_state);
            library.get::<unsafe extern "C" fn()>(c"retro_init")?();
            if let Some(pieces) = &pieces {
                let of_rom = pieces.library.get::<*const c_void>(c"pieces_of_rom")?.try_as_raw_ptr().context("no pieces_of_rom")?;
                library.get::<unsafe extern "C" fn(*const c_void)>(c"retro_use_pieces")?(of_rom);
            }
            let game = GameInfo { path: path.as_ptr(), data: data.as_ptr().cast(), size: data.len(), meta: std::ptr::null() };
            let loaded = library.get::<unsafe extern "C" fn(*const GameInfo) -> bool>(c"retro_load_game")?(&game);
            ensure!(loaded, "{} failed to load {}", core.display(), rom.display());
            let mut console = Console {
                run: *library.get(c"retro_run")?,
                serialize: *library.get(c"retro_serialize")?,
                unserialize: *library.get(c"retro_unserialize")?,
                unload: *library.get(c"retro_unload_game")?,
                state_size: library.get::<unsafe extern "C" fn() -> usize>(c"retro_serialize_size")?(),
                layout: Layout::default(),
                counts: library.get::<*mut Counts>(c"retro_interpreted")?.try_as_raw_ptr().context("no counts")?.cast(),
                program_size: usize::from(data[4]) * 0x4000,
                _core: copy,
                _pieces: pieces,
                _one_thread: PhantomData,
            };
            let mut power_on = Vec::new();
            console.save(&mut power_on)?;
            console.layout = layout_of(&power_on)?;
            Ok(console)
        }
    }

    /// What the interpreter played since it was last asked.
    pub fn interpreted(&mut self) -> Result<Interpreted> {
        let counts = unsafe { &mut *self.counts };
        let mut times = BTreeMap::new();
        for (window, row) in counts.iter_mut().enumerate() {
            let counted = row[..self.program_size.max(0x2000)].iter_mut().enumerate().filter(|(_, count)| **count > 0);
            times.extend(counted.map(|(at, count)| ((window, at), std::mem::take(count))));
        }
        let code_in_ram = times.keys().any(|&(window, _)| window == RAM);
        let ram = if code_in_ram { self.memory(&self.now()?)[1].to_vec() } else { Vec::new() };
        Ok(Interpreted { times, ram })
    }

    /// Holds buttons for some frames.
    pub fn hold(&mut self, buttons: u16, frames: u32) {
        let pressed = if buttons & TURBO != 0 { frames / 2 } else { frames };
        self.play(buttons & !TURBO, pressed);
        self.play(buttons & !TURBO & !ACTION, frames - pressed);
        self.make_ready_by_hand();
    }

    /// DIAGNOSTIC, NEVER TO LAND. Metroid's own bytes, by hand: whoever stands before one of the first two red doors while it's shut has the missiles switched on, and one for
    /// each hit that it still takes. To see how much sooner fresh games get through when nobody lacks that. By the state alone: the same buttons played again lead to the same.
    fn make_ready_by_hand(&mut self) {
        const MAP_YX_AND_SCREEN: [usize; 3] = [79, 80, 780];
        const MISSILES_ON: usize = 270;
        const HITS_LEFT: usize = 927;
        const MISSILES: usize = 4217;
        if self.memory_pieces().iter().map(Range::len).sum::<usize>() <= MISSILES {
            return; // the little game
        }
        let mut state = self.now().expect("saving works");
        let hits_left = self.byte(&state, HITS_LEFT);
        let is_there = matches!(self.bytes(&state, &MAP_YX_AND_SCREEN)[..], [5, 26 | 27, 0] | [2, 5 | 6, 0]);
        if is_there && (1..=5).contains(&hits_left) {
            let missiles = hits_left.max(self.byte(&state, MISSILES));
            [(MISSILES_ON, 1), (MISSILES, missiles)].into_iter().for_each(|(byte, value)| state[self.offset(byte)] = value);
            self.load(&state).expect("it was just saved");
        }
    }

    fn play(&mut self, buttons: u16, frames: u32) {
        PRESSED.set(buttons);
        for _ in 0..frames {
            unsafe { (self.run)() }
        }
    }

    /// The game as it is now, written over state.
    pub fn save(&self, state: &mut Vec<u8>) -> Result<()> {
        state.resize(self.state_size, 0);
        ensure!(unsafe { (self.serialize)(state.as_mut_ptr().cast(), state.len()) }, "saving failed");
        Ok(())
    }

    pub fn load(&mut self, state: &[u8]) -> Result<()> {
        ensure!(state.len() == self.state_size, "a state of {} bytes, not this game's {}", state.len(), self.state_size);
        ensure!(unsafe { (self.unserialize)(state.as_ptr().cast(), state.len()) }, "loading failed");
        Ok(())
    }

    /// The memory a saved state holds, in its two pieces.
    pub fn memory<'a>(&self, state: &'a [u8]) -> [&'a [u8]; 2] {
        self.layout.memory.clone().map(|range| &state[range])
    }

    pub fn whole_memory(&self, state: &[u8]) -> Vec<u8> {
        memory_in(&self.layout.memory, state)
    }

    /// One byte of it.
    pub fn byte(&self, state: &[u8], index: usize) -> u8 {
        let [own, cartridge] = self.memory(state);
        own.get(index).copied().unwrap_or_else(|| cartridge[index - own.len()])
    }

    pub fn bytes(&self, state: &[u8], indices: &[usize]) -> Vec<u8> {
        indices.iter().map(|&index| self.byte(state, index)).collect()
    }

    pub fn memory_pieces(&self) -> [Range<usize>; 2] {
        self.layout.memory.clone()
    }

    /// Where a byte of memory lies in a saved state.
    pub fn offset(&self, index: usize) -> usize {
        let [own, cartridges] = self.memory_pieces();
        if index < own.len() { own.start + index } else { cartridges.start + index - own.len() }
    }

    /// The picture's scroll, x 0-511 and y 0-479.
    pub fn scroll(&self, state: &[u8]) -> [i64; 2] {
        let (chip, drawn) = self.picture_chip(state);
        let [low, high, fine] = if drawn[1] != 0 { drawn } else { [chip[8], chip[9], chip[10]] };
        let t = i64::from(u16::from_le_bytes([low, high]));
        let x = (t & 31) * 8 + i64::from(fine & 7) + 256 * (t >> 10 & 1);
        let y = (t >> 5 & 31) * 8 + (t >> 12 & 7) + 240 * (t >> 11 & 1);
        [x, y.min(479)]
    }

    /// Whether any line of the last frame showed a picture. While none does, a game writes the next picture, and the scroll's registers hold where to.
    pub fn shows(&self, state: &[u8]) -> bool {
        let (chip, drawn) = self.picture_chip(state);
        chip[1] & 0x18 != 0 || drawn[1] != 0
    }

    /// The picture chip, and how most of the picture scrolled if its registers no longer hold that at the frame's end (`drawn` in shim/quicknes.patch).
    fn picture_chip<'a>(&self, state: &'a [u8]) -> (&'a [u8], [u8; 3]) {
        let chip = &state[self.layout.picture_chip.clone()];
        (chip, *chip.last_chunk().expect("the chip has its registers"))
    }

    /// The bytes of memory that the processor's stack holds: where the code goes back to. Another value there and it runs wild.
    pub fn stack(&self, state: &[u8]) -> Range<usize> {
        let pointer = state[self.layout.processor.start + 2]; // after the two bytes of the program counter
        0x101 + usize::from(pointer)..0x200
    }

    pub fn now(&self) -> Result<Vec<u8>> {
        let mut state = Vec::new();
        self.save(&mut state)?;
        Ok(state)
    }

    /// Plays one frame without buttons and returns its picture, as the core draws it: good for comparing.
    pub fn picture(&mut self) -> Vec<u8> {
        DRAWN.set(Some(Vec::new()));
        self.play(0, 1);
        DRAWN.take().unwrap_or_default()
    }

    /// Holds buttons for some frames as hold does, and hands over each frame's picture and sound.
    pub fn film(&mut self, buttons: u16, frames: u32, mut each: impl FnMut(&[u8], &[i16]) -> Result<()>) -> Result<()> {
        for held in frame_by_frame((buttons, frames)) {
            DRAWN.set(Some(Vec::new()));
            HEARD.set(Some(Vec::new()));
            self.play(held, 1);
            each(&DRAWN.take().unwrap_or_default(), &HEARD.take().unwrap_or_default())?;
        }
        Ok(())
    }
}

impl Drop for Console {
    fn drop(&mut self) {
        unsafe { (self.unload)() } // closing the library frees nothing of what it asked the heap for
    }
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use crate::dice::Dice;

    pub fn tiny() -> (std::path::PathBuf, Console) {
        let [core, rom] = ["QUICKNES_CORE", "TINY_ROM"].map(|name| std::path::PathBuf::from(std::env::var_os(name).expect("run in the flake's shell")));
        let console = Console::open(&core, &rom, None).unwrap();
        (rom, console)
    }

    /// The file of a game that differs from it.
    pub fn another_tiny(change: impl FnOnce(&mut [u8])) -> tempfile::NamedTempFile {
        let mut game = std::fs::read(std::env::var_os("TINY_ROM").unwrap()).unwrap();
        change(&mut game);
        let file = tempfile::NamedTempFile::new_in("/dev/shm").unwrap();
        std::fs::write(&file, game).unwrap();
        file
    }

    /// state, about to play a program at $0300 without a picture or its interrupt.
    pub fn playing(state: &[u8], program: &[u8]) -> Vec<u8> {
        let mut state = state.to_vec();
        block(&mut state, "PPUR")[..2].fill(0);
        block(&mut state, "CPUR")[..2].copy_from_slice(&[0x00, 0x03]);
        block(&mut state, "LRAM")[0x300..][..program.len()].copy_from_slice(program);
        state
    }

    fn any_buttons(dice: &mut Dice) -> u16 {
        dice.below(1 << 9) as u16 & !(1 << 1)
    }

    /// Saves on the way of a random game.
    fn some_states(console: &mut Console, dice: &mut Dice) -> Vec<Vec<u8>> {
        console.hold(0, 300);
        (0..100).map(|_| { console.hold(any_buttons(dice), 8); console.now().unwrap() }).collect()
    }

    #[test]
    fn an_instruction_across_a_pages_end_goes_on_in_the_next() {
        let [store_a, store_x] = [0x8D, 0x8E];
        let (rom, mut console) = tiny();
        console.hold(0, 300);
        let start = console.now().unwrap();
        let first_of_program = std::fs::read(rom).unwrap()[16];
        // the console's own memory is there again behind its end, and behind the cartridge's lies its program
        for (at, third, store) in [(0x07FE_u16, 0x03, store_a), (0x07FE, 0x03, store_x), (0x7FFE, first_of_program, store_a), (0x7FFE, first_of_program, store_x)] {
            let of = |address: u16| console.offset(usize::from(if address < 0x800 { address } else { address - 0x6000 + 0x800 }));
            let stored_at = u16::from_le_bytes([0x10, third]);
            let mut state = start.clone();
            state[console.layout.picture_chip.start] = 0; // no interrupt
            state[console.layout.processor.start..][..2].copy_from_slice(&at.to_le_bytes());
            state[console.layout.processor.start + 4..][..2].fill(0x5A); // a and x
            state[of(0)..][..4].copy_from_slice(&[0x03, 0x4C, 0x01, 0x00]); // and a jump to itself at 1
            state[of(at)..][..2].copy_from_slice(&[store, 0x10]);
            state[of(stored_at)] = 0;
            let of = of(stored_at);
            console.load(&state).unwrap();
            console.hold(0, 1);
            assert_eq!(console.now().unwrap()[of], 0x5A, "{store:#x} from {at:#x} to {stored_at:#x}");
        }
    }

    fn block<'a>(state: &'a mut [u8], tag: &str) -> &'a mut [u8] {
        let at = state.windows(4).position(|name| name == tag.as_bytes()).unwrap();
        &mut state[at + 8..]
    }

    #[test]
    fn the_interpreter_counts_what_it_played_since_it_was_asked() {
        let mut console = tiny().1;
        console.hold(0, 300);
        let in_rom = console.interpreted().unwrap();
        assert!(in_rom.times.len() > 100 && in_rom.ram.is_empty());
        assert!(console.interpreted().unwrap().times.is_empty());
        unsafe { (*console.counts)[0][0x3FFF] = 7 }; // the end of the least program there is
        let last = console.interpreted().unwrap();
        assert_eq!((last.instructions(), last.times), (7.0, [((0, 0x3FFF), 7)].into()));
        let mut state = console.now().unwrap();
        block(&mut state, "PPUR")[0] = 0; // no interrupt
        block(&mut state, "CPUR")[..2].copy_from_slice(&[0x10, 0x60]);
        block(&mut state, "SRAM")[0x10..][..4].copy_from_slice(&[0xE8, 0x4C, 0x10, 0x60]); // INX, and back
        console.load(&state).unwrap();
        console.hold(0, 1);
        let Interpreted { times, ram } = console.interpreted().unwrap();
        assert_eq!(times.keys().copied().collect::<Vec<_>>(), [(RAM, 0x10), (RAM, 0x11)]);
        assert!(times.values().all(|&times| times > 1000));
        assert_eq!(ram[0x10..][..2], [0xE8, 0x4C]);
    }

    const SOLID: u8 = b'#';
    const BLANK: u8 = b' ';
    const BEFORE_SOLID: u8 = SOLID - 1; // blank too

    /// Whether the first sprite hits the background in a frame whose picture is switched on so many cycles after the last one's end. Its first line comes after
    /// 2273, each takes 114. It begins at $23FF, the last sign of the first table's last row, so that row goes on in the second table.
    fn is_hit(console: &mut Console, start: &[u8], late: u16, sprite: [u8; 4], tables: [u8; 2]) -> bool {
        let [fives, times] = [late % 1280 / 5, late / 1280].map(|count| count as u8 + 1);
        #[rustfmt::skip]
        let program = [
            0x2C, 0x02, 0x20, 0x10, 0xFB, // until the picture ends
            0xA9, 0x23, 0x8D, 0x06, 0x20, 0xA9, 0xFF, 0x8D, 0x06, 0x20, // where the next begins
            0xA0, times, 0xA2, fives, 0xCA, 0xD0, 0xFD, 0x88, 0xD0, 0xFA, // wait
            0xA9, 0x18, 0x8D, 0x01, 0x20, // switch it on
            0xAD, 0x02, 0x20, 0xA8, 0x29, 0x40, 0x05, 0xF0, 0x85, 0xF0, 0x98, 0x10, 0xF3, // note a hit in $F0 until it ends
            0xA9, 0x00, 0x8D, 0x01, 0x20, 0x4C, 0x30, 0x03,
        ];
        let mut state = start.to_vec();
        block(&mut state, "PPUR")[..2].fill(0); // no interrupt, no picture
        block(&mut state, "CPUR")[..2].copy_from_slice(&[0x00, 0x03]);
        block(&mut state, "LRAM")[0xF0] = 0;
        block(&mut state, "LRAM")[0x300..][..program.len()].copy_from_slice(&program);
        block(&mut state, "SPRT")[..4].copy_from_slice(&sprite);
        for (table, sign) in block(&mut state, "NTAB").chunks_mut(0x400).zip(tables) {
            table[..0x400].fill(sign);
        }
        console.load(&state).unwrap();
        console.hold(0, 4);
        console.memory(&console.now().unwrap())[0][0xF0] != 0
    }

    #[test]
    fn a_picture_switched_off_for_its_last_lines_is_shown_and_scrolled_as_its_last_line_was() {
        const HUNDRED_LINES: u8 = 9; // times 1280 cycles of the processor; the first line comes after 2273
        let mut console = tiny().1;
        console.hold(0, 300);
        let mut state = console.now().unwrap();
        let cases = [(0x18, 2 * HUNDRED_LINES, true), (0x08, HUNDRED_LINES, true), (0x10, HUNDRED_LINES, true), (0x18, 1, false), (0x06, HUNDRED_LINES, false)];
        let shown = cases.map(|(switched_on, times, _)| {
            #[rustfmt::skip]
            let program = [
                0xA9, 0x03, 0x8D, 0x00, 0x20, 0xA9, 77, 0x8D, 0x05, 0x20, 0xA9, 34, 0x8D, 0x05, 0x20, // scroll, from the last table
                0xA9, switched_on, 0x8D, 0x01, 0x20,
                0xA0, times, 0xA2, 0x00, 0xCA, 0xD0, 0xFD, 0x88, 0xD0, 0xFA, // wait
                0xA9, 0x00, 0x8D, 0x01, 0x20,
                0xA9, 0x2A, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20, // where to write the next picture
                0x4C, 0x2B, 0x03,
            ];
            block(&mut state, "PPUR")[..12].fill(0); // no interrupt, no picture
            block(&mut state, "CPUR")[..2].copy_from_slice(&[0x00, 0x03]);
            block(&mut state, "LRAM")[0x300..][..program.len()].copy_from_slice(&program);
            console.load(&state).unwrap();
            [(); 2].map(|()| { console.hold(0, 1); let end = console.now().unwrap(); console.shows(&end).then(|| console.scroll(&end)) })
        });
        assert_eq!(shown, cases.map(|(.., shown)| [shown.then_some([256 + 77, 240 + 34]), None]), "in that frame and in the next");
    }

    #[test]
    fn a_bar_that_stands_still_does_not_hide_how_the_rest_scrolls() {
        let mut console = tiny().1;
        console.hold(0, 300);
        let state = console.now().unwrap();
        for (until_the_second, wanted) in [(18, [77, 34]), (3, [5, 6])] { // times 1280 cycles, as above
            #[rustfmt::skip]
            let program = [
                0x2C, 0x02, 0x20, 0x10, 0xFB, // until the picture ends
                0xA9, 77, 0x8D, 0x05, 0x20, 0xA9, 34, 0x8D, 0x05, 0x20, // the upper part's scroll
                0xA9, 0x18, 0x8D, 0x01, 0x20,
                0xA0, until_the_second, 0xA2, 0x00, 0xCA, 0xD0, 0xFD, 0x88, 0xD0, 0xFA, // wait
                0xA9, 5, 0x8D, 0x05, 0x20, 0xA9, 6, 0x8D, 0x05, 0x20, // the lower part's
                0x4C, 0x00, 0x03,
            ];
            let mut state = playing(&state, &program);
            block(&mut state, "PPUR")[..12].fill(0);
            console.load(&state).unwrap();
            console.hold(0, 4);
            assert_eq!(console.scroll(&console.now().unwrap()), wanted);
        }
    }

    #[test]
    fn a_sprite_is_hit_only_by_its_own_lines() {
        let mut console = tiny().1;
        console.hold(0, 300);
        let start = console.now().unwrap();
        for turned in [0x00, 0x40, 0x80, 0xC0] {
            let [seen, empty] = [SOLID, BEFORE_SOLID].map(|sign| [5, sign, turned, 100]);
            assert!(is_hit(&mut console, &start, 1000, seen, [SOLID; 2]), "turned {turned:#x}");
            for late in (1000..10_000).step_by(100) {
                assert!(!is_hit(&mut console, &start, late, empty, [SOLID; 2]), "an empty one, {late}, turned {turned:#x}");
                assert!(late < 4000 || !is_hit(&mut console, &start, late, seen, [SOLID; 2]), "one that ended, {late}, turned {turned:#x}");
            }
        }
    }

    #[test]
    fn the_last_row_goes_on_in_the_other_table() {
        let mut console = tiny().1;
        console.hold(0, 300);
        let start = console.now().unwrap();
        let on_the_first_lines = [0, SOLID, 0, 100];
        for (tables, hit) in [([BLANK, SOLID], true), ([SOLID, BLANK], false)] {
            assert_eq!(is_hit(&mut console, &start, 1000, on_the_first_lines, tables), hit, "{tables:?}");
        }
    }

    #[test]
    fn a_sprite_is_hit_alike_with_a_picture_and_without() {
        let game = another_tiny(|game| game[5] = 0); // its tiles in memory, so in the state
        let mut console = Console::open(std::env::var_os("QUICKNES_CORE").unwrap().as_ref(), game.path(), None).unwrap();
        console.hold(0, 300);
        let start = console.now().unwrap();
        let mut dice = Dice::new(&[3]);
        let mut any = || dice.below(256) as u8;
        let mut hits = 0;
        for game in 0..3000 {
            let mut state = start.clone();
            let mut program = Vec::new();
            for _ in 0..6 {
                let shown = 0x18 | any() & 0x06;
                let (register, value) = [(0x00, any() & 0x3F), (0x01, shown), (0x05, any()), (0x06, any())][usize::from(any() % 4)];
                program.extend([0xA0, any() % 6 + 1, 0xA2, any(), 0xCA, 0xD0, 0xFD, 0x88, 0xD0, 0xFA]); // waits
                program.extend([0xA9, value, 0x8D, register, 0x20]); // LDA #, STA $20xx
            }
            if any() % 2 == 0 {
                program.extend([0xE6, 0x10, 0x2C, 0x02, 0x20, 0x50, 0xF9]); // counts until the hit: INC $10, BIT $2002, BVC back
            }
            program.extend([0x4C, program.len() as u8, 0x03]); // a jump to itself
            block(&mut state, "LRAM")[0x300..][..program.len()].copy_from_slice(&program);
            block(&mut state, "CPUR")[..2].copy_from_slice(&[0x00, 0x03]);
            let chip = block(&mut state, "PPUR");
            chip[..2].copy_from_slice(&[any() & 0x3F, 0x18 | any() & 0x06]); // no interrupt
            chip[6..10].fill_with(&mut any); // where the scroll is
            let in_corner = any() % 8 == 0;
            if in_corner {
                chip[1] &= !0x02; // the left 8 dots hidden
                chip[8] = 0xFF; // the picture begins in the last tile of the last grid
                chip[9] |= 0x0F;
            }
            chip[10] = any() % 8;
            let left = [any() % 10, any(), 245 + any() % 11][usize::from(any() % 3)];
            block(&mut state, "SPRT")[..4].copy_from_slice(&[if in_corner { any() % 8 } else { any() }, any(), any(), left]);
            block(&mut state, "NTAB")[..0x800].fill_with(&mut any);
            let one_in = [2, 8, 32][usize::from(any() % 3)];
            block(&mut state, "CHRR")[..0x2000].fill_with(|| if any() % one_in == 0 { 1 << (any() % 8) } else { 0 });
            for frame in 0..3 {
                console.load(&state).unwrap();
                console.picture();
                let seen = console.now().unwrap();
                console.load(&state).unwrap();
                console.hold(0, 1);
                state = console.now().unwrap();
                let apart: Vec<_> = (0..seen.len()).filter(|&at| state[at] != seen[at]).take(9).collect();
                assert!(apart.is_empty(), "game {game}, frame {frame}: bytes {apart:?}");
                hits += u32::from(block(&mut state, "PPUR")[2] >> 6 & 1);
            }
        }
        assert!((1000..8000).contains(&hits), "{hits} hits");
    }

    #[test]
    fn a_wait_for_the_first_sprite_ends_as_if_played_through() {
        const KNOWN: u8 = 0xC9; // CMP #: the core knows it in a wait
        const UNKNOWN: u8 = 0x09; // ORA #: with 0 it does as much where the carry is set, and takes as long
        let mut console = tiny().1;
        console.hold(0, 300);
        let start = console.now().unwrap();
        let mut dice = Dice::new(&[5]);
        let mut any = || dice.below(256) as u8;
        let mut waits = 0;
        for game in 0..500 {
            let [mask, scroll] = [[0x40, 0xC0, 0x60, 0x20][usize::from(any() % 4)], any()];
            let asked = if any() % 4 == 0 { 0x04 } else { 0x02 }; // $2004 isn't the status, so that is no wait
            #[rustfmt::skip]
            let program = |nothing: u8| [
                0x38, 0x2C, 0x02, 0x20, 0x8D, 0x05, 0x20, // SEC, BIT $2002, STA $2005: the next write there is the second
                0xAD, asked, 0x20, 0x29, mask, nothing, 0, 0xD0, 0xF7, // LDA $20xx, AND # until it is clear
                0xAD, asked, 0x20, 0x29, mask, nothing, 0, 0xF0, 0xF7, // until it is set
                0xE6, 0x10, 0xA9, scroll, 0x8D, 0x05, 0x20, 0x4C, 0x01, 0x03, // INC $10, STA $2005 and again
            ];
            let mut state = start.clone();
            block(&mut state, "PPUR")[..2].copy_from_slice(&[any() & 0x3F, 0x1E]);
            block(&mut state, "SPRT")[..0x100].fill_with(&mut any);
            block(&mut state, "NTAB")[..0x800].fill_with(&mut any);
            block(&mut state, "LRAM")[0x10] = 0;
            block(&mut state, "CPUR")[..2].copy_from_slice(&[0x00, 0x03]);
            let after = [KNOWN, UNKNOWN].map(|nothing| {
                let program = program(nothing);
                block(&mut state, "LRAM")[0x300..][..program.len()].copy_from_slice(&program);
                console.load(&state).unwrap();
                console.hold(0, 1 + game % 4);
                let mut after = console.now().unwrap();
                block(&mut after, "LRAM")[0x300..][..program.len()].fill(0);
                after
            });
            assert!(after[0] == after[1], "game {game}");
            waits += u32::from(block(&mut after[0].clone(), "LRAM")[0x10]);
        }
        assert!(waits > 300, "{waits} waits ended");
    }

    #[test]
    fn sprites_copied_twice_by_one_instruction_at_a_frames_end() {
        let mut console = tiny().1;
        console.hold(0, 300);
        let mut state = console.now().unwrap();
        block(&mut state, "PPUR")[..2].copy_from_slice(&[0x00, 0x18]);
        block(&mut state, "CPUR")[..2].copy_from_slice(&[0x00, 0x03]);
        block(&mut state, "LRAM")[0x300..][..6].copy_from_slice(&[0xEE, 0x14, 0x40, 0x4C, 0x00, 0x03]);
        console.load(&state).unwrap();
        console.hold(0, 600); // the core ended the process
    }

    #[test]
    fn a_closed_console_leaves_nothing_behind() {
        let pages = || std::fs::read_to_string("/proc/self/statm").unwrap().split(' ').nth(1).unwrap().parse::<i64>().unwrap();
        let grown = || {
            let before = pages();
            (0..200).for_each(|_| drop(tiny()));
            (pages() - before) / 200
        };
        let each = [(); 5].map(|()| grown()); // other tests ask for memory meanwhile, but not all the time
        assert!(each.iter().any(|&pages| pages < 5), "pages a console: {each:?}");
    }

    /// Memory with odd values, the stack's among them, as lent copies have: the processor often runs wild, and comes to where no game does.
    #[test]
    fn a_state_and_its_buttons_lead_to_one_next_state_in_any_console() {
        let mut dice = Dice::new(&[1]);
        let mut consoles: Vec<Console> = (0..6).map(|_| tiny().1).collect();
        let states = some_states(&mut consoles[0], &mut dice);
        for start in 0..300 {
            let mut state = states[dice.below(100) as usize].clone();
            let [own, cartridge] = consoles[0].memory_pieces();
            for (piece, changes) in [(own.start + 0x100..own.start + 0x200, 200), (own, 200), (cartridge, 1000)] {
                for _ in 0..dice.below(changes) {
                    state[piece.start + dice.below(piece.len() as u64) as usize] = dice.below(256) as u8;
                }
            }
            let buttons = any_buttons(&mut dice);
            let next: Vec<_> = consoles.iter_mut().map(|console| {
                console.load(&states[dice.below(100) as usize]).unwrap();
                console.hold(any_buttons(&mut dice), 1);
                console.load(&state).unwrap();
                console.hold(buttons, 12);
                console.now().unwrap()
            }).collect();
            assert!(next.iter().all(|state| *state == next[0]), "start {start}");
        }
    }

    #[test]
    fn playing_on_is_saving_loading_and_playing() {
        let mut dice = Dice::new(&[2]);
        let ([mut on, mut loaded], before) = ([tiny().1, tiny().1], some_states(&mut tiny().1, &mut dice));
        for frame in 0..3000 {
            let (state, buttons) = (loaded.now().unwrap(), any_buttons(&mut dice));
            loaded.load(&before[frame % 100]).unwrap();
            loaded.load(&state).unwrap();
            [&mut on, &mut loaded].into_iter().for_each(|console| console.hold(buttons, 1));
            assert!(on.now().unwrap() == loaded.now().unwrap(), "frame {frame}");
        }
    }
}
