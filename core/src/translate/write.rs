//! Writes a cartridge's code as C++, in pieces (pieces.h's words). What was seen played only chooses what is translated: whatever isn't, the interpreter
//! plays. A piece follows the likelier way from an address jumped to.
#![forbid(unsafe_code)]
use std::collections::{BTreeMap, BTreeSet, HashSet};
use std::fmt::Write;

use crate::console::{Interpreted, RAM};

const MOST_STEPS: usize = 12; // instructions in a piece
const PIECES_A_FILE: usize = 200; // they are compiled side by side
/// Mappers switch banks of at least so much: within one, code that is there together stays together. Its windows are console.rs's.
const WINDOW: usize = 0x2000;
const RAM_PAGE: usize = 0x800; // RAM is compared a page at a time

const CLOCK: &[u8; 256] = b"\
7628335532224466352844662427447766283355422244663528446624274477662833553222346635284466242744776628335542225466352844662427447726263333222244443626444425255555\
262633332222444435254444242444442628335522224466352844662427447726283355222244663528446624274477";

fn length(op: u8) -> usize {
    match (op, op & 0x1F) {
        (0x20, _) | (_, 0x19 | 0x1B) => 3,
        (_, low) if low & 0x0C == 0x0C => 3,
        (0x00 | 0x40 | 0x60, _) | (_, 0x08 | 0x18 | 0x0A | 0x1A) => 1,
        _ => 2,
    }
}

/// The condition on which a branch is taken, and its opposite.
fn branch(op: u8) -> Option<(&'static str, &'static str)> {
    Some(match op {
        0x10 => ("PL", "MI"),
        0x30 => ("MI", "PL"),
        0x50 => ("VC", "VS"),
        0x70 => ("VS", "VC"),
        0x90 => ("CC", "CS"),
        0xB0 => ("CS", "CC"),
        0xD0 => ("NE", "EQ"),
        0xF0 => ("EQ", "NE"),
        _ => return None,
    })
}

/// What an instruction does, in C++; None: left to the interpreter.
fn step(op: u8, b: u8, h: u8) -> Option<String> {
    let w = format!("{:#x}", u16::from_le_bytes([b, h]));
    let plain = match op {
        0xEA => "",
        0x18 => "c = 0;",
        0x38 => "c = ~0;",
        0xB8 => "st &= ~0x40;",
        0xD8 => "st &= ~8;",
        0xF8 => "st |= 8;",
        0xAA => "a = nz = x = a;",
        0xA8 => "a = nz = y = a;",
        0x8A => "a = nz = x;",
        0x98 => "a = nz = y;",
        0x9A => "TXS",
        0xBA => "TSX",
        0x48 => "PUSH( a )",
        0x68 => "PLA",
        0x08 => "PHP",
        0xE8 => "INC_REG( x, 1 )",
        0xCA => "INC_REG( x, -1 )",
        0xC8 => "INC_REG( y, 1 )",
        0x88 => "INC_REG( y, -1 )",
        0x0A => "ASL_A",
        0x2A => "ROL_A",
        0x4A => "LSR_A",
        0x6A => "ROR_A",
        _ => return with_operand(op, b, h, &w),
    };
    Some(plain.into())
}

fn with_operand(op: u8, b: u8, h: u8, w: &str) -> Option<String> {
    let reads = ["ORA", "AND", "EOR", "ADC", "", "", "CMP", "SBC"][usize::from(op >> 5)];
    let changes = ["ASL_MEM", "ROL_MEM", "LSR_MEM", "ROR_MEM", "", "", "ADD_MEM( -1 )", "ADD_MEM( 1 )"][usize::from(op >> 5)];
    Some(match op {
        0xA9 => format!("LDA( {b} )"),
        0xA5 => format!("LDA( LOW( {b} ) )"),
        0xB5 => format!("AT_ZPX( {b} ) LDA( LOW( addr ) )"),
        0xAD => format!("LDA( rd_ppu( cpu, {w}, clock, told ) )"),
        0xBD => format!("LDA_INDEXED( {b} + x, 0x100 * {h} )"),
        0xB9 => format!("LDA_INDEXED( {b} + y, 0x100 * {h} )"),
        0xB1 => format!("LDA_INDEXED( LOW( {b} ) + y, 0x100 * LOW( uint8_t( {b} + 1 ) ) )"),
        0xA1 => format!("AT_INDX( {b} ) LDA( RD( addr ) )"),
        0xA2 => format!("LDX( {b} )"),
        0xA6 => format!("LDX( LOW( {b} ) )"),
        0xB6 => format!("AT_ZPY( {b} ) LDX( LOW( addr ) )"),
        0xAE => format!("LDX( RD( {w} ) )"),
        0xBE => format!("AT_INDEXED_READ( {w}, y ) LDX( RD( addr ) )"),
        0xA0 => format!("LDY( {b} )"),
        0xA4 => format!("LDY( LOW( {b} ) )"),
        0xB4 => format!("AT_ZPX( {b} ) LDY( LOW( addr ) )"),
        0xAC => format!("LDY( RD( {w} ) )"),
        0xBC => format!("AT_INDEXED_READ( {w}, x ) LDY( RD( addr ) )"),
        0x85 => format!("LOW( {b} ) = a;"),
        0x95 => format!("AT_ZPX( {b} ) LOW( addr ) = a;"),
        0x8D => format!("WR( {w}, a );"),
        0x9D => format!("AT_INDEXED_WRITE( {w}, x ) WR( addr, a );"),
        0x99 => format!("AT_INDEXED_WRITE( {w}, y ) WR( addr, a );"),
        0x91 => format!("AT_INDY_WRITE( {b} ) WR( addr, a );"),
        0x81 => format!("AT_INDX( {b} ) WR( addr, a );"),
        0x86 => format!("LOW( {b} ) = x;"),
        0x96 => format!("AT_ZPY( {b} ) LOW( addr ) = x;"),
        0x8E => format!("WR( {w}, x );"),
        0x84 => format!("LOW( {b} ) = y;"),
        0x94 => format!("AT_ZPX( {b} ) LOW( addr ) = y;"),
        0x8C => format!("WR( {w}, y );"),
        0xE0 => format!("CPX( {b} )"),
        0xE4 => format!("CPX( LOW( {b} ) )"),
        0xEC => format!("CPX( RD( {w} ) )"),
        0xC0 => format!("CPY( {b} )"),
        0xC4 => format!("CPY( LOW( {b} ) )"),
        0xCC => format!("CPY( RD( {w} ) )"),
        0x24 => format!("BIT( LOW( {b} ) )"),
        0x2C => format!("BIT( rd_ppu( cpu, {w}, clock, told ) )"),
        _ if !reads.is_empty() => match op & 0x1F {
            0x05 => format!("{reads}( LOW( {b} ) )"),
            0x09 => format!("{reads}( {b} )"),
            0x15 => format!("AT_ZPX( {b} ) {reads}( LOW( addr ) )"),
            0x0D => format!("{reads}( RD( {w} ) )"),
            0x19 => format!("AT_INDEXED_READ( {w}, y ) {reads}( RD( addr ) )"),
            0x1D => format!("AT_INDEXED_READ( {w}, x ) {reads}( RD( addr ) )"),
            0x01 => format!("AT_INDX( {b} ) {reads}( RD( addr ) )"),
            0x11 => format!("AT_INDY_READ( {b} ) {reads}( RD( addr ) )"),
            0x06 => format!("AT_ZP( {b} ) {changes}"),
            0x16 => format!("AT_ZPX( {b} ) {changes}"),
            0x0E => format!("AT_ABS( {w} ) {changes}"),
            0x1E => format!("AT_INDEXED_WRITE( {w}, x ) {changes}"),
            _ => return None,
        },
        _ => return None,
    })
}

/// Whether what it does can reach a device, and so move the next event or the memory map.
fn touches(code: &str) -> bool {
    ["RD(", "WR(", "rd_ppu", "_MEM", "INDEXED", "INDY", "INDX"].iter().any(|word| code.contains(word))
}

fn writes(code: &str) -> bool {
    code.contains("WR(") || code.contains("_MEM") && !code.contains("AT_ZP")
}

enum Line {
    Step { pc: usize, clock: usize, code: String, after: Option<usize> },
    Branch { pc: usize, when: &'static str, unless: &'static str, clock: usize, extra: usize, to: usize, after: usize, likely: bool, waits: bool },
    Goto(usize),
    Wait(usize),
    Return,
    Exit(usize),
}

impl Line {
    fn played(&self) -> Option<usize> {
        match self {
            Line::Step { pc, .. } | Line::Branch { pc, .. } => Some(*pc),
            _ => None,
        }
    }

    /// The longest it can take.
    fn clocks(&self) -> usize {
        match self {
            Line::Step { clock, code, .. } => clock + usize::from(code.contains("INDEXED") || code.contains("INDY")),
            Line::Branch { clock, extra, .. } => clock + extra,
            _ => 0,
        }
    }
}

/// Where code lies: its window, and its bank of the program.
type Bank = (usize, usize);

fn begins_at(window: usize) -> usize {
    if window == RAM { 0x6000 } else { 0x8000 + window * WINDOW }
}

struct Cartridge<'a> {
    /// The ROM's program, and the RAM's code as one bank more
    code: Vec<u8>,
    rom_size: usize,
    seen: &'a Interpreted,
}

impl Cartridge<'_> {
    fn played(&self, (window, bank): Bank, pc: usize) -> u32 {
        let at = bank * WINDOW + pc % WINDOW;
        let at = if window == RAM { at.checked_sub(self.rom_size) } else { Some(at).filter(|&at| at < self.rom_size) };
        at.and_then(|at| self.seen.times.get(&(window, at))).copied().unwrap_or(0)
    }

    /// Whether something jumped to it: the instruction before it, if that goes on to it, wasn't played just as often. Not only less often, for code that is new
    /// since a translation was counted since then alone.
    fn was_jumped_to(&self, bank: Bank, pc: usize) -> bool {
        let goes_on = |&size: &usize| {
            let op = self.code[bank.1 * WINDOW + (pc - size) % WINDOW];
            length(op) == size && !matches!(op, 0x4C | 0x6C | 0x20 | 0x60 | 0x40 | 0x00)
        };
        let went_on: u32 = (1..=3).filter(goes_on).map(|size| self.played(bank, pc - size)).sum();
        self.played(bank, pc) != went_on
    }

    /// By bank, the pieces that begin there. RAM first.
    fn pieces(&self) -> Vec<(Bank, BTreeMap<usize, Vec<Line>>)> {
        let mut starts: BTreeMap<(bool, Bank), Vec<usize>> = BTreeMap::new();
        for &(window, at) in self.seen.times.keys() {
            let at = if window == RAM { self.rom_size + at } else { at };
            let (bank, pc) = ((window, at / WINDOW), begins_at(window) + at % WINDOW);
            if self.was_jumped_to(bank, pc) {
                starts.entry((window != RAM, bank)).or_default().push(pc);
            }
        }
        let of_bank = |((_, bank), mut todo): ((bool, Bank), Vec<usize>)| {
            let (mut seen, mut pieces) = (HashSet::new(), BTreeMap::new());
            while let Some(pc) = todo.pop() {
                if seen.insert(pc) {
                    let (lines, more) = self.piece(bank, pc);
                    pieces.extend(lines.map(|lines| (pc, lines)));
                    todo.extend(more.into_iter().filter(|&pc| self.played(bank, pc) > 0));
                }
            }
            (bank, pieces)
        };
        starts.into_iter().map(of_bank).filter(|(_, pieces)| !pieces.is_empty()).collect()
    }

    /// The piece from start, unless the interpreter must play its first instruction, and the addresses it goes on to.
    fn piece(&self, bank: Bank, start: usize) -> (Option<Vec<Line>>, BTreeSet<usize>) {
        let together = if bank.0 == RAM { RAM_PAGE } else { WINDOW };
        let inside = |pc: usize| pc / together == start / together;
        let (mut lines, mut pc, mut seen, mut more) = (Vec::new(), start, HashSet::new(), BTreeSet::new());
        let mut goes_to = |to: usize| more.extend(inside(to).then_some(to));
        loop {
            if seen.contains(&pc) || seen.len() >= MOST_STEPS || !inside(pc) {
                goes_to(pc);
                lines.push(Line::Goto(pc));
                break;
            }
            let at = bank.1 * WINDOW + pc % WINDOW;
            let op = self.code[at];
            let (size, clock) = (length(op), usize::from(CLOCK[usize::from(op)] - b'0'));
            if !inside(pc + size - 1) {
                lines.push(Line::Exit(pc));
                break;
            }
            let operand = |k: usize| if size > k { self.code[at + k] } else { 0 };
            let (b, h) = (operand(1), operand(2));
            let word = usize::from(u16::from_le_bytes([b, h]));
            let after = pc + size;
            let step_of = |code: String, after| Line::Step { pc, clock, code, after };
            if let Some((when, unless)) = branch(op) {
                let offset = isize::from(b as i8);
                let to = after.wrapping_add_signed(offset) & 0xFFFF;
                let extra = usize::from((after & 0xFF).checked_add_signed(offset).is_none_or(|low| low > 0xFF));
                let waits = (-16..0).contains(&offset) && self.may_wait(bank, to, pc);
                let mostly_taken = self.played(bank, after) < self.played(bank, pc) / 2;
                let likely = mostly_taken && inside(to) && !waits && !(seen.contains(&to) || to == pc);
                goes_to(to);
                goes_to(after);
                lines.push(Line::Branch { pc, when, unless, clock, extra, to, after, likely, waits });
                seen.insert(pc);
                pc = if likely { to } else { after };
                continue;
            }
            seen.insert(pc);
            match op {
                0x4C => {
                    lines.push(step_of(String::new(), None));
                    if (word..=word + 16).contains(&(pc + 1)) && self.may_wait(bank, word, pc) {
                        lines.push(Line::Wait(word));
                        break;
                    }
                }
                0x20 => {
                    lines.push(step_of(format!("CALL( {:#x} )", pc + 2), None));
                    goes_to(pc + 3);
                }
                0x60 => {
                    lines.extend([step_of(String::new(), None), Line::Return]);
                    break;
                }
                _ => {
                    let Some(code) = step(op, b, h) else {
                        lines.push(Line::Exit(pc));
                        break;
                    };
                    lines.push(step_of(code, Some(after)));
                    pc = after;
                    continue;
                }
            }
            pc = word;
            if !inside(pc) {
                lines.push(Line::Goto(pc));
                break;
            }
        }
        ((!matches!(lines[0], Line::Exit(_))).then_some(lines), more)
    }

    /// Whether the code from first to last can be a wait for an interrupt or the picture chip (the core's Wait_Loop::pass knows these instructions).
    fn may_wait(&self, (_, bank): Bank, first: usize, last: usize) -> bool {
        let mut pc = first;
        while pc < last {
            let byte = |k: usize| self.code[bank * WINDOW + (pc + k) % WINDOW];
            let of_device = byte(0) == 0xAD && byte(2) >= 8 && [byte(1), byte(2)] != [0x02, 0x20];
            if of_device || !matches!(byte(0), 0xA9 | 0xA5 | 0xA6 | 0xA4 | 0xAD | 0x29 | 0xAA | 0xA8 | 0x8A | 0x98 | 0xC9 | 0xC5 | 0x4C | 0xF0 | 0xD0 | 0x10 | 0x30) {
                return false;
            }
            pc += length(byte(0));
        }
        true
    }

    /// In RAM: whether the bytes a piece was made from are no longer there.
    fn changed(&self, (_, bank): Bank, lines: &[Line]) -> String {
        let mut runs: Vec<(usize, usize)> = Vec::new();
        let code = |pc: usize| &self.code[bank * WINDOW + pc % WINDOW..];
        for pc in lines.iter().filter_map(Line::played).collect::<BTreeSet<_>>() {
            let end = pc + length(code(pc)[0]);
            match runs.last_mut() {
                Some((_, until)) if pc <= *until => *until = end.max(*until),
                _ => runs.push((pc, end)),
            }
        }
        let differs = |&(pc, end): &(usize, usize)| {
            let quoted: String = code(pc)[..end - pc].iter().map(|byte| format!("\\{byte:03o}")).collect();
            format!("memcmp( cpu->code_map [{}] + {pc:#x}, \"{quoted}\", {} )", pc >> 11, end - pc)
        };
        runs.iter().map(differs).collect::<Vec<_>>().join(" || ")
    }
}

/// One piece's function. BEGIN and AFTER are told the longest its instructions before the last can take, for the look at the clock.
fn function(name: &str, start: usize, lines: &[Line], link: impl Fn(usize) -> String, changed: Option<&str>) -> String {
    let last = lines.iter().rposition(|line| line.played().is_some()).expect("a piece has a step");
    let until_last = |k: usize| lines.iter().take(last).skip(k).map(Line::clocks).sum::<usize>();
    let mut out = format!("void {name}( PIECE_ARGS )\n{{ HANDED_ON\n\tBEGIN( {}, {start:#x} );\n\tint told = NOTHING;\n", until_last(0));
    let exit_if_changed = |pc: usize| changed.map_or(String::new(), |changed| format!("\tif ( {changed} ) EXIT( {pc:#x} );\n"));
    out += &exit_if_changed(start);
    for (k, line) in lines.iter().enumerate() {
        match line {
            Line::Step { clock, code, after, .. } => {
                writeln!(out, "\tclock += {clock}; {{ {code} }}").unwrap();
                if let Some(after) = after.filter(|_| touches(code)) {
                    writeln!(out, "\tAFTER( {}, {after:#x} )", until_last(k + 1)).unwrap();
                    if writes(code) {
                        out += &exit_if_changed(after);
                    }
                }
            }
            Line::Branch { when, unless, clock, extra, to, after, likely, waits, .. } => {
                let (when, other, next) = if *likely { (unless, String::new(), link(*after)) } else { (when, format!("clock += {extra}; "), link(*to)) };
                match (waits, likely) {
                    (true, _) => writeln!(out, "\tclock += {clock}; if ( IF_{when} ) {{ {other}WAIT( {to:#x} ); }} clock--;"),
                    (_, true) => writeln!(out, "\tclock += {clock}; if ( IF_{when} ) {{ clock--; {next} }} clock += {extra};"),
                    _ => writeln!(out, "\tclock += {clock}; if ( IF_{when} ) {{ {other}{next} }} clock--;"),
                }
                .unwrap();
            }
            Line::Goto(to) => writeln!(out, "\t{}", link(*to)).unwrap(),
            Line::Wait(to) => writeln!(out, "\tWAIT( {to:#x} );").unwrap(),
            Line::Return => out += "\tRETURN\n",
            Line::Exit(to) => writeln!(out, "\tEXIT( {to:#x} );").unwrap(),
        }
    }
    out + "}"
}

fn adler32(data: &[u8]) -> u32 {
    let (a, b) = data.iter().fold((1, 0), |(a, b), &byte| {
        let a = (a + u32::from(byte)) % 65521;
        (a, (b + a) % 65521)
    });
    b << 16 | a
}

/// The C++ files, as texts to compile and link into one library. The last one holds the tables.
pub fn sources(program: &[u8], seen: &Interpreted) -> Vec<String> {
    let cartridge = Cartridge { code: [program, &seen.ram].concat(), rom_size: program.len(), seen };
    let banks = cartridge.pieces();
    let words = include_str!("pieces.h");
    let name = |bank: Bank, pc: usize| format!("p{}_{pc:x}", bank.1);
    let table = |(window, bank): Bank| if window == RAM { "in_ram".into() } else { format!("t{window}_{bank}") };
    let mut files = Vec::new();
    let mut tables = vec![words.to_string()];
    for (bank, pieces) in &banks {
        let names: Vec<_> = pieces.keys().map(|&pc| name(*bank, pc)).collect();
        let declared = format!("piece_f {};", names.join(", "));
        let link = |to: usize| match to {
            _ if pieces.contains_key(&to) => format!("GOTO( {} );", name(*bank, to)),
            _ if to / WINDOW == begins_at(bank.0) / WINDOW => format!("EXIT( {to:#x} );"),
            _ => format!("JUMP( {to:#x} );"),
        };
        let functions: Vec<_> = pieces.iter().map(|(&pc, lines)| {
            let changed = (bank.0 == RAM).then(|| cartridge.changed(*bank, lines));
            function(&name(*bank, pc), pc, lines, link, changed.as_deref())
        }).collect();
        files.extend(functions.chunks(PIECES_A_FILE).map(|some| [words, &declared, &some.join("\n")].join("\n")));
        let first = begins_at(bank.0);
        let cells: Vec<_> = (first..first + WINDOW).map(|pc| if pieces.contains_key(&pc) { name(*bank, pc) } else { "0".into() }).collect();
        tables.push(format!("{declared}\nstatic piece_t const {} [{WINDOW}] = {{ {} }};", table(*bank), cells.join(",")));
    }
    let made = |bank: Bank| if banks.iter().any(|(one, _)| *one == bank) { table(bank) } else { "0".into() };
    let of_rom = program.len() / WINDOW;
    let rows: Vec<_> = (0..RAM).map(|window| format!("{{ {} }}", (0..of_rom).map(|bank| made((window, bank))).collect::<Vec<_>>().join(", "))).collect();
    tables.push(format!("static piece_t const* const ram_table = {};", made((RAM, of_rom))));
    tables.push(format!("static piece_t const* const tables [{RAM}] [{of_rom}] = {{ {} }};", rows.join(", ")));
    tables.push(format!("static long const prg_size = {}; static unsigned const prg_sum = {}u;", program.len(), adler32(program)));
    tables.push(include_str!("tables.h").into());
    files.push(tables.join("\n"));
    files
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The pieces that code gives, played from its beginning in a window's second bank, or in the cartridge's RAM, each instruction so often.
    fn pieces(window: usize, code: &[u8], played: &[(usize, u32)]) -> BTreeMap<usize, Vec<Line>> {
        let rom_size = 2 * WINDOW;
        let (at_first, counted_from) = if window == RAM { (rom_size, 0) } else { (WINDOW, WINDOW) };
        let mut all = vec![0; rom_size + WINDOW];
        all[at_first..][..code.len()].copy_from_slice(code);
        let seen = Interpreted { times: played.iter().map(|&(at, times)| ((window, counted_from + at), times)).collect(), ram: Vec::new() };
        let mut banks = Cartridge { rom_size, code: all, seen: &seen }.pieces();
        assert_eq!(banks.len(), 1);
        assert_eq!(banks[0].0, (window, at_first / WINDOW));
        banks.remove(0).1
    }

    const BRANCHED: [u8; 10] = [0xA5, 0x10, 0xD0, 0x03, 0xE8, 0xE8, 0x60, 0xC8, 0xC8, 0x60]; // LDA 10, BNE to 7, INX, INX, RTS, 7: INY, INY, RTS

    #[test]
    fn a_way_is_translated_once_it_was_taken() {
        let not_taken = [(0, 9), (2, 9), (4, 9), (5, 9), (6, 9)];
        let taken = [&not_taken[..], &[(7, 1), (8, 1), (9, 1)]].concat();
        for (window, first) in [(0, 0x8000), (RAM, 0x6000)] {
            assert_eq!(pieces(window, &BRANCHED, &not_taken).into_keys().collect::<Vec<_>>(), [first, first + 4]);
            assert_eq!(pieces(window, &BRANCHED, &taken).into_keys().collect::<Vec<_>>(), [first, first + 4, first + 7]);
        }
    }

    #[test]
    fn a_piece_follows_the_likelier_way() {
        for (taken, likely_way) in [(4, 0x8004), (6, 0x8007)] {
            let left = 10 - taken;
            let pieces = pieces(0, &BRANCHED, &[(0, 10), (2, 10), (4, left), (5, left), (6, left), (7, taken), (8, taken), (9, taken)]);
            assert_eq!(pieces[&0x8000][2].played(), Some(likely_way), "taken {taken} times of 10");
        }
    }

    #[test]
    fn an_instruction_that_is_jumped_to_begins_a_piece_and_one_only_gone_on_to_does_not() {
        let straight = [0xE8, 0xE8, 0xC8, 0xC8, 0x60];
        for (window, first) in [(0, 0x8000), (RAM, 0x6000)] {
            let begins = |third: u32| pieces(window, &straight, &[(0, 5), (1, 5), (2, third), (3, third), (4, third)]).into_keys().collect::<Vec<_>>();
            assert_eq!(begins(5), [first]);
            assert_eq!(begins(6), [first, first + 2]);
            assert_eq!(begins(4), [first, first + 2]);
        }
    }
}
