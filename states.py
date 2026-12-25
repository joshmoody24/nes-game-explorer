"""
An archive's save states, packed (packing.py), and the dictionaries they are packed with, which live in the facts database (table dictionaries), so any
process that can read the database can unpack any state.

Workers pack what they find with the dictionary the main process packs with. One is trained on TRAIN_ON states drawn evenly from all the
run's, and again each time their number has grown RETRAIN_AT times: trained on the latest states alone, it knew one part
of the game and F4's live states took 1.4 KB each instead of 0.9.
"""
import random
import threading

import zstandard as zstd

import facts
from column import Column
from packing import Decompressors, Packer

TRAIN_ON = 2000
DICTIONARY_BYTES = 500_000  # 112 KB: a sixth larger states; 1 MB: too few states to fill it, twice as large
RETRAIN_AT = 4

_connection = None
_reading = None  # the default database, for what only unpacks
_lock = threading.Lock()


_decompressors = Decompressors()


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


def dictionary(number):
    connection = _connection or _reader()
    with _lock:  # one connection, several threads: unguarded, a query here came back empty or raised
        data = connection.execute("SELECT data FROM dictionaries WHERE id = ?", (number,)).fetchone()
    assert data, f"state packed with dictionary {number}, which isn't in the database"
    return data[0]


def unpack(packed):
    return _decompressors.unpack(packed, dictionary)


class _Packer:
    def __init__(self):
        self._newest = None  # packs with the newest dictionary in the database; set on first use
        self.sample = []  # packed states drawn evenly from all kept, to train on
        self.seen = 0
        self.train_at = TRAIN_ON  # the number seen at which to train next
        self.draw = random.Random(0)

    def newest(self):
        if self._newest is None:
            self._start()
        return self._newest

    def pack(self, raw):
        """raw packed, and counted."""
        packed = self.newest().pack(raw)
        if raw:  # a test's stateless save: training on 2,000 of them crashed zstd
            self.count(packed)
        return packed

    def _start(self):
        """Goes on from what the database holds: its newest dictionary, and a sample of its live states."""
        newest = _database().execute("SELECT data FROM dictionaries ORDER BY trained_at DESC LIMIT 1").fetchone()
        self._newest = Packer(newest[0] if newest else None)
        rows = [row for row, in _database().execute("SELECT rowid FROM states")]
        self.seen = len(rows)
        self.sample = [_database().execute("SELECT state FROM states WHERE rowid = ?", (row,)).fetchone()[0]
                       for row in self.draw.sample(rows, min(TRAIN_ON, len(rows)))]
        if newest:
            self.train_at = max(TRAIN_ON, RETRAIN_AT * self.seen)

    def count(self, packed):
        """One more state of the run's: it may be trained on, and may make it time to train."""
        self.newest()  # what it goes on from is read before the first is counted
        self.seen += 1
        if len(self.sample) < TRAIN_ON:
            self.sample.append(packed)
        elif (k := self.draw.randrange(self.seen)) < TRAIN_ON:
            self.sample[k] = packed
        if self.seen >= self.train_at:
            self._train()
            self.train_at = RETRAIN_AT * self.seen

    def _train(self):
        trained = zstd.train_dictionary(DICTIONARY_BYTES, [unpack(p) for p in self.sample])
        connection = _database()
        with facts.writing(connection):
            connection.execute("INSERT OR IGNORE INTO dictionaries (id, trained_at, data) VALUES (?, ?, ?)",
                               (trained.dict_id(), facts.now(), trained.as_bytes()))
        self._newest = Packer(trained.as_bytes())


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

    def packer(self):
        """What packs a state for this store, wherever that is done (workers pack what they find)."""
        return _packer.newest() if self.connection else Packer()

    def append(self, state, key, packed=False):
        """packed: state was packed by packer() already, maybe by the one before today's."""
        if not packed:
            state = _packer.pack(state) if self.connection else self.packer().pack(state)
        elif self.connection:
            _packer.count(state)
        self.waiting[len(self.keys)] = state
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
