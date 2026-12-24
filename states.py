"""
Save states, compressed with zstd and a dictionary trained on save states: 21 KB raw, 0.6-0.9 KB packed (zlib, before:
7 KB), 25 us to pack and 6 us to unpack (zlib: 200 and 60), and each one unpacks alone. A packed state names its
dictionary in its zstd frame header; dictionaries live in the facts database (table dictionaries), so any process
that can read the database can unpack any state. States from before (zlib: older stores and checkpoints) still unpack.

The main process packs (workers send states raw). A dictionary is trained on TRAIN_ON states drawn evenly from all the
run's, and again each time their number has grown RETRAIN_AT times: trained on the latest states alone, it knew one part
of the game and F4's live states took 1.4 KB each instead of 0.9.
"""
import random
import threading
import zlib

import zstandard as zstd

import facts
from column import Column

LEVEL = 3  # level 6: a sixth smaller, half as long again to pack
TRAIN_ON = 2000
DICTIONARY_BYTES = 500_000  # 112 KB: a sixth larger states; 1 MB: too few states to fill it, twice as large
RETRAIN_AT = 4
MAGIC = b"\x28\xb5\x2f\xfd"

_connection = None
_reading = None  # the default database, for what only unpacks
_lock = threading.Lock()


class _Decompressors(threading.local):
    """Each thread's own: one decompressor shared by the viewer's threads crashed it (zstd contexts aren't thread-safe)."""
    def __init__(self):
        self.by_dictionary = {0: zstd.ZstdDecompressor()}


_decompressors = _Decompressors()


def use(connection):
    """The database dictionaries are kept in (default: facts.DATABASE, opened when first needed). Another one gets a packer of its own: a state
    packed with a dictionary that its database lacks can't be read again."""
    global _connection, _packer
    if connection is not _connection:
        _connection, _packer = connection, _Packer()


def _reader():
    global _reading
    with _lock:
        if _reading is None or _reading[0] != facts.DATABASE:
            _reading = facts.DATABASE, facts.reader(check_same_thread=False)
    return _reading[1]


def _database():
    global _connection
    with _lock:  # the viewer unpacks from several threads
        if _connection is None:
            _connection = facts.connect(check_same_thread=False)
    return _connection


def unpack(packed):
    if packed[:4] != MAGIC:
        return zlib.decompress(packed)
    number = zstd.get_frame_parameters(packed).dict_id
    mine = _decompressors.by_dictionary
    if number not in mine:
        connection = _connection or _reader()
        with _lock:  # one connection, several threads: unguarded, a query here came back empty or raised
            data = connection.execute("SELECT data FROM dictionaries WHERE id = ?", (number,)).fetchone()
        assert data, f"state packed with dictionary {number}, which isn't in the database"
        mine[number] = zstd.ZstdDecompressor(dict_data=zstd.ZstdCompressionDict(data[0]))
    return mine[number].decompress(packed)


def compressed(compressor, raw):
    """Copied: the compressor's result keeps its whole worst-case buffer (the raw state's ~21 KB for ~0.6 KB packed), so a chunk's
    unwritten states took most of the main process's memory per row."""
    return bytes(memoryview(compressor.compress(raw)))


class _Packer:
    def __init__(self):
        self.compressor = None  # set on first use, from the newest dictionary in the database
        self.sample = []  # packed states drawn evenly from all seen, to train on
        self.seen = 0
        self.train_at = TRAIN_ON  # the number seen at which to train next
        self.draw = random.Random(0)

    def pack(self, raw):
        if self.compressor is None:
            self._start()
        packed = compressed(self.compressor, raw)
        if raw:  # a test's stateless save: training on 2,000 of them crashed zstd
            self._see(packed)
        return packed

    def _start(self):
        """Goes on from what the database holds: its newest dictionary, and a sample of its live states."""
        newest = _database().execute("SELECT data FROM dictionaries ORDER BY trained_at DESC LIMIT 1").fetchone()
        self._adopt(zstd.ZstdCompressionDict(newest[0]) if newest else None)
        rows = [row for row, in _database().execute("SELECT rowid FROM states")]
        self.seen = len(rows)
        self.sample = [_database().execute("SELECT state FROM states WHERE rowid = ?", (row,)).fetchone()[0]
                       for row in self.draw.sample(rows, min(TRAIN_ON, len(rows)))]
        if newest:
            self.train_at = max(TRAIN_ON, RETRAIN_AT * self.seen)

    def _see(self, packed):
        self.seen += 1
        if len(self.sample) < TRAIN_ON:
            self.sample.append(packed)
        elif (k := self.draw.randrange(self.seen)) < TRAIN_ON:
            self.sample[k] = packed
        if self.seen >= self.train_at:
            self._train()
            self.train_at = RETRAIN_AT * self.seen

    def _adopt(self, dictionary):
        self.compressor = zstd.ZstdCompressor(level=LEVEL, dict_data=dictionary) if dictionary else zstd.ZstdCompressor(level=LEVEL)

    def _train(self):
        dictionary = zstd.train_dictionary(DICTIONARY_BYTES, [unpack(p) for p in self.sample])
        connection = _database()
        with facts.writing(connection):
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
    A store of no database (a trip's small world, in a worker) packs without a dictionary: one could only come from, and go to, the machine's default file.
    """

    def __init__(self, connection):
        self.connection = connection
        self.keys = Column(object)  # per save: (run, row) its state is kept under
        self.alive = Column(bool)
        self.waiting = {}  # save -> packed state not yet written

    def append(self, raw, key):
        self.waiting[len(self.keys)] = pack(raw) if self.connection else compressed(zstd.ZstdCompressor(level=LEVEL), raw)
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
