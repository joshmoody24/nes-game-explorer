"""
Save states, compressed with zstd and a dictionary trained on save states: 21 KB raw, 0.6 KB packed (zlib, before:
7 KB), 20 us to pack and 7 us to unpack (zlib: 200 and 60), and each one unpacks alone. A packed state names its
dictionary in its zstd frame header; dictionaries live in the facts database (table dictionaries), so any process
that can read the database can unpack any state. States from before (zlib: older stores and checkpoints) still unpack.

The main process packs (workers send states raw): the first TRAIN_ON states it packs train a dictionary, and a new one
is trained when packed sizes drift DRIFT times past what the dictionary did when new (a new part of the game).
"""
import threading
import zlib
from collections import deque

import zstandard as zstd

import facts

LEVEL = 3  # dictionary levels 1/3/6/9: 0.69/0.58/0.51/0.49 KB, 12/20/36/52 us to pack; all unpack in 4-11 us
TRAIN_ON = 2000
DICTIONARY_BYTES = 112_000
DRIFT = 1.5
JUDGE_OVER = 500  # packed states averaged to judge drift
MAGIC = b"\x28\xb5\x2f\xfd"

_connection = None
_lock = threading.Lock()
_decompressors = {0: zstd.ZstdDecompressor()}


def use(connection):
    """The database dictionaries are kept in (default: facts.DATABASE, opened when first needed)."""
    global _connection
    _connection = connection


def _database():
    with _lock:  # the viewer unpacks from several threads
        if _connection is None:
            use(facts.connect(check_same_thread=False))
    return _connection


def unpack(packed):
    if packed[:4] != MAGIC:
        return zlib.decompress(packed)
    number = zstd.get_frame_parameters(packed).dict_id
    if number not in _decompressors:
        data = _database().execute("SELECT data FROM dictionaries WHERE id = ?", (number,)).fetchone()
        assert data, f"state packed with dictionary {number}, which isn't in the database"
        _decompressors[number] = zstd.ZstdDecompressor(dict_data=zstd.ZstdCompressionDict(data[0]))
    return _decompressors[number].decompress(packed)


class _Packer:
    def __init__(self):
        self.dictionary = None
        self.compressor = None  # set on first use: the newest dictionary in the database, or none yet
        self.recent = deque(maxlen=TRAIN_ON)  # the latest packed states, to train on
        self.sizes = deque(maxlen=JUDGE_OVER)
        self.baseline = None  # mean packed size while the dictionary was new

    def pack(self, raw):
        if self.compressor is None:
            newest = _database().execute("SELECT data FROM dictionaries ORDER BY rowid DESC LIMIT 1").fetchone()
            self._adopt(zstd.ZstdCompressionDict(newest[0]) if newest else None)
        packed = self.compressor.compress(raw)
        self.recent.append(packed)
        self.sizes.append(len(packed))
        if len(self.sizes) == JUDGE_OVER:
            mean = sum(self.sizes) / JUDGE_OVER
            if self.baseline is None:
                self.baseline = mean
            elif (self.dictionary is None and len(self.recent) == TRAIN_ON) or mean > DRIFT * self.baseline:
                self._train()
            self.sizes.clear()
        return packed

    def _adopt(self, dictionary):
        self.dictionary = dictionary
        self.compressor = zstd.ZstdCompressor(level=LEVEL, dict_data=dictionary) if dictionary else zstd.ZstdCompressor(level=LEVEL)
        self.baseline = None
        self.sizes.clear()

    def _train(self):
        dictionary = zstd.train_dictionary(DICTIONARY_BYTES, [unpack(p) for p in self.recent])
        with _database() as connection:
            connection.execute("INSERT OR IGNORE INTO dictionaries (id, trained_at, data) VALUES (?, ?, ?)",
                               (dictionary.dict_id(), facts.now(), dictionary.as_bytes()))
        _decompressors[dictionary.dict_id()] = zstd.ZstdDecompressor(dict_data=dictionary)
        self._adopt(dictionary)


_packer = _Packer()


def pack(raw):
    return _packer.pack(raw)
