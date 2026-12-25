"""
Headless NES: drives a libretro core directly through ctypes. Video and audio are thrown away; all
we use is advancing frames, save states, and the 2 KB of system RAM.
"""

import ctypes
import struct
import zlib
import os

import numpy as np

import translated

BUTTONS = {"B": 0, "SELECT": 2, "START": 3, "UP": 4, "DOWN": 5, "LEFT": 6, "RIGHT": 7, "A": 8}
SYSTEM_RAM = 2
PIXEL_FORMAT_XRGB8888 = 1
PIXEL_FORMAT_RGB565 = 2
SILENT = 8  # in shim/shim.c's shim_outputs: the core makes no sound (nobody hears it)

VideoCallback = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t)
# The per-frame callbacks are answered in C (shim/shim.c) so emulation never calls back into Python.
SHIM_CALLBACKS = {
    "retro_set_video_refresh": "shim_video",
    "retro_set_audio_sample": "shim_audio_sample",
    "retro_set_audio_sample_batch": "shim_audio_batch",
    "retro_set_input_poll": "shim_input_poll",
    "retro_set_input_state": "shim_input_state",
}

SHIM_FUNCTIONS = [*SHIM_CALLBACKS.values(), "shim_run", "shim_environment", "shim_set_directory", "shim_outputs", "shim_pixel_format"]

class GameInfo(ctypes.Structure):
    _fields_ = [("path", ctypes.c_char_p), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t),
                ("meta", ctypes.c_char_p)]


def state_blocks(state):
    """Offsets of the tagged blocks in a QuickNES save state: {tag: (start, size)}. Layout: 8-byte header, then tag, size, data."""
    blocks, offset = {}, 8
    while offset + 8 <= len(state):
        tag, size = state[offset:offset + 4].decode(), int.from_bytes(state[offset + 4:offset + 8], "little")
        blocks[tag] = (offset + 8, size)
        offset += 8 + size
    return blocks


class MemoryView:
    """
    Single bytes of a save state's memory, indexed like Emulator.memory() (system RAM, then cartridge
    RAM from 0x800), without building the 10 KB array. For hot loops that read a handful of bytes.
    """
    __slots__ = ("_state", "_system_start", "_cartridge_start")

    def __init__(self, state, system_start, cartridge_start):
        self._state, self._system_start, self._cartridge_start = state, system_start, cartridge_start

    def __getitem__(self, index):
        return self._state[self._system_start + index if index < 0x800 else self._cartridge_start + index - 0x800]

    def take(self, indices):
        """Many bytes at once, like numpy's take on Emulator.memory()."""
        indices = np.asarray(indices)
        offsets = np.where(indices < 0x800, self._system_start + indices, self._cartridge_start + indices - 0x800)
        return np.frombuffer(self._state, np.uint8)[offsets]


def png(image):
    """An RGB picture [height, width, 3] (Emulator.frame) as PNG bytes."""
    height, width, _ = image.shape
    rows = b"".join(b"\0" + image[y].tobytes() for y in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


def button_mask(*names):
    return sum(1 << BUTTONS[name] for name in names)


TURBO = 1 << 15  # not a real button: Emulator.run presses A and B for only the first half of the frames
TURBO_BUTTONS = button_mask("A", "B")


_game_in = {}  # core file -> the ROM last opened in it


class Emulator:
    """
    One emulator per process: libretro cores keep their state in globals, so a second instance in
    the same process would share it.
    """

    def __init__(self, core_path, rom_path, scratch_dir="/tmp/nes-explorer", shim_path=None, pieces=None):
        """pieces: a file of the ROM's translated code to play by, not the one made for it here (translated)."""
        os.makedirs(scratch_dir, exist_ok=True)
        self._scratch_dir = ctypes.c_char_p(scratch_dir.encode())
        self._buttons = 0
        self.frames_run = 0  # since it was opened, for who counts what a question costs
        self._last_frame = None
        self._capturing_video = False
        self._core = ctypes.CDLL(core_path)
        self._shim = ctypes.CDLL(shim_path or os.environ["SHIM"])
        if missing := [name for name in SHIM_FUNCTIONS if not hasattr(self._shim, name)]:
            raise RuntimeError(f"{self._shim._name} has no {', '.join(missing)}: it was built from an older shim/shim.c. "
                               "Restart nix develop: the shell builds SHIM from the code it was entered in.")
        # Kept as attributes so they aren't garbage collected while the core holds them.
        self._capture_callback = VideoCallback(self._capture)
        self._shim.shim_set_directory(self._scratch_dir)
        self._core.retro_set_environment(ctypes.cast(self._shim.shim_environment, ctypes.c_void_p))
        for setter, shim_function in SHIM_CALLBACKS.items():
            getattr(self._core, setter)(ctypes.cast(getattr(self._shim, shim_function), ctypes.c_void_p))
        self._output(video=False)
        self._retro_run = ctypes.cast(self._core.retro_run, ctypes.c_void_p)
        self._core.retro_init()
        self.translated = translated.use(self._core, core_path, rom_path, pieces)  # else the interpreter plays
        self._rom = open(rom_path, "rb").read()
        game = GameInfo(rom_path.encode(), ctypes.cast(ctypes.c_char_p(self._rom), ctypes.c_void_p),
                        len(self._rom), None)
        self._core_path, self._rom_path = map(os.path.realpath, (core_path, rom_path))
        _game_in[self._core_path] = self._rom_path  # before it loads: a ROM that fails to has changed the core too
        if not self._core.retro_load_game(ctypes.byref(game)):
            raise RuntimeError(f"Core {core_path} failed to load {rom_path}")
        self._core.retro_serialize_size.restype = ctypes.c_size_t
        self._core.retro_get_memory_data.restype = ctypes.c_void_p
        self._core.retro_get_memory_size.restype = ctypes.c_size_t
        self.state_size = self._core.retro_serialize_size()
        self._state_buffer = ctypes.create_string_buffer(self.state_size)
        if (ram_size := self._core.retro_get_memory_size(SYSTEM_RAM)) != 2048 or not self._core.retro_get_memory_data(SYSTEM_RAM):
            raise RuntimeError(f"Core {core_path} exposes no 2 KB system RAM (got {ram_size} bytes)")
        # The core doesn't expose cartridge RAM ($6000-$7FFF) directly, but save states include it.
        self.power_on = self.save()  # the game as switched on
        blocks = state_blocks(self.power_on)
        if "SRAM" not in blocks:
            raise RuntimeError(f"Save states from {core_path} have no cartridge RAM block")
        # Every state from this core and game has the same layout, so the offsets are found once.
        self._system_slice = slice(blocks["LRAM"][0], sum(blocks["LRAM"]))
        self._cartridge_slice = slice(blocks["SRAM"][0], sum(blocks["SRAM"]))
        self._nametable_slice = slice(blocks["NTAB"][0], sum(blocks["NTAB"]))
        self._ppu_start = blocks["PPUR"][0]
        self._blocks = blocks

    @property
    def holds_its_game(self):
        """Not once another game was opened in this process's one core: every read and press would be of that one."""
        return _game_in[self._core_path] == self._rom_path

    @property
    def ram(self):
        """The current system RAM, not copied. Asked of the core each time: it moves when the game is opened again, and an older view then read
        freed memory (wall's look, Dec 23)."""
        self._check_game()
        return np.ctypeslib.as_array(ctypes.cast(self._core.retro_get_memory_data(SYSTEM_RAM), ctypes.POINTER(ctypes.c_uint8)), (2048,))

    def _check_game(self):
        if not self.holds_its_game:
            raise RuntimeError(f"this emulator opened {self._rom_path}, and since then {_game_in[self._core_path]} was opened in the same core: open it again")

    @property
    def _pixel_format(self):
        return ctypes.c_int.in_dll(self._shim, "shim_pixel_format").value

    def _capture(self, data, width, height, pitch):
        if data:
            self._last_frame = (ctypes.string_at(data, height * pitch), width, height, pitch)

    def run(self, buttons=0, frames=1, picture=False):
        """Holds buttons for frames frames. The loop runs in C. With TURBO set, A and B are let go for the second
        half: most games act once per press, so holding fire fires once. picture=True draws the last frame (see
        picture()); drawing every frame costs ~7x."""
        self._check_game()
        self.frames_run += frames
        if buttons & TURBO:
            held = buttons & ~TURBO
            pressed = frames // 2
            self._buttons = held
            self._shim.shim_run(self._retro_run, held, pressed)
            buttons, frames = held & ~TURBO_BUTTONS, frames - pressed
        self._buttons = buttons
        if picture and not self._capturing_video:
            self._shim.shim_run(self._retro_run, buttons, frames - 1)
            self.capture_video(True)
            self._shim.shim_run(self._retro_run, buttons, 1)
            self.capture_video(False)
        else:
            self._shim.shim_run(self._retro_run, buttons, frames)

    def save(self):
        self._check_game()
        if not self._core.retro_serialize(self._state_buffer, self.state_size):
            raise RuntimeError("Save state failed")
        return self._state_buffer.raw

    def memory(self, state=None):
        """System RAM ($0000-$07FF) followed by cartridge RAM ($6000-$7FFF), as one uint8 array."""
        state = state or self.save()
        return np.concatenate([np.frombuffer(state[self._system_slice], np.uint8),
                               np.frombuffer(state[self._cartridge_slice], np.uint8)])

    def state_offsets(self, memory_indices):
        """Where each given index of memory() sits inside a save state, so hot loops can read bytes directly."""
        memory_indices = np.asarray(memory_indices)
        return np.where(memory_indices < 0x800, self._system_slice.start + memory_indices,
                        self._cartridge_slice.start + memory_indices - 0x800)

    def view(self, state):
        """Like memory(state), but reads bytes on demand; much cheaper when only a few are needed."""
        return MemoryView(state, self._system_slice.start, self._cartridge_slice.start)

    def nametable(self, state=None):
        """The background tile layout (2 KB), from a save state or the current one."""
        return (state or self.save())[self._nametable_slice]

    def block(self, state, name):
        """One named block of a save state (e.g. "SPRT" sprites, "CHRR" tile graphics, "MAPR" mapper registers)."""
        start, size = self._blocks[name]
        return state[start:start + size]

    def scroll(self, state):
        """The picture chip's scroll as (x 0-511, y 0-479), read from its registers: the same hardware in every NES
        game. QuickNES keeps the PPU's 15-bit temporary address ("loopy t": coarse x, coarse y, name table, fine y)
        at PPUR bytes 8-9 and the fine x at byte 10."""
        t = state[self._ppu_start + 8] | state[self._ppu_start + 9] << 8
        x = (t & 31) * 8 + (state[self._ppu_start + 10] & 7) + 256 * ((t >> 10) & 1)
        y = ((t >> 5) & 31) * 8 + ((t >> 12) & 7) + 240 * ((t >> 11) & 1)
        return x, min(y, 479)

    def load(self, state):
        self._check_game()
        if not self._core.retro_unserialize(state, len(state)):
            raise RuntimeError("Load state failed")

    def screenshot(self):
        """Runs one more frame and returns it as RGB [height, width, 3]. For debugging only."""
        return self.frame(self._buttons)

    def frame(self, buttons):
        """Holds buttons for one frame, with video on, and returns the picture as RGB [height, width, 3]."""
        was_capturing = self._capturing_video
        self.capture_video(True)
        self.run(buttons)
        self.capture_video(was_capturing)
        return self.picture()

    def _output(self, video):
        # QUICKNES_CORE=$STOCK_QUICKNES_CORE plays on the stock core, whose sound registers drift when it is silent.
        silent = 0 if self._core._name == os.environ.get("STOCK_QUICKNES_CORE") else SILENT
        ctypes.c_int.in_dll(self._shim, "shim_outputs").value = silent | int(video)

    def capture_video(self, on):
        """With video on, every frame is drawn and picture() shows the latest. Off skips drawing (faster)."""
        self._core.retro_set_video_refresh(self._capture_callback if on else ctypes.cast(self._shim.shim_video, ctypes.c_void_p))
        self._capturing_video = on
        self._output(video=on)

    def picture(self):
        """The last frame drawn while capturing video, as RGB [height, width, 3]."""
        raw, width, height, pitch = self._last_frame
        if self._pixel_format == PIXEL_FORMAT_XRGB8888:
            pixels = np.frombuffer(raw, np.uint8).reshape(height, pitch // 4, 4)[:, :width]
            return pixels[..., 2::-1].copy()
        words = np.frombuffer(raw, np.uint16).reshape(height, pitch // 2)[:, :width].astype(np.uint32)
        if self._pixel_format == PIXEL_FORMAT_RGB565:
            channels = [(words >> 11) & 31, (words >> 5) & 63, words & 31]
            maxima = [31, 63, 31]
        else:
            channels = [(words >> 10) & 31, (words >> 5) & 31, words & 31]
            maxima = [31, 31, 31]
        return np.stack([c * 255 // m for c, m in zip(channels, maxima)], -1).astype(np.uint8)
