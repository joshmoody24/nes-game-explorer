// A file of pieces that translates nothing: run() asks for a piece before each instruction, and this counts it and leaves it to the interpreter.
#include "Nes_Core.h"

enum { BANK = 0x2000, WINDOWS = 5, MOST_PRG = 1 << 20 }; // the windows at 8000, A000, C000, E000, and the cartridge's RAM at 6000
extern "C" __attribute__((visibility( "default" ))) uint32_t played [WINDOWS] [MOST_PRG], jumped [WINDOWS] [MOST_PRG]; // how often, and how often it didn't go on to the next
extern "C" __attribute__((visibility( "default" ))) uint8_t arrived [WINDOWS] [MOST_PRG]; // reached by a jump
uint32_t played [WINDOWS] [MOST_PRG], jumped [WINDOWS] [MOST_PRG];
uint8_t arrived [WINDOWS] [MOST_PRG];

static uint8_t const* prg;
static long prg_size;
static void never( PIECE_ARGS ) { }
static piece_t every [Nes_Cpu::page_size];

static int length( int op )
{
	int low = op & 0x1F;
	if ( op == 0x20 || low == 0x19 || low == 0x1B || (low & 0x0C) == 0x0C ) return 3;
	if ( op == 0 || op == 0x40 || op == 0x60 || low == 0x08 || low == 0x18 || low == 0x0A || low == 0x1A ) return 1;
	return 2;
}

static void open( Core_Calls const*, uint8_t const* p, long size )
{
	prg = p; prg_size = size;
	for ( piece_t& piece : every ) piece = never;
}

static piece_t const* of_page( int, uint8_t const* ) { return every; }

static void enter( piece_t, Nes_Cpu* cpu, long clock, int sp, PIECE_ARGS )
{
	static unsigned next = ~0u;
	static uint32_t* last_jumped = 0;
	unsigned const pc = cpu->left.pc;
	uint8_t const* code = cpu->code_map [pc >> Nes_Cpu::page_bits] + pc;
	bool const ram = pc >> 13 == 3;
	long const at = ram ? pc - 0x6000 : code - prg;
	if ( ram || (pc >= 0x8000 && at >= 0 && at < prg_size && at < MOST_PRG) )
	{
		int const window = ram ? 4 : (pc >> 13) - 4;
		played [window] [at]++;
		if ( pc != next )
		{
			arrived [window] [at] = 1;
			if ( last_jumped )
				++*last_jumped;
		}
		last_jumped = &jumped [window] [at];
		next = *code == 0x20 ? ~0u : pc + length( *code );
	}
	else { next = ~0u; last_jumped = 0; }
	cpu->clock_count = clock;
	cpu->left = { a, x, y, nz, c, sp, st, pc, false };
}

extern "C" __attribute__((visibility( "default" ))) Pieces const pieces_of_rom;
Pieces const pieces_of_rom = { open, of_page, enter };
