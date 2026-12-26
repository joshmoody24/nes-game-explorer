"""How far a Metroid save got, for reports and graders; never shown to the explorer."""
from metroid.memory import (AREA, CURRENT_MISSILES, ENEMY_HP, ENEMY_SLOTS, ENEMY_TYPE, ENEMY_Y, ENERGY_TANKS, ITEM_BITS, ITEMS, KRAID_STATUE, MAP_X, MAP_Y, MAX_MISSILES,
                            ROOM_X, ROOM_Y, SCROLL_DIRECTION, SCROLL_X, SCROLL_Y, at, in_kraid_room, kraid_dead, kraid_hp, ridley_dead)


def progress(memory):
    """How far along a save is, compared in this order (higher is further)."""
    return {"bosses": kraid_dead(memory) + ridley_dead(memory), "items": bin(int(memory[at(ITEMS)])).count("1"),
            "energy tanks": int(memory[at(ENERGY_TANKS)]), "missile capacity": int(memory[at(MAX_MISSILES)])}


# The game's own death flags: a bench once read Kraid's hit points dropping 94 to 0 in one try as a kill (Dec 19-20).
MILESTONES = {"kraid killed": kraid_dead, "ridley killed": ridley_dead}


# A hoard list's entries in the game's words.
NAMES = {"263": "energy (1 is ten, 16 a full tank)", str(at(CURRENT_MISSILES)): "missiles", f"{at(ENERGY_TANKS)}&255": "energy tanks",
         f"{at(MAX_MISSILES)}&255": "missile room"} | {f"{at(ITEMS)}&{bit}": name for bit, name in ITEM_BITS.items()}


WATCHED = (AREA, MAP_Y, MAP_X, SCROLL_DIRECTION, SCROLL_Y, SCROLL_X, ROOM_Y, ROOM_X, at(KRAID_STATUE),
           *(byte + 16 * k for k in range(ENEMY_SLOTS) for byte in (ENEMY_Y, ENEMY_TYPE, ENEMY_HP)))


def watch(memory):
    """Kraid's fight: his hit points and whether he is dead, in his room."""
    if not in_kraid_room(memory):
        return {}
    hp = kraid_hp(memory)
    return {"kraid dead": int(kraid_dead(memory))} | ({} if hp is None else {"kraid hp": hp})
