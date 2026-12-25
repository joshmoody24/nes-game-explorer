static piece_t const none [Nes_Cpu::page_size] = { };
static uint8_t const* prg;
Core_Calls const* calls;

static void open( Core_Calls const* core_calls, uint8_t const* p, long size )
{
	calls = core_calls;
	unsigned a = 1, b = 0;
	for ( long i = 0; i < size; i++ ) { a = (a + p [i]) % 65521; b = (b + a) % 65521; }
	prg = size == prg_size && (b << 16 | a) == prg_sum ? p : 0; // the cartridge these pieces were made from, or none
}

static piece_t const* of_page( int page, uint8_t const* code )
{
	if ( prg && ram_table && page >= 12 && page < 16 ) return ram_table + (page - 12) * Nes_Cpu::page_size;
	if ( !prg || page < 16 || page > 31 || code < prg || code >= prg + prg_size ) return none;
	long at = code - prg;
	if ( at % Nes_Cpu::page_size || at / Nes_Cpu::page_size % 4 != page % 4 ) return none;
	piece_t const* table = tables [page / 4 - 4] [at >> 13];
	return table ? table + (at & 0x1FFF) : none;
}

static void enter( piece_t p, Nes_Cpu* cpu, long clock, int sp, PIECE_ARGS )
{
	Nes_Cpu* const cpu_before = g_cpu; long const clock_before = g_clock, sp_before = g_sp; // the caller's, whatever they hold
	g_cpu = cpu; HAND_ON
	p( ARGS );
	g_cpu = cpu_before; g_clock = clock_before; g_sp = sp_before;
}

extern "C" __attribute__((visibility( "default" ))) Pieces const pieces_of_rom;
Pieces const pieces_of_rom = { open, of_page, enter };
