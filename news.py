"""
What a step of play changed in the game's memory, and playing on until a step changes something. The work is news.rs's: in Python and numpy it took a fifth of a worker's time in the tiny game.
"""
import ctypes
import os

import numpy as np


class _News(ctypes.Structure):
    """news.rs's struct News, field for field."""
    _fields_ = [("starts", ctypes.c_size_t * 2), ("lengths", ctypes.c_size_t * 2), ("memory", ctypes.c_void_p), ("bytes", ctypes.c_void_p),
                ("risen", ctypes.c_void_p), ("marks", ctypes.c_void_p), ("aside", ctypes.c_size_t * 2), ("changed", ctypes.c_uint32), ("rose", ctypes.c_uint32), ("repeats", ctypes.c_uint32),
                ("touched", ctypes.c_uint8), ("aside_changed", ctypes.c_bool), ("inner", ctypes.c_void_p)]


class _Player(ctypes.Structure):
    """news.rs's struct Player, field for field."""
    _fields_ = [("run", ctypes.c_void_p), ("frame", ctypes.c_void_p), ("save", ctypes.c_void_p), ("state", ctypes.c_void_p), ("size", ctypes.c_size_t),
                ("holds", ctypes.c_void_p)]


_rust = ctypes.CDLL(os.environ["NEWS"]) if "NEWS" in os.environ else None  # a shell from before news.rs has none
if _rust:
    _rust.news_size.restype = ctypes.c_size_t
if not _rust or _rust.news_size() != ctypes.sizeof(_News):
    raise RuntimeError("news.py and this shell's NEWS, the library built from news.rs, don't fit: restart nix develop, or run by tools/dev")
_rust.news_is_new.argtypes, _rust.news_is_new.restype = [ctypes.c_uint8] * 3, ctypes.c_bool
for _name, _arguments in {"open": [], "close": [], "begin": [ctypes.c_char_p], "step": [ctypes.c_char_p],
                          "play": [ctypes.POINTER(_Player), ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint8, ctypes.c_uint32]}.items():
    getattr(_rust, f"news_{_name}").argtypes = [ctypes.POINTER(_News), *_arguments]
    getattr(_rust, f"news_{_name}").restype = ctypes.c_ssize_t if _name == "play" else None


def brings(value, seen):
    """Whether a byte's value is new beside its earlier ones, seen = (their bits OR'd, the highest): news.rs's is_new."""
    return _rust.news_is_new(value, *seen)


class News:
    """One worker's, for all its tries: begin(state), then step(state) after each step. memory: Emulator.memory of the last state, always the same
    array. changed, rose (indices of memory: rose brings a value no try saw before), repeats (how many steps in a row changed exactly
    the bytes of the step before) and touched (the marks of what changed) tell of the last step; after a try's first, which has nothing before it,
    nothing changed and all marks are touched."""

    def __init__(self, emulator):
        pieces = emulator.layout.memory
        self._state_size, size = emulator.state_size, sum(piece.stop - piece.start for piece in pieces)
        self.memory, self._marks = np.zeros(size, np.uint8), np.zeros(size, np.uint8)
        self._bytes, self._risen = np.zeros(size, np.uint32), np.zeros(size, np.uint32)
        self._last = _News(tuple(piece.start for piece in pieces), tuple(piece.stop - piece.start for piece in pieces),
                           *(array.ctypes.data for array in (self.memory, self._bytes, self._risen, self._marks)), (emulator.layout.camera.start, emulator.layout.camera.stop - emulator.layout.camera.start))
        self._pointer = ctypes.byref(self._last)
        _rust.news_open(self._pointer)

    def __del__(self):
        _rust.news_close(self._pointer)

    def plays(self, emulator, buttons, frames):
        """Makes play press one of buttons at each step, for frames frames."""
        self._emulator, self._frames = emulator, frames
        self._holds = np.array([emulator.holds(button, frames) for button in buttons], np.uint32)
        self._player = _Player(*emulator.calls(), self._holds.ctypes.data)

    def play(self, pressed, stops, repeats):
        """Goes on from where the emulator is, pressing pressed (an index into plays' buttons for each step), until a step touches a mark of
        stops, brings a value never seen, moves the camera (the layout's piece for it) or is the repeats-th in a row to change the same bytes.
        (How many steps it took, the state there.)"""
        steps = _rust.news_play(self._pointer, self._player, bytes(pressed), len(pressed), stops, repeats)
        if steps < 0:
            raise RuntimeError("Save state failed")
        self._emulator.frames_run += steps * self._frames
        self._tell()
        return steps, self._emulator.saved()

    def begin(self, state, marked=()):
        """marked: the bytes that carry each mark, the first mark being 1, the next 2, 4, ..."""
        assert len(state) == self._state_size and len(marked) <= 8
        self._marks[:] = 0
        for k, indices in enumerate(marked):
            self._marks[list(indices)] |= 1 << k
        _rust.news_begin(self._pointer, state)
        self.repeats = 0

    def step(self, state):
        _rust.news_step(self._pointer, state)
        self._tell()

    def _tell(self):
        last = self._last
        self.count, self.repeats, self.touched = last.changed, last.repeats, last.touched
        self.rose = self._risen[:last.rose].copy() if last.rose else ()

    @property
    def changed(self):
        return self._bytes[:self.count]

    def carrying(self, mark):
        """The changed bytes that carry mark."""
        return self.changed[(self._marks[self.changed] & mark) > 0].tolist() if self.touched & mark else []

    def forget_repeats(self):
        self._last.repeats = self.repeats = 0

    def mark(self, indices, mark):
        self._marks[indices] |= mark


class Noting:
    """The memory of a News as a rule reads it: every byte read of it carries mark from then on, in later tries too. What a rule that goes by memory
    alone says, it says again until a byte it read changes."""

    def __init__(self, news, mark):
        self._news, self._mark, self._every = news, mark, np.arange(len(news.memory))
        self.read = set()

    def note(self, indices):
        if new := set(indices) - self.read:
            self.read |= new
            self._news.mark(list(new), self._mark)

    def __getitem__(self, index):
        if index.__class__ is not int or index not in self.read:
            self.note(np.atleast_1d(self._every[index]).tolist())
        return self._news.memory[index]

    def take(self, indices):
        return self[np.asarray(indices)]
