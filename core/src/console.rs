//! The game console: a libretro core (QuickNES) with one game in it. Hides the C interface, the translated code and where a saved state keeps
//! the memory. A core keeps its state in globals, so each Console loads a copy of the core of its own, and a process can hold many.
use std::cell::Cell;
use std::ffi::{c_char, c_int, c_uint, c_void, CString};
use std::fs::File;
use std::io::Write;
use std::marker::PhantomData;
use std::ops::Range;
use std::os::fd::AsRawFd;
use std::path::Path;

use anyhow::{ensure, Context, Result};
use libloading::Library;
use sha2::{Digest, Sha256};

/// Not a real button: the action buttons are pressed for only the first half of the frames.
pub const TURBO: u16 = 1 << 15;
const ACTION: u16 = 1 << 8 | 1; // A and B, by libretro's numbers

const JOYPAD: c_uint = 1;
const GET_CAN_DUPE: c_uint = 3;
const GET_SYSTEM_DIRECTORY: c_uint = 9;
const SET_PIXEL_FORMAT: c_uint = 10;
const GET_SAVE_DIRECTORY: c_uint = 31;
const GET_AUDIO_VIDEO_ENABLE: c_uint = 47 | 0x10000;
const NO_PICTURE_NO_SOUND: c_int = 8;

#[repr(C)]
struct GameInfo {
    path: *const c_char,
    data: *const c_void,
    size: usize,
    meta: *const c_char,
}

type RetroRun = unsafe extern "C" fn();
type RetroSerialize = unsafe extern "C" fn(*mut c_void, usize) -> bool;
type RetroUnserialize = unsafe extern "C" fn(*const c_void, usize) -> bool;

thread_local! {
    // The core asks for it by a callback that says nothing of who asks; a Console stays on its thread.
    static PRESSED: Cell<u16> = const { Cell::new(0) };
}

extern "C" fn input_state(port: c_uint, device: c_uint, _index: c_uint, button: c_uint) -> i16 {
    i16::from(port == 0 && device == JOYPAD && button < 16 && PRESSED.get() >> button & 1 == 1)
}
extern "C" fn video(_data: *const c_void, _width: c_uint, _height: c_uint, _pitch: usize) {}
extern "C" fn audio_sample(_left: i16, _right: i16) {}
extern "C" fn audio_batch(_data: *const i16, frames: usize) -> usize {
    frames
}
extern "C" fn input_poll() {}

unsafe extern "C" fn environment(command: c_uint, data: *mut c_void) -> bool {
    match command {
        GET_CAN_DUPE => *data.cast::<bool>() = true,
        GET_SYSTEM_DIRECTORY | GET_SAVE_DIRECTORY => *data.cast::<*const c_char>() = c"/tmp".as_ptr(),
        GET_AUDIO_VIDEO_ENABLE => *data.cast::<c_int>() = NO_PICTURE_NO_SOUND,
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

/// The library in a file of translated code, held to the sum it ends with (translated/__init__.py's seal): a half-written one took its process down.
fn sealed(path: &Path) -> Result<Vec<u8>> {
    let mut bytes = std::fs::read(path).with_context(|| format!("{}", path.display()))?;
    let whole = bytes.len().checked_sub(32).filter(|&end| Sha256::digest(&bytes[..end])[..] == bytes[end..]);
    bytes.truncate(whole.with_context(|| format!("{} is not whole: make it again (python -m translated.build)", path.display()))?);
    Ok(bytes)
}

/// Where the memory lies in a saved state: the console's own ($0000-$07FF), then the cartridge's ($6000-$7FFF).
fn memory_in(state: &[u8]) -> Result<[Range<usize>; 2]> {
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
    Ok([block("LRAM")?, block("SRAM")?])
}

pub struct Console {
    run: RetroRun,
    serialize: RetroSerialize,
    unserialize: RetroUnserialize,
    state_size: usize,
    memory: [Range<usize>; 2],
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
            library.get::<unsafe extern "C" fn(extern "C" fn(*const c_void, c_uint, c_uint, usize))>(c"retro_set_video_refresh")?(video);
            library.get::<unsafe extern "C" fn(extern "C" fn(i16, i16))>(c"retro_set_audio_sample")?(audio_sample);
            library.get::<unsafe extern "C" fn(extern "C" fn(*const i16, usize) -> usize)>(c"retro_set_audio_sample_batch")?(audio_batch);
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
                state_size: library.get::<unsafe extern "C" fn() -> usize>(c"retro_serialize_size")?(),
                memory: [0..0, 0..0],
                _core: copy,
                _pieces: pieces,
                _one_thread: PhantomData,
            };
            let mut power_on = Vec::new();
            console.save(&mut power_on)?;
            console.memory = memory_in(&power_on)?;
            Ok(console)
        }
    }

    /// Holds buttons for some frames.
    pub fn hold(&mut self, buttons: u16, frames: u32) {
        let pressed = if buttons & TURBO != 0 { frames / 2 } else { frames };
        self.play(buttons & !TURBO, pressed);
        self.play(buttons & !TURBO & !ACTION, frames - pressed);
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
        self.memory.clone().map(|range| &state[range])
    }
}
