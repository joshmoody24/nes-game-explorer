"""ItemsInPlay: which changes outside a pickup take a byte off the item list."""
import numpy as np
import pytest

import explorers
import game
import hoard

ITEM = 200


def reported(monkeypatch, *values, freezes=False):
    """The item bytes a try reports when ITEM takes these values, a step each, then holds the last."""
    monkeypatch.setattr(explorers, "frozen", lambda emulator, state: freezes)
    items = explorers.ItemsInPlay(",".join(hoard.item_entries(ITEM)))
    held = list(values) + [values[-1]] * game.current().rise_steps
    memories = [np.where(np.arange(300) == ITEM, v, 0).astype(np.uint8) for v in held]
    for step, (before, now) in enumerate(zip(memories, memories[1:])):
        items.step(None, None, step, np.flatnonzero(before != now), before)
    return items.in_play


@pytest.mark.parametrize("held, later", [(2, 130), (1, 130), (130, 128)])  # Ridley's statue rising, Kraid's (his kill bit goes), a restart after it
def test_a_byte_holding_something_stays_an_item_through_a_later_change_outside_a_pickup(monkeypatch, held, later):
    assert reported(monkeypatch, held, later) == set()


def test_a_byte_first_set_outside_a_pickup_is_no_item(monkeypatch):
    assert reported(monkeypatch, 0, 16) == {ITEM}  # a pickup-and-door log's next entry, written by a door
    assert reported(monkeypatch, 0, 16, freezes=True) == set()  # a pickup
