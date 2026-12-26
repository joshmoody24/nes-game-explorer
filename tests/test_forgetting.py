"""The forgetting rules: which live saves a budget keeps."""
import numpy as np

from go_explore import kept_within, productive


def test_pruning_keeps_everything_within_budget():
    places = [("scroll", 0, 0, x, 2) for x in range(6)]
    assert kept_within(places, 100, productive([0] * 6, [0] * 6)) == set(range(6))


def test_pruning_past_the_budget_drops_the_saves_tried_most_for_the_fewest_finds():
    spots = [("scroll", 0, 0, x, 2) for x in range(30)]
    children = [k % 3 for k in range(30)]
    kept = kept_within(spots, 20, productive([1] * 30, children))
    assert len(kept) == 20
    dropped = [k for k in range(30) if k not in kept]
    assert min(children[k] for k in kept) >= max(children[k] for k in dropped)


def test_pruning_drops_the_oldest_of_equally_productive_saves():
    spots = [("scroll", 0, 0, x, 2) for x in range(10)]  # oldest first, none tried: a run's fresh saves
    assert kept_within(spots, 4, productive([0] * 10, [0] * 10)) == {6, 7, 8, 9}


def test_the_cap_trims_at_the_try_a_count_after_every_try_would(monkeypatch):
    """Cap counts the live saves again only when enough were kept since to pass its limit: every trim lands on the same try."""
    from types import SimpleNamespace
    import go_explore
    from column import Column
    def trimmed_at(counts_always):
        rng, trims = np.random.default_rng(0), []
        archive = SimpleNamespace(places=[], active=Column(bool))
        def trim(archive, budget, bosses):
            trims.append(len(archive.places))
            live = np.flatnonzero(archive.active.view())
            archive.active.view()[live[:len(live) - budget]] = False
        monkeypatch.setattr(go_explore, "trim", trim)
        cap = go_explore.Cap(archive, SimpleNamespace(keep_saves=40))
        for _ in range(500):
            for _ in range(rng.integers(4)):
                archive.places.append(None)
                archive.active.append(True)
            live = np.flatnonzero(archive.active.view())
            archive.active.view()[live[rng.random(len(live)) < 0.02]] = False  # beaten
            if counts_always:
                cap.count()
            cap.hold()
        return trims
    assert trimmed_at(False) == trimmed_at(True) and len(trimmed_at(False)) > 10
