"""
What a step of play changed in the game's memory. The work is news.rs's: in Python and numpy it took a fifth of a worker's time in the tiny game.
"""
import ctypes
import os

import numpy as np


class _News(ctypes.Structure):
    """news.rs's struct News, field for field."""
    _fields_ = [("starts", ctypes.c_size_t * 2), ("lengths", ctypes.c_size_t * 2), ("memory", ctypes.c_void_p), ("bytes", ctypes.c_void_p),
                ("risen", ctypes.c_void_p), ("marks", ctypes.c_void_p), ("changed", ctypes.c_uint32), ("rose", ctypes.c_uint32), ("same", ctypes.c_bool),
                ("touched", ctypes.c_uint8), ("inner", ctypes.c_void_p)]


_rust = ctypes.CDLL(os.environ["NEWS"]) if "NEWS" in os.environ else None  # a shell from before news.rs has none
if _rust:
    _rust.news_size.restype = ctypes.c_size_t
if not _rust or _rust.news_size() != ctypes.sizeof(_News):
    raise RuntimeError("news.py and this shell's NEWS, the library built from news.rs, don't fit: restart nix develop, or run by tools/dev")
_rust.news_is_new.argtypes, _rust.news_is_new.restype = [ctypes.c_uint8] * 3, ctypes.c_bool
for _name, _arguments in {"open": [], "close": [], "begin": [ctypes.c_char_p], "step": [ctypes.c_char_p]}.items():
    getattr(_rust, f"news_{_name}").argtypes = [ctypes.POINTER(_News), *_arguments]
    getattr(_rust, f"news_{_name}").restype = None


def brings(value, seen):
    """Whether a byte's value is new beside its earlier ones, seen = (their bits OR'd, the highest): news.rs's is_new."""
    return _rust.news_is_new(value, *seen)


class News:
    """One worker's, for all its tries: begin(state), then step(state) after each step. memory: Emulator.memory of the last state, always the same
    array. changed, rose (indices of memory: rose brings a value no try saw before), same (exactly the bytes of the step before changed)
    and touched (the marks of what changed) tell of the last step; after a try's first, which has nothing before it, nothing changed
    and all marks are touched."""

    def __init__(self, emulator):
        pieces = emulator.layout.memory
        self._state_size, size = emulator.state_size, sum(piece.stop - piece.start for piece in pieces)
        self.memory, self._marks = np.zeros(size, np.uint8), np.zeros(size, np.uint8)
        self._bytes, self._risen = np.zeros(size, np.uint32), np.zeros(size, np.uint32)
        self._last = _News(tuple(piece.start for piece in pieces), tuple(piece.stop - piece.start for piece in pieces),
                           *(array.ctypes.data for array in (self.memory, self._bytes, self._risen, self._marks)))
        self._pointer = ctypes.byref(self._last)
        _rust.news_open(self._pointer)

    def __del__(self):
        _rust.news_close(self._pointer)

    def begin(self, state, marked=()):
        """marked: the bytes that carry each mark, the first mark being 1, the next 2, 4, ..."""
        assert len(state) == self._state_size and len(marked) <= 8
        self._marks[:] = 0
        for k, indices in enumerate(marked):
            self._marks[list(indices)] |= 1 << k
        _rust.news_begin(self._pointer, state)

    def step(self, state):
        _rust.news_step(self._pointer, state)
        last = self._last
        self.count, self.same, self.touched = last.changed, last.same, last.touched
        self.rose = self._risen[:last.rose].copy() if last.rose else ()

    @property
    def changed(self):
        return self._bytes[:self.count]

    def carrying(self, mark):
        """The changed bytes that carry mark."""
        return self.changed[(self._marks[self.changed] & mark) > 0].tolist() if self.touched & mark else []
