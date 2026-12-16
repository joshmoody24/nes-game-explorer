"""How far a Metroid save got, for reports and graders; never shown to the explorer."""
from metroid.memory import ENERGY_TANKS, ITEMS, MAX_MISSILES, at, in_kraid_room, kraid_dead, kraid_hp, ridley_dead


def progress(memory):
    """How far along a save is, compared in this order (higher is further)."""
    return {"bosses": kraid_dead(memory) + ridley_dead(memory), "items": bin(int(memory[at(ITEMS)])).count("1"),
            "energy tanks": int(memory[at(ENERGY_TANKS)]), "missile capacity": int(memory[at(MAX_MISSILES)])}


def watch(memory):
    """Kraid's fight, for checks.kraid_race: his hit points and whether he is dead, in his room."""
    if not in_kraid_room(memory):
        return {}
    hp = kraid_hp(memory)
    return {"kraid dead": int(kraid_dead(memory))} | ({} if hp is None else {"kraid hp": hp})
