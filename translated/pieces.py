"""
Writes a cartridge's code as C++, in pieces (pieces.h's words). The profile says which addresses were played, how often, and which way
branches went. It only chooses what is translated: whatever isn't, the interpreter plays. A piece follows the likelier way from an
address that was jumped to.
"""
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MOST_STEPS = 12  # instructions in a piece
PIECES_A_FILE = 200  # they are compiled side by side
HERE = Path(__file__).parent
WINDOW = 0x2000  # mappers switch banks of at least so much: within one, code that is there together stays together
CLOCK = [int(d) for row in """
7628335532224466 3528446624274477 6628335542224466 3528446624274477 6628335532223466 3528446624274477 6628335542225466 3528446624274477
2626333322224444 3626444425255555 2626333322224444 3525444424244444 2628335522224466 3528446624274477 2628335522224466 3528446624274477
""".split() for d in row]


def length(op):
    low = op & 0x1F
    if op == 0x20 or low in (0x19, 0x1B) or low & 0x0C == 0x0C: return 3
    if op in (0x00, 0x40, 0x60) or low in (0x08, 0x18, 0x0A, 0x1A): return 1
    return 2

READS = {0x05: "ORA", 0x25: "AND", 0x45: "EOR", 0x65: "ADC", 0xC5: "CMP", 0xE5: "SBC"}
BRANCHES = {0x10: "PL", 0x30: "MI", 0x50: "VC", 0x70: "VS", 0x90: "CC", 0xB0: "CS", 0xD0: "NE", 0xF0: "EQ"}
FLIP = {"PL": "MI", "MI": "PL", "VC": "VS", "VS": "VC", "CC": "CS", "CS": "CC", "NE": "EQ", "EQ": "NE"}
MAY_WAIT = {0xA9, 0xA5, 0xA6, 0xA4, 0xAD, 0x29, 0xAA, 0xA8, 0x8A, 0x98, 0xC9, 0xC5, 0x4C, 0xF0, 0xD0, 0x10, 0x30}  # Wait_Loop::pass


def steps():
    """{opcode: its C++, with {b} its operand byte and {w} its operand word}"""
    s = {0xEA: "", 0x18: "c = 0;", 0x38: "c = ~0;", 0xB8: "st &= ~0x40;", 0xD8: "st &= ~8;", 0xF8: "st |= 8;",
         0xAA: "a = nz = x = a;", 0xA8: "a = nz = y = a;", 0x8A: "a = nz = x;", 0x98: "a = nz = y;", 0x9A: "TXS", 0xBA: "TSX",
         0x48: "PUSH( a )", 0x68: "PLA", 0x08: "PHP", 0xE8: "INC_REG( x, 1 )", 0xCA: "INC_REG( x, -1 )", 0xC8: "INC_REG( y, 1 )", 0x88: "INC_REG( y, -1 )",
         0x0A: "ASL_A", 0x2A: "ROL_A", 0x4A: "LSR_A", 0x6A: "ROR_A"}
    for op, name in READS.items():
        s |= {op: f"{name}( LOW( {{b}} ) )", op + 4: f"{name}( {{b}} )", op + 0x10: f"AT_ZPX( {{b}} ) {name}( LOW( addr ) )", op + 8: f"{name}( RD( {{w}} ) )",
              op + 0x14: f"AT_INDEXED_READ( {{w}}, y ) {name}( RD( addr ) )", op + 0x18: f"AT_INDEXED_READ( {{w}}, x ) {name}( RD( addr ) )",
              op - 4: f"AT_INDX( {{b}} ) {name}( RD( addr ) )", op + 0xC: f"AT_INDY_READ( {{b}} ) {name}( RD( addr ) )"}
    s |= {0xA9: "LDA( {b} )", 0xA5: "LDA( LOW( {b} ) )", 0xB5: "AT_ZPX( {b} ) LDA( LOW( addr ) )", 0xAD: "LDA( rd_ppu( cpu, {w}, clock, told ) )",
          0xBD: "LDA_INDEXED( {l} + x, 0x100 * {h} )", 0xB9: "LDA_INDEXED( {l} + y, 0x100 * {h} )", 0xB1: "LDA_INDEXED( LOW( {b} ) + y, 0x100 * LOW( uint8_t( {b} + 1 ) ) )",
          0xA1: "AT_INDX( {b} ) LDA( RD( addr ) )",
          0xA2: "LDX( {b} )", 0xA6: "LDX( LOW( {b} ) )", 0xB6: "AT_ZPY( {b} ) LDX( LOW( addr ) )", 0xAE: "LDX( RD( {w} ) )", 0xBE: "AT_INDEXED_READ( {w}, y ) LDX( RD( addr ) )",
          0xA0: "LDY( {b} )", 0xA4: "LDY( LOW( {b} ) )", 0xB4: "AT_ZPX( {b} ) LDY( LOW( addr ) )", 0xAC: "LDY( RD( {w} ) )", 0xBC: "AT_INDEXED_READ( {w}, x ) LDY( RD( addr ) )",
          0x85: "LOW( {b} ) = a;", 0x95: "AT_ZPX( {b} ) LOW( addr ) = a;", 0x8D: "WR( {w}, a );", 0x9D: "AT_INDEXED_WRITE( {w}, x ) WR( addr, a );",
          0x99: "AT_INDEXED_WRITE( {w}, y ) WR( addr, a );", 0x91: "AT_INDY_WRITE( {b} ) WR( addr, a );", 0x81: "AT_INDX( {b} ) WR( addr, a );",
          0x86: "LOW( {b} ) = x;", 0x96: "AT_ZPY( {b} ) LOW( addr ) = x;", 0x8E: "WR( {w}, x );", 0x84: "LOW( {b} ) = y;", 0x94: "AT_ZPX( {b} ) LOW( addr ) = y;", 0x8C: "WR( {w}, y );",
          0xE0: "CPX( {b} )", 0xE4: "CPX( LOW( {b} ) )", 0xEC: "CPX( RD( {w} ) )", 0xC0: "CPY( {b} )", 0xC4: "CPY( LOW( {b} ) )", 0xCC: "CPY( RD( {w} ) )",
          0x24: "BIT( LOW( {b} ) )", 0x2C: "BIT( rd_ppu( cpu, {w}, clock, told ) )"}
    for op, name in {0x06: "ASL_MEM", 0x26: "ROL_MEM", 0x46: "LSR_MEM", 0x66: "ROR_MEM", 0xE6: "ADD_MEM( 1 )", 0xC6: "ADD_MEM( -1 )"}.items():
        s |= {op: f"AT_ZP( {{b}} ) {name}", op + 0x10: f"AT_ZPX( {{b}} ) {name}", op + 8: f"AT_ABS( {{w}} ) {name}", op + 0x18: f"AT_INDEXED_WRITE( {{w}}, x ) {name}"}
    return s


STEPS = steps()
TOUCHES = lambda code: any(word in code for word in ("RD(", "WR(", "rd_ppu", "_MEM", "INDEXED", "INDY", "INDX"))


@dataclass
class Profile:
    """What was played, by window (the 8 KB at 8000, A000, C000, E000, and the cartridge's RAM at 6000) and place in the ROM (profile.cpp)."""
    played: np.ndarray  # how often
    jumped: np.ndarray  # how often it didn't go on to the next instruction
    arrived: np.ndarray  # whether a jump led there
    ram: bytes  # the cartridge's RAM: some games copy code there


class Cartridge:
    def __init__(self, prg, profile):
        """prg: the ROM's program. The RAM's code becomes one bank more, in window -1."""
        self.rom_size, self.prg = len(prg), prg + profile.ram
        in_bank = lambda rows: np.concatenate([np.pad(rows[:4, :len(prg)], ((0, 0), (0, WINDOW))), np.pad(rows[4:, :WINDOW], ((0, 0), (len(prg), 0)))])
        self.played, self.jumped, self.arrived = map(in_bank, (profile.played, profile.jumped, profile.arrived))

    def places(self):
        """(window, bank) -> {pc: C++ of the piece that begins there}"""
        starts = {}
        for w in range(-1, 4):
            for off in np.flatnonzero(self.arrived[w][:len(self.prg)]):
                starts.setdefault((w, int(off) // WINDOW), set()).add(0x8000 + w * WINDOW + int(off) % WINDOW)
        found = {}
        for key, todo in starts.items():
            pieces, todo = {}, set(todo)
            while todo:
                pc = todo.pop()
                pieces[pc], more = self.piece(key, pc)
                todo |= {p for p in more if p not in pieces and self.times(key, p)}
            found[key] = {pc: body for pc, body in pieces.items() if body}
        return found

    def times(self, key, pc):
        return int(self.played[key[0]][key[1] * WINDOW + pc % WINDOW])

    def piece(self, key, start):
        """The steps from start, as (kind, ...) tuples for text(), and the addresses it goes on to."""
        together = 0x800 if key[0] < 0 else WINDOW  # RAM is compared a page at a time
        inside = lambda pc: pc // together == start // together
        lines, pc, seen, more = [], start, set(), set()
        def goes_to(to):
            if inside(to): more.add(to)
            return to
        while True:
            at = key[1] * WINDOW + pc % WINDOW
            op = self.prg[at]
            size = length(op)
            if pc in seen or len(seen) >= MOST_STEPS or not inside(pc):
                lines.append(("goto", goes_to(pc))); break
            if not inside(pc + size - 1) or not (op in STEPS or op in BRANCHES or op in (0x4C, 0x20, 0x60, 0x6C)):
                lines.append(("exit", pc)); break
            seen.add(pc)
            b = self.prg[at + 1] if size > 1 else 0
            w = b + 0x100 * self.prg[at + 2] if size > 2 else 0
            after = pc + size
            clock = CLOCK[op]
            if op in BRANCHES:
                after, offset = pc + 2, b - 256 * (b > 127)
                to = (after + offset) & 0xFFFF
                extra = ((after & 0xFF) + offset >> 8) & 1
                waits = -16 <= offset < 0 and self.may_wait(key, to, pc)
                likely = 2 * int(self.jumped[key[0]][at]) > self.times(key, pc) and inside(to) and not waits and to not in seen
                lines.append(("branch", pc, BRANCHES[op], clock, extra, goes_to(to), goes_to(after), likely, waits))
                pc = to if likely else after
            elif op == 0x4C:
                waits = 0 <= pc + 1 - w <= 16 and self.may_wait(key, w, pc)
                lines.append(("step", pc, clock, ""))
                if waits: lines.append(("wait", w)); break
                pc = w
                if not inside(pc): lines.append(("goto", pc)); break
            elif op == 0x20:
                lines.append(("step", pc, clock, f"CALL( {pc + 2:#x} )"))
                goes_to(pc + 3)
                pc = w
                if not inside(pc): lines.append(("goto", pc)); break
            elif op == 0x60:
                lines += [("step", pc, clock, ""), ("return",)]; break
            elif op == 0x6C:
                lines.append(("exit", pc)); break
            else:
                lines.append(("step", pc, clock, STEPS[op].format(b=b, w=hex(w), l=b, h=self.prg[at + 2] if size > 2 else 0), after))
                pc = after
        return (None if lines[0][0] == "exit" else lines), more

    def may_wait(self, key, first, last):
        pc = first
        while pc < last:
            op, _, high = (self.prg[key[1] * WINDOW + (pc + k) % WINDOW] for k in range(3))
            if op not in MAY_WAIT or op == 0xAD and high >= 8: return False  # a device's
            pc += length(op)
        return True


def same(prg, bank, lines):
    """In RAM: whether the bytes a piece was made from are still there."""
    runs = []
    for pc in sorted(line[1] for line in lines if line[0] in ("step", "branch")):
        size = length(prg[bank * WINDOW + pc % WINDOW])
        if runs and pc <= sum(runs[-1]): runs[-1][1] = max(runs[-1][1], pc + size - runs[-1][0])
        else: runs.append([pc, size])
    quoted = lambda pc, size: "".join(f"\\{b:03o}" for b in prg[bank * WINDOW + pc % WINDOW:][:size])
    return " || ".join(f'memcmp( cpu->code_map [{pc >> 11}] + {pc:#x}, "{quoted(pc, size)}", {size} )' for pc, size in runs)


def text(name, start, lines, link, changed=None):
    """One piece's function. most: the longest its instructions before the last can take, for the look at the clock."""
    clocks = [line[3] + line[4] if line[0] == "branch" else line[2] + ("INDEXED" in line[3] or "INDY" in line[3]) if line[0] == "step" else 0 for line in lines]
    kinds = [k for k, line in enumerate(lines) if line[0] in ("step", "branch")]
    until_last = lambda k: sum(clocks[k:kinds[-1]])
    out = [f"void {name}( PIECE_ARGS )", "{ HANDED_ON", f"\tBEGIN( {until_last(0)}, {start:#x} );", "\tint told = NOTHING;"] + ([f"\tif ( {changed} ) EXIT( {start:#x} );"] if changed else [])
    for k, line in enumerate(lines):
        if line[0] == "step":
            _, pc, clock, code, *after = line
            out.append(f"\tclock += {clock}; {{ {code} }}")
            if TOUCHES(code):
                last = k == kinds[-1]
                out.append(f"\tAFTER( {0 if last else until_last(k + 1)}, {after[0]:#x} )")
                if changed and ("WR(" in code or "_MEM" in code and "AT_ZP" not in code): out.append(f"\tif ( {changed} ) EXIT( {after[0]:#x} );")
        elif line[0] == "branch":
            _, pc, when, clock, extra, to, after, likely, waits = line
            if waits: out.append(f"\tclock += {clock}; if ( IF_{when} ) {{ clock += {extra}; WAIT( {to:#x} ); }} clock--;")
            elif likely: out.append(f"\tclock += {clock}; if ( IF_{FLIP[when]} ) {{ clock--; {link(after)} }} clock += {extra};")
            else: out.append(f"\tclock += {clock}; if ( IF_{when} ) {{ clock += {extra}; {link(to)} }} clock--;")
        elif line[0] == "goto": out.append(f"\t{link(line[1])}")
        elif line[0] == "wait": out.append(f"\tWAIT( {line[1]:#x} );")
        elif line[0] == "return": out.append("\tRETURN")
        elif line[0] == "exit": out.append(f"\tEXIT( {line[1]:#x} );")
    return "\n".join(out + ["}"])


def sources(prg, profile):
    """The C++ files, as texts to compile and link into one library. Its last file holds the tables."""
    cartridge = Cartridge(prg, profile)
    places = {key: pieces for key, pieces in cartridge.places().items() if pieces}
    words = (HERE / "pieces.h").read_text()
    name = lambda key, pc: f"p{key[1]}_{pc:x}"
    declared = {key: f"piece_f {', '.join(name(key, pc) for pc in pieces)};" for key, pieces in places.items()}
    files = []
    for key, pieces in places.items():
        def link(to):
            if to in pieces: return f"GOTO( {name(key, to)} );"
            if to // WINDOW == key[0] + 4: return f"EXIT( {to:#x} );"
            return f"JUMP( {to:#x} );"
        written = [text(name(key, pc), pc, lines, link, same(cartridge.prg, key[1], lines) if key[0] < 0 else None) for pc, lines in sorted(pieces.items())]
        files += ["\n".join([words, declared[key], *written[k:k + PIECES_A_FILE]]) for k in range(0, len(written), PIECES_A_FILE)]
    tables = [words, *declared.values()]
    for key, pieces in places.items():
        first = (key[0] + 4) * WINDOW
        tables.append(f"static piece_t const {table(key)} [{WINDOW}] = {{ {','.join(name(key, pc) if pc in pieces else '0' for pc in range(first, first + WINDOW))} }};")
    ram = next((table(key) for key in places if key[0] < 0), "0")
    banks = [[table((w, b)) if (w, b) in places else "0" for b in range(len(prg) // WINDOW)] for w in range(4)]
    tables.append(f"static piece_t const* const ram_table = {ram};\nstatic piece_t const* const tables [4] [{len(prg) // WINDOW}] = {{ {', '.join('{ ' + ', '.join(row) + ' }' for row in banks)} }};\n"
                  f"static long const prg_size = {len(prg)}; static unsigned const prg_sum = {zlib.adler32(prg)}u;")
    return files + ["\n".join([*tables, (HERE / "tables.h").read_text()])]


def table(key):
    return "in_ram" if key[0] < 0 else f"t{key[0]}_{key[1]}"
