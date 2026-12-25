"""
Small random NES programs that wait for interrupts in every way shim/quicknes.patch might get wrong (tests/test_core.py):
loops it may skip, loops that look like them but write, read a device or change a register each pass, loops across a page's
end, and loops an interrupt leaves through; with NMIs, the sound chip's frame and sample (DMC) interrupts and a mapper's scanline
interrupts arriving in them. Not a game's code: nothing here depends on one.
And programs that never wait (roaming_rom), for what translated code might get wrong (tests/test_translated.py).
"""
import subprocess
import tempfile
from pathlib import Path

import numpy as np

CODE = 0xC000  # the last 16 KB, which every mapper used here keeps in place
FLAGS = 0x10  # zero page: 8 bytes the interrupts change
WORK = 0x20  # zero page: 8 bytes the program changes
TICKS, IRQS, PART = 0x18, 0x19, 0x1A  # picture interrupts so far, others, and the part of the program last sent to
PARTS = 256
BRANCHES = {"BEQ": 0xF0, "BNE": 0xD0, "BPL": 0x10, "BMI": 0x30, "BCC": 0x90, "BCS": 0xB0, "BVC": 0x50, "BVS": 0x70}
JMP, RTI, SEI, CLI = 0x4C, 0x40, 0x78, 0x58


def flag(rng):
    return FLAGS + int(rng.integers(8))


def harmless(rng):
    """An instruction a wait may hold: it reads RAM or registers and gives the same again."""
    f, value = flag(rng), int(rng.integers(4))
    return [[0xA5, f], [0xA6, f], [0xA4, f], [0xAD, f, 0], [0xAD, f, 2], [0xA9, value], [0x29, value], [0xAA], [0xA8], [0x8A], [0x98],
            [0xC9, value], [0xC5, f], [0x24, f], [0xE4, f], [0xEA]][rng.integers(16)]


def harmful(rng):
    """An instruction that makes a pass differ from the last: a write, a device read, a count, a rotation."""
    w = WORK + int(rng.integers(8))
    return [[0xE6, w], [0xC6, w], [0x85, w], [0x8D, w, 0], [0x8D, w, 0x60], [0xAD, 0x02, 0x20], [0x2C, 0x02, 0x20], [0xAD, 0x15, 0x40],
            [0xE8], [0xCA], [0xC8], [0x88], [0x69, 1], [0x4A], [0x2A], [0x48, 0x68], [0x38], [0x49, 1], [0x8D, 0x00, 0x40],
            [0x8D, 0x0F, 0x40]][rng.integers(20)]


def loop(rng, address):
    """A loop at address: a few instructions, then a branch or jump back; maybe a way out in the middle."""
    body = [harmless(rng) for _ in range(rng.integers(1, 6))]
    if rng.random() < 0.3:
        body.insert(rng.integers(len(body) + 1), harmful(rng))
    code = [byte for instruction in body for byte in instruction]
    branch = list(BRANCHES.values())[rng.integers(8)]
    if rng.random() < 0.5:
        return code + [branch, (-len(code) - 2) & 0xFF]
    return code + [branch, 3, JMP, address & 0xFF, address >> 8]


def bytes_changed(rng):
    """What an interrupt does to the flags the loops wait on."""
    f, g = flag(rng), flag(rng)
    return [[0xE6, f], [0xC6, f], [0xA5, TICKS, 0x29, int(rng.integers(1, 8)), 0x85, f], [0xA9, 0, 0x85, f], [0x46, f],
            [0xA5, f, 0x49, 0x81, 0x85, g], [0xEE, f, 2]][rng.integers(7)]


def interrupt(rng, count, before, then=()):
    """An interrupt's code: it changes flags and, mostly, puts the accumulator back."""
    body = [byte for _ in range(rng.integers(1, 4)) for byte in bytes_changed(rng)]
    work = [*before, 0xE6, count, *body, *then]
    return [0x48, *work, 0x68, RTI] if rng.random() < 0.7 else [0x48, *work, 0xE8, 0x68, 0xA5, TICKS, RTI]


def sent_on(table):
    """Every 4th picture interrupt returns to the program's next part: many of its waits never end by themselves. Runs with
    the accumulator pushed after the return address."""
    low, high = table, table + PARTS
    move = [0xE6, PART, 0xA4, PART, 0xBA, 0xB9, low & 0xFF, low >> 8, 0x9D, 0x03, 0x01, 0xB9, high & 0xFF, high >> 8, 0x9D, 0x04, 0x01]
    return [0xA5, TICKS, 0x29, 3, 0xD0, len(move), *move]


def rom(seed):
    """An NES ROM file's bytes."""
    rng = np.random.default_rng(seed)
    scanline_mapper = bool(rng.random() < 0.4)  # MMC3
    code = []
    put = code.extend
    put([SEI, 0xD8, 0xA2, 0xFF, 0x9A])
    store = lambda address, value: put([0xA9, int(value), 0x8D, address & 0xFF, address >> 8])
    for k in range(8):
        store(FLAGS + k, rng.integers(4)); store(0x200 + FLAGS + k, rng.integers(4)); store(WORK + k, 0)
    store(TICKS, 0); store(IRQS, 0); store(PART, 0)
    for register in range(0x4000, 0x4014):
        store(register, rng.integers(256))
    dmc = rng.choice([0x80, 0x40, 0x00])  # sample ends raise an interrupt; the sample loops; neither
    store(0x4010, dmc | rng.integers(16)); store(0x4012, rng.integers(256)); store(0x4013, rng.integers(16))
    store(0x4015, 0x1F if rng.random() < 0.7 else 0x0F)
    store(0x4017, rng.choice([0x00, 0x40, 0x80]))  # the sound chip's frame interrupt: on, off, off
    if scanline_mapper:
        store(0xC000, rng.integers(1, 60)); store(0xC001, 0); store(0xE001, 0)
    for k in range(4):  # sprite zero somewhere on screen
        store(0x0300 + k, rng.integers(20, 200))
    put([0x2C, 0x02, 0x20, 0x10, 0xFB])  # wait for the picture chip
    store(0x2000, 0x80)
    store(0x2001, rng.choice([0x00, 0x1E]))
    if rng.random() < 0.8:
        put([CLI])
    main = CODE + len(code)
    parts = []
    for _ in range(PARTS):
        parts.append(CODE + len(code))
        put([0xEA] * int(rng.integers(0, 4)))
        put(harmful(rng) if rng.random() < 0.3 else harmless(rng))
        put(loop(rng, CODE + len(code)))
    put([JMP, main & 0xFF, main >> 8])
    table = CODE + len(code)
    put([part & 0xFF for part in parts] + [part >> 8 for part in parts])
    nmi = CODE + len(code)
    put(interrupt(rng, TICKS, [0xA9, 3, 0x8D, 0x14, 0x40] if rng.random() < 0.5 else [], sent_on(table)))  # with a sprite copy, or not
    irq = CODE + len(code)
    quiet = [0xAD, 0x15, 0x40, 0xA9, 0x1F, 0x8D, 0x15, 0x40]  # the sound chip's interrupts answered, the sample started again
    if scanline_mapper:
        quiet += [0x8D, 0x00, 0xE0, 0x8D, 0x01, 0xE0]
    put(interrupt(rng, IRQS, quiet))
    assert len(code) < 0x3F00
    bank = np.zeros(0x4000, np.uint8)
    bank[:len(code)] = code
    bank[-6:] = [nmi & 0xFF, nmi >> 8, CODE & 0xFF, CODE >> 8, irq & 0xFF, irq >> 8]
    mapper = 0x40 if scanline_mapper else 0
    pictures = rng.integers(0, 256, 0x2000, dtype=np.uint8).tobytes()
    return b"NES\x1a" + bytes([2, 1, mapper, 0]) + bytes(8) + bytes(0x4000) + bank.tobytes() + pictures


ROUTINES, IN_RAM = 6, 0x6100  # routines in each 8 KB of the program, and as many copied to the cartridge's RAM
IN_ROM, TO_WRITE = 0x32, 0x30  # pointers: only to memory that is there, for what the rest reads as the stock core doesn't know from one play to the next


def busy(rng):
    """An instruction that counts: in the zero page's work bytes, or reading over a page's end or not, as X and Y (0-255) have it."""
    w, high = WORK + int(rng.integers(8)), int(rng.integers(0x80, 0xFF))
    low, value = int(rng.integers(256)), int(rng.integers(256))
    return [[0xE6, w], [0xC6, w], [0x65, w], [0xE5, w], [0x85, w], [0xE8], [0xCA], [0xC8], [0x88], [0xAA], [0xA8], [0x69, value], [0x49, value], [0x0A], [0x6A],
            [0xBD, low, high], [0xB9, low, high], [0x7D, low, high], [0x59, low, high], [0xBE, low, high], [0xB1, IN_ROM], [0x71, IN_ROM], [0x5D, low, 0x05],
            [0x9D, low, 0x03], [0xFE, low, 0x03], [0x91, TO_WRITE], [0x48, 0x68], [0x08, 0x28], [0x2C, 0x02, 0x20], [0xAD, 0x15, 0x40], [0xA6, w], [0xA4, w]][rng.integers(32)]


def routine(rng, address, others):
    """Busy instructions with branches forward over some of them, up to the farthest a branch reaches, and maybe a call of one of the others."""
    code = []
    for _ in range(rng.integers(2, 5)):
        skipped = [byte for _ in range(rng.integers(1, 5)) for byte in busy(rng)]
        if rng.random() < 0.3:
            skipped += [0xEA] * (127 - len(skipped))
        code += busy(rng) + [list(BRANCHES.values())[rng.integers(8)], len(skipped), *skipped]
    if address < 0x8000:  # it changes its own next instruction
        there = address + len(code) + 6
        code += [0xA5, WORK, 0x8D, there & 0xFF, there >> 8, 0x69, 0]
    if others and rng.random() < 0.5:
        other = others[rng.integers(len(others))]
        code += [0x20, other & 0xFF, other >> 8]
    return code + [0x60]


def roaming_rom(seed):
    """An NES ROM file's bytes: calls routines in all of its 32 KB and in the cartridge's RAM for ever, while interrupts come."""
    rng = np.random.default_rng(seed)
    program, called = np.zeros(0x8000, np.uint8), []
    copied = []
    for _ in range(ROUTINES):
        called.append(IN_RAM + len(copied))
        copied += routine(rng, called[-1], called[:-1])
    for bank in range(0x8000, 0x10000, 0x2000):
        at = bank + 0x20 + int(rng.integers(0x100))
        for _ in range(ROUTINES):
            code = routine(rng, at, called)
            program[at - 0x8000:at - 0x8000 + len(code)] = code
            called.append(at)
            at += len(code) + int(rng.integers(0x40))
    rng.shuffle(called)
    pages = -(-len(copied) // 256)
    image, start = 0x9800, 0xF000  # the copy's original, and where the program begins
    program[image - 0x8000:image - 0x8000 + len(copied)] = copied
    main = [SEI, 0xD8, 0xA2, 0xFF, 0x9A, 0xA0, 0]
    for k in range(pages):
        main += [0xB9, 0, (image >> 8) + k, 0x99, 0, (IN_RAM >> 8) + k, 0xC8, 0xD0, 0xF7]
    for address, value in [(TO_WRITE, 0), (TO_WRITE + 1, 4), (IN_ROM, 0x90), (IN_ROM + 1, 0x88), (TICKS, 0), (IRQS, 0), (0x4015, 0x0F), (0x4017, 0), (0x2000, 0x80), (0x2001, 0x1E)]:
        main += [0xA9, value, 0x8D, address & 0xFF, address >> 8]
    main += [CLI]
    again = start + len(main)
    main += [byte for address in called for byte in (0x20, address & 0xFF, address >> 8)] + [JMP, again & 0xFF, again >> 8]
    nmi = start + len(main)
    main += [0xE6, TICKS, RTI]
    irq = start + len(main)
    main += [0x48, 0xE6, IRQS, 0xAD, 0x15, 0x40, 0x68, RTI]
    program[start - 0x8000:start - 0x8000 + len(main)] = main
    program[-6:] = [nmi & 0xFF, nmi >> 8, start & 0xFF, start >> 8, irq & 0xFF, irq >> 8]
    return b"NES\x1a" + bytes([2, 1, 0, 0]) + bytes(8) + program.tobytes() + rng.integers(0, 256, 0x2000, dtype=np.uint8).tobytes()


def corners_rom():
    """An NES ROM file's bytes: corners.s, in the flake's shell."""
    here = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(["ca65", here / "corners.s", "-o", "corners.o"], cwd=folder, check=True)
        subprocess.run(["ld65", "-C", here / "corners.cfg", "corners.o", "-o", "corners.nes"], cwd=folder, check=True)
        return Path(folder, "corners.nes").read_bytes()


def held_writes_rom():
    """An NES ROM file's bytes: a cartridge (mapper 246) with RAM that takes what is written at $6000-$6007 for itself, written to for ever."""
    program, start = np.zeros(0x8000, np.uint8), 0xE000
    code = [SEI, 0xD8, 0xA2, 0xFF, 0x9A, 0xE6, WORK, 0xA5, WORK, 0x8D, 0x04, 0x60, 0x8D, 0x00, 0x68, 0xE6, TICKS, JMP, 0x05, 0xE0]
    program[start - 0x8000:start - 0x8000 + len(code)], program[-6:] = code, [0x05, 0xE0, 0x00, 0xE0, 0x05, 0xE0]
    return b"NES\x1a" + bytes([2, 1, 0x60, 0xF0]) + bytes(8) + program.tobytes() + bytes(0x2000)
