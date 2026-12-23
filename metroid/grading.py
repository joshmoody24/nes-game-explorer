"""How far a Metroid save got, for reports and graders; never shown to the explorer."""
from metroid.cases import BRINSTAR, spot
from metroid.memory import ENERGY_TANKS, ITEMS, MAX_MISSILES, at, in_kraid_room, kraid_dead, kraid_hp, ridley_dead


def progress(memory):
    """How far along a save is, compared in this order (higher is further)."""
    return {"bosses": kraid_dead(memory) + ridley_dead(memory), "items": bin(int(memory[at(ITEMS)])).count("1"),
            "energy tanks": int(memory[at(ENERGY_TANKS)]), "missile capacity": int(memory[at(MAX_MISSILES)])}


# The game's own death flags: a bench once read Kraid's hit points dropping 94 to 0 in one try as a kill (Dec 19-20).
MILESTONES = {"kraid killed": kraid_dead, "ridley killed": ridley_dead}


def watch(memory):
    """Kraid's fight: his hit points and whether he is dead, in his room."""
    if not in_kraid_room(memory):
        return {}
    hp = kraid_hp(memory)
    return {"kraid dead": int(kraid_dead(memory))} | ({} if hp is None else {"kraid hp": hp})


THREE_SECONDS = 180  # frames


def through_the_blocks(emulator):
    """Whether the state loaded in emulator is through the blocks across Brinstar's (14,6), Kraid dead: in row 13 or higher, and
    still there after 3 s without buttons, which this plays. Row 14 never counts, as the ledge under the blocks and the place a
    death restarts at both lie in it: a save that is through but falls back to row 14 is refused too."""
    def above():
        memory = emulator.memory()
        area, row, _ = spot(memory) or (None, None, None)
        return area == BRINSTAR and row <= 13 and kraid_dead(memory)

    if not above():
        return False
    emulator.run(0, THREE_SECONDS)
    return above()
