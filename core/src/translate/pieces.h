// What translated pieces are made of (translate.rs writes them). Each step does exactly what Nes_Cpu::run does for its instruction.
#include "Nes_Core.h"
#include <string.h>
#define NEVER __builtin_expect
#pragma GCC visibility push(hidden)
// The registers the pieces hand on: six as arguments, the others in registers no called function changes.
register Nes_Cpu* g_cpu asm( "rbx" );
register long g_clock asm( "r12" );
register long g_sp asm( "r13" );
#define ARGS a, x, y, nz, c, st
#define HANDED_ON Nes_Cpu* const cpu = g_cpu; long clock = g_clock; int sp = g_sp;
#define HAND_ON g_clock = clock; g_sp = sp;
#define OUT __attribute__((noinline, cold))
#define IN static inline __attribute__((always_inline))
#define LOW(i) cpu->low_mem [i]
typedef void piece_f( PIECE_ARGS );
extern Core_Calls const* calls;
enum { NOTHING, LOOK_AT_CLOCK, LEAVE }; // what an access asks for before the next instruction
IN Nes_Core& core( Nes_Cpu* cpu ) { return (Nes_Core&) *cpu; }

#define EXIT( to ) do { cpu->left.pc = (to); cpu->left.near_event = false; HAND_ON [[gnu::musttail]] return leave_( ARGS ); } while ( 0 )
#define NEAR( to ) do { cpu->left.pc = (to); cpu->left.near_event = true; HAND_ON [[gnu::musttail]] return leave_( ARGS ); } while ( 0 )
#define GOTO( next ) do { HAND_ON [[gnu::musttail]] return next( ARGS ); } while ( 0 )
static OUT void leave_( PIECE_ARGS )
{
	HANDED_ON
	cpu->clock_count = clock;
	cpu->left.a = a; cpu->left.x = x; cpu->left.y = y; cpu->left.nz = nz; cpu->left.c = c; cpu->left.sp = sp; cpu->left.st = st;
}
#define JUMP( where ) do { unsigned to = (where); piece_t p = cpu->piece_map [to >> 11] [to]; if ( NEVER( !p, 0 ) ) EXIT( to ); HAND_ON [[gnu::musttail]] return p( ARGS ); } while ( 0 )
#define BEGIN( most, pc ) if ( NEVER( clock + (most) >= cpu->clock_limit, 0 ) ) NEAR( pc )
// after an instruction that may have touched a device: the next event may have moved, or the memory map
#define AFTER( most, pc ) if ( NEVER( told, 0 ) ) { if ( told == LEAVE || clock + (most) >= cpu->clock_limit ) EXIT( pc ); told = NOTHING; }

static OUT int slow_read_( Nes_Cpu* cpu, unsigned addr, long clock ) { cpu->clock_count = clock; return calls->read( cpu, addr, clock ); }
static OUT int slow_read_ppu_( Nes_Cpu* cpu, unsigned addr, long clock ) { cpu->clock_count = clock; return calls->read_ppu( cpu, addr, clock ); }
static OUT void slow_write_( Nes_Cpu* cpu, unsigned addr, int data, long clock ) { cpu->clock_count = clock; calls->write( cpu, addr, data, clock ); }

IN int rd( Nes_Cpu* cpu, unsigned addr, long clock, int& told )
{
	if ( addr < 0x2000 ) return LOW( addr & 0x7FF );
	if ( addr - 0x8000 < 0x8000 ) return cpu->code_map [addr >> 11] [addr];
	if ( addr - 0x6000 < 0x2000 && !core( cpu ).data_reader_mapped [addr >> 11] && addr < core( cpu ).sram_readable )
	{
		core( cpu ).clock_ = clock + core( cpu ).cpu_time_offset;
		return core( cpu ).impl->sram [addr & 0x1FFF];
	}
	int data = slow_read_( cpu, addr, clock );
	if ( told < LEAVE ) told = addr >= 0x4020 ? LEAVE : LOOK_AT_CLOCK;
	return data;
}
IN int rd_ppu( Nes_Cpu* cpu, unsigned addr, long clock, int& told )
{
	if ( addr != 0x2002 ) return rd( cpu, addr, clock, told );
	core( cpu ).ppu.second_write = false;
	if ( NEVER( clock < core( cpu ).ppu_2002_time, 1 ) ) return core( cpu ).ppu.r2002;
	if ( told < LEAVE ) told = LOOK_AT_CLOCK;
	return slow_read_ppu_( cpu, addr, clock );
}
IN void wr( Nes_Cpu* cpu, unsigned addr, int data, long clock, int& told )
{
	if ( addr < 0x2000 ) { LOW( addr & 0x7FF ) = data; return; }
	if ( addr - 0x6000 < 0x2000 && !core( cpu ).data_writer_mapped [addr >> 11] && addr < core( cpu ).sram_writable )
	{
		core( cpu ).clock_ = clock + core( cpu ).cpu_time_offset;
		core( cpu ).impl->sram [addr & 0x1FFF] = data;
		return;
	}
	slow_write_( cpu, addr, data, clock );
	if ( told < LEAVE ) told = addr >= 0x4020 ? LEAVE : LOOK_AT_CLOCK;
}
#define RD( addr ) rd( cpu, (addr), clock, told )
#define WR( addr, data ) wr( cpu, (addr), (data), clock, told )
#define CROSSED( t ) ((t) & 0x100)

// The registers are ints here, but x and y always hold a byte: told so, the compiler leaves out checks of an address that can't reach a device.
#define BYTE( r ) if ( (unsigned) (r) > 0xFF ) __builtin_unreachable();
// where an operand is: each sets addr
#define AT_ZP( k ) unsigned addr = k;
#define AT_ZPX( k ) BYTE( x ) unsigned addr = uint8_t( (k) + x );
#define AT_ZPY( k ) unsigned addr = uint8_t( (k) + y );
#define AT_ABS( k ) unsigned addr = k;
#define AT_INDEXED_READ( k, r ) BYTE( r ) unsigned t = ((k) & 0xFF) + r; unsigned addr = (k) + r; clock += t >> 8; if ( CROSSED( t ) ) RD( addr - 0x100 );
#define AT_INDEXED_WRITE( k, r ) BYTE( r ) unsigned t = ((k) & 0xFF) + r; unsigned addr = (k) + r; RD( addr - (t & 0x100) );
#define AT_INDY_READ( k ) unsigned t = LOW( k ) + y; unsigned addr = t + 0x100 * LOW( uint8_t( (k) + 1 ) ); clock += t >> 8; if ( CROSSED( t ) ) RD( addr - 0x100 );
#define AT_INDY_WRITE( k ) unsigned t = LOW( k ) + y; unsigned addr = t + 0x100 * LOW( uint8_t( (k) + 1 ) ); RD( addr - (t & 0x100) );
#define AT_INDX( k ) unsigned addr = 0x100 * LOW( uint8_t( (k) + x + 1 ) ) + LOW( uint8_t( (k) + x ) );
// LDA's own indexed form: no dummy read outside the devices' range, and it wraps past the top
#define LDA_INDEXED( t_, base ) { BYTE( x ) BYTE( y ) unsigned t = t_; clock += t >> 8; unsigned addr = t + (base); \
	if ( addr - 0x2000 >= 0x6000 ) { addr &= 0xFFFF; a = nz = addr < 0x2000 ? LOW( addr & 0x7FF ) : cpu->code_map [addr >> 11] [addr]; } \
	else { if ( CROSSED( t ) ) RD( addr - 0x100 ); a = nz = RD( addr ); } }

#define LDA( v ) a = nz = (v);
#define LDX( v ) x = nz = (v);
#define LDY( v ) y = nz = (v);
#define COMPARE( r, v ) { nz = r - (v); c = ~nz; nz &= 0xFF; }
#define CMP( v ) COMPARE( a, v )
#define CPX( v ) COMPARE( x, v )
#define CPY( v ) COMPARE( y, v )
#define AND( v ) nz = (a &= (v));
#define EOR( v ) nz = (a ^= (v));
#define ORA( v ) nz = (a |= (v));
#define ADC( v ) { int d = (v); int carry = (c >> 8) & 1; int ov = (a ^ 0x80) + carry + (int8_t) d; st = (st & ~0x40) | ((ov >> 2) & 0x40); c = nz = a + d + carry; a = (uint8_t) nz; }
#define SBC( v ) ADC( (v) ^ 0xFF )
#define BIT( v ) { nz = (v); st = (st & ~0x40) | (nz & 0x40); if ( !(a & nz) ) nz = nz << 4 & 0x800; }
#define INC_REG( r, n ) r = uint8_t( nz = r + (n) );
#define ASL_A { nz = a << 1; c = nz; a = (uint8_t) nz; }
#define ROL_A { nz = a << 1; int t = (c >> 8) & 1; c = nz; nz |= t; a = (uint8_t) nz; }
#define ROR_A { nz = (c >> 1) & 0x80; c = a << 8; nz |= a >> 1; a = nz; }
#define LSR_A { c = 0; ROR_A }
#define ROL_MEM { int t = RD( addr ); WR( addr, t ); nz = (c >> 8) & 1; nz |= (c = t << 1); WR( addr, (uint8_t) nz ); }
#define ASL_MEM { c = 0; ROL_MEM }
#define ROR_MEM { int t = RD( addr ); WR( addr, t ); nz = ((c >> 1) & 0x80) | (t >> 1); c = t << 8; WR( addr, (uint8_t) nz ); }
#define LSR_MEM { c = 0; ROR_MEM }
#define ADD_MEM( n ) { int t = RD( addr ); WR( addr, t ); nz = t + (n); WR( addr, (uint8_t) nz ); }
#define PUSH( v ) sp = (sp - 1) | 0x100; LOW( sp ) = (v);
#define PLA a = nz = LOW( sp ); sp = (sp - 0xFF) | 0x100;
#define PHP { int t = st & 0x4C; t |= (c >> 8) & 1; if ( nz & 0x880 ) t |= 0x80; if ( !(nz & 0xFF) ) t |= 2; PUSH( t | 0x30 ) }
#define TXS sp = (x + 1) | 0x100;
#define TSX x = nz = (sp - 1) & 0xFF;
#define CALL( back ) LOW( 0x100 | (sp - 1) ) = (back) >> 8; sp = (sp - 2) | 0x100; LOW( sp ) = (back) & 0xFF;
#define RETURN { unsigned to_ = 1 + LOW( sp ) + LOW( 0x100 | (sp - 0xFF) ) * 0x100; sp = (sp - 0xFE) | 0x100; JUMP( to_ ); }

#define IF_NE (uint8_t) nz
#define IF_EQ !(uint8_t) nz
#define IF_PL !(nz & 0x880)
#define IF_MI (nz & 0x880)
#define IF_CS (c & 0x100)
#define IF_CC !(c & 0x100)
#define IF_VS (st & 0x40)
#define IF_VC !(st & 0x40)
// a short jump back to what may be a wait for an interrupt: skips the passes that change nothing but the clock
static __attribute__((noinline)) void wait_( PIECE_ARGS ) { HANDED_ON unsigned pc = cpu->left.pc; clock = calls->waited( cpu, pc, clock, a, x, y, nz, c ); JUMP( pc ); }
#define WAIT( to ) do { cpu->left.pc = (to); HAND_ON [[gnu::musttail]] return wait_( ARGS ); } while ( 0 )
