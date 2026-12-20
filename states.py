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
from column import Column

LEVEL = 3  # dictionary levels 1/3/6/9: 0.69/0.58/0.51/0.49 KB, 12/20/36/52 us to pack; all unpack in 4-11 us
TRAIN_ON = 2000
DICTIONARY_BYTES = 112_000
DRIFT = 1.5
JUDGE_OVER = 500  # packed states averaged to judge drift
MAGIC = b"\x28\xb5\x2f\xfd"

_connection = None
_lock = threading.Lock()


class _Decompressors(threading.local):
    """Each thread's own: one decompressor shared by the viewer's threads crashed it (zstd contexts aren't thread-safe)."""
    def __init__(self):
        self.by_dictionary = {0: zstd.ZstdDecompressor()}


_decompressors = _Decompressors()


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
    mine = _decompressors.by_dictionary
    if number not in mine:
        connection = _database()
        with _lock:  # one connection, several threads: unguarded, a query here came back empty or raised
            data = connection.execute("SELECT data FROM dictionaries WHERE id = ?", (number,)).fetchone()
        assert data, f"state packed with dictionary {number}, which isn't in the database"
        mine[number] = zstd.ZstdDecompressor(dict_data=zstd.ZstdCompressionDict(data[0]))
    return mine[number].decompress(packed)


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
        # Copied: the compressor's result keeps its whole worst-case buffer (the raw state's ~21 KB for ~0.6 KB packed),
        # so a chunk's unwritten states took most of the main process's memory per row.
        packed = bytes(memoryview(self.compressor.compress(raw)))
        if not raw:  # a test's stateless save: training on 2,000 of them crashed zstd
            return packed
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
        self._adopt(dictionary)


_packer = _Packer()


def pack(raw):
    return _packer.pack(raw)


class Store:
    """
    An archive's states, packed, in the facts database (table states) under (run, row); it acts like a list of them
    (b"" once freed). A new save's state waits in memory until its chunk's facts are written (journal.py takes it
    then, in the same transaction), so a crashed chunk leaves none behind.
    """

    def __init__(self, connection):
        self.connection = connection
        self.keys = Column(object)  # per save: (run, row) its state is kept under
        self.alive = Column(bool)
        self.waiting = {}  # save -> packed state not yet written

    def append(self, packed, key):
        self.waiting[len(self.keys)] = packed
        self.refer(key)

    def refer(self, key):
        """A state already in the database."""
        self.keys.append(key)
        self.alive.append(True)

    def __getitem__(self, i):
        if not self.alive[i]:
            return b""
        if i in self.waiting:
            return self.waiting[i]
        return self.connection.execute("SELECT state FROM states WHERE run = ? AND row = ?", self.keys[i]).fetchone()[0]

    def free(self, i):
        """Save i is retired: its state is no longer read (the database's copy goes with its retirement)."""
        self.alive[i] = False
        self.waiting.pop(i, None)

    def live(self, i):
        return self.alive[i]

    def keep_only(self, saves):
        """Forgets the keys of all but saves (ascending; every live one): see Archive.forget_retired."""
        self.keys.keep_only(saves)

    def __len__(self):
        return len(self.keys)

    def waiting_bytes(self):
        return sum(map(len, self.waiting.values()))

    def take_waiting(self):
        """(run, row, packed state) of the states not yet written; they are the database's from now on."""
        taken = [(*self.keys[i], packed) for i, packed in self.waiting.items()]
        self.waiting.clear()
        return taken
