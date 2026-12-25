"""news.rs beside the same questions asked plainly in numpy."""
import importlib
from types import SimpleNamespace

import numpy as np
import pytest

import controls
import game
import news
import workers


class Plain:
    """What News says, worked out from every memory a worker ever saw."""

    def __init__(self):
        self.seen = []

    def begin(self, memory, marked):
        self.seen.append(memory)
        self.marked, self.steps, self.changed = marked, [], None

    def step(self, memory):
        before = self.changed
        self.changed = np.flatnonzero(memory != self.steps[-1]) if self.steps else None
        self.steps.append(memory)
        if self.changed is None:
            return 0, [], [], False, 255
        bits, highest = np.bitwise_or.reduce(self.seen), np.max(self.seen, 0)
        judged = range(len(memory)) if before is None else self.changed.tolist()
        rose = [b for b in judged if memory[b] > highest[b] or memory[b] & ~bits[b]]
        self.seen.append(memory)
        return (len(self.changed), self.changed.tolist(), rose, before is not None and np.array_equal(before, self.changed),
                sum(1 << k for k, bytes_ in enumerate(self.marked) if set(bytes_) & set(self.changed.tolist())))


def told(news_):
    return news_.count, news_.changed.tolist(), list(news_.rose), news_.repeats > 0, news_.touched


@pytest.mark.parametrize("pieces, size", [((slice(37, 37 + 2048), slice(3000, 3000 + 8192)), 12000), ((slice(0, 64), slice(0, 0)), 100), ((slice(5, 6), slice(6, 77)), 80)])
def test_every_step_is_told_as_a_plain_reading_tells_it(pieces, size):
    rng = np.random.default_rng(size)
    worker, plain = news.News(SimpleNamespace(layout=SimpleNamespace(memory=pieces, camera=slice(0, 3)), state_size=size)), Plain()
    memory_of = lambda state: np.concatenate([np.frombuffer(state, np.uint8)[piece] for piece in pieces])
    length = len(memory_of(bytes(size)))
    for try_ in range(12):
        state = rng.integers(0, 4, size, np.uint8)
        marked = [rng.choice(length, 3).tolist(), [0, length - 1], []]
        worker.begin(state.tobytes(), marked)
        plain.begin(memory_of(state.tobytes()), marked)
        assert np.array_equal(worker.memory, memory_of(state.tobytes()))
        clocks = rng.choice(size, 5 if try_ % 3 else 0)  # none: some of its steps change nothing
        for _ in range(25):
            state[clocks] += 1  # the same bytes again: a waiting game
            if rng.random() < 0.5:
                state[rng.choice(size, rng.integers(size // 10))] = rng.integers(0, 256 if rng.random() < 0.1 else 8)
            worker.step(state.tobytes())
            assert told(worker) == plain.step(memory_of(state.tobytes()))
            assert np.array_equal(worker.memory, memory_of(state.tobytes()))
            for mark in (1, 2, 4):
                assert worker.carrying(mark) == ([b for b in worker.changed.tolist() if b in marked[mark.bit_length() - 1]])


def test_a_real_games_steps_are_told_as_a_plain_reading_tells_them():
    emulator, rng = workers.emulator(), np.random.default_rng(0)
    worker, plain, start = news.News(emulator), Plain(), game.current().start_game(emulator)
    buttons = controls.actions(True)
    for _ in range(4):
        emulator.load(start)
        worker.begin(start, [[5], range(100, 200)])
        plain.begin(emulator.memory(start), [[5], range(100, 200)])
        for step in range(60):
            if step % 6 == 0:
                button = buttons[rng.integers(len(buttons) - 1)]
            emulator.run(button, controls.FRAMES_PER_STEP)
            start = emulator.save()
            worker.step(start)
            assert told(worker) == plain.step(emulator.memory(start))


def test_a_library_built_from_another_news_rs_is_refused(monkeypatch):
    monkeypatch.setattr(news.ctypes, "sizeof", lambda _: 1)
    with pytest.raises(RuntimeError, match="don't fit"):
        importlib.reload(news)
    monkeypatch.undo()
    importlib.reload(news)


def test_what_a_rule_reads_is_marked_and_stays_so_in_later_tries():
    worker = news.News(SimpleNamespace(layout=SimpleNamespace(memory=(slice(0, 50), slice(0, 0)), camera=slice(50, 53)), state_size=60))
    worker.begin(bytes(range(60)))
    noting = news.Noting(worker, 4)
    assert (noting[7], noting[-1], noting[3:5].tolist(), noting.take([9, 9, 11]).tolist()) == (7, 49, [3, 4], [9, 9, 11])
    assert noting.read == {7, 49, 3, 4, 9, 11}
    for byte, asked in ((8, False), (7, True), (49, True)):
        worker.begin(bytes(60), [(), (), noting.read])
        worker.step(bytes(60))
        worker.step(bytes(k == byte for k in range(60)))
        assert worker.changed.tolist() == [byte] and bool(worker.touched & 4) == asked
