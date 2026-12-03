"""
Places as views. A save is a fact (a game state, and the buttons and dead-reckoned camera position that reached it);
a place is a grouping the explorer uses for now, computed from those facts by a recipe. Recipes can change during a
run, or several can run side by side, without touching the saves.

A recipe is a function (facts) -> the places a save is filed under (several: one per grid level, say).
Facts come from a save: its memory (Emulator.view), the PPU scroll, and its camera position.
"""
from dataclasses import dataclass

SCREEN = 256  # px: a grid place's room (explorers.SCREEN)


@dataclass(frozen=True)
class Facts:
    memory: object  # Emulator.view of the state
    scroll: tuple  # PPU scroll (x 0-511, y 0-479)
    camera: tuple  # dead-reckoned camera position (explorers.moved)


@dataclass(frozen=True)
class Grid:
    """Every grid size at once: the player's world position (camera plus on-screen player bytes) in blocks of
    block << level px, each place starting with its room (the screen it's on)."""
    block: int
    levels: int
    player_bytes: tuple  # memory indices of the player's on-screen x and y
    x_scrolled: bool = False  # the x byte counts on the background, not the screen
    y_screen: bool = False

    def world(self, facts):
        on_screen = [int(facts.memory[b]) for b in self.player_bytes][:2]
        if self.x_scrolled:
            scrolled = [True, not self.y_screen]
            on_screen = [(v - s) % r if on else v for v, s, r, on in zip(on_screen, facts.scroll, (256, 240), scrolled)]
        return tuple(c + o for c, o in zip(facts.camera, on_screen + [0] * (2 - len(on_screen))))

    def __call__(self, facts):
        at = self.world(facts)
        room = ("room",) + tuple(p // SCREEN for p in at)
        return [room + (level,) + tuple(p // (self.block << level) for p in at) for level in range(self.levels)]
