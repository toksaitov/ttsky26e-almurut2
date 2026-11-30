# The cocotb test of the chip, as the Tiny Tapeout template runs it: on the
# hardware description and, in the gds workflow, on the gates.
#
# A small model of the bridge answers the bus as asc2-kb/bus-protocol-v1.md
# describes it: the chip changes REQ for every byte it sends and for every
# byte it has taken, and the model answers each change with a change of
# ACK. It checks the pins and not the inside of the chip.
#
# The first test serves a program of six instructions, one transaction
# after another, and so says for each what the chip must ask for:
#
#   1. During the reset the chip drives no bus pin, and the free outputs
#      have their fixed levels.
#   2. While STOP is high the CPU starts nothing, and the debug port shows
#      a CPU that waits at its reset address.
#   3. With STOP low the CPU runs on its own: it fetches from the boot ROM,
#      writes a word to RAM, lets interrupts in, and halts.
#   4. A short pulse on the interrupt line is noise. A level wakes the CPU:
#      it reads the address of the handler from the vector table and
#      fetches there.
#   5. The debug port shows ip, the instruction, the cause of the trap, the
#      flags, and cr0.
#
# It is the test of asc2-targets/tiny-tapeout/tb/tt_um_tb.sv, which
# Verilator runs, written again for cocotb and Icarus Verilog.
#
# The other tests run the programs of programs/, one test for a program.
# They are test programs of the platform (asc2-tests/asm/ there), which
# check themselves: a program parks the CPU with 0x600d in r0 when all its
# checks have passed, and with the number of the failed check otherwise.
# The model serves a program its memory: the boot ROM with the text of the
# image, RAM with its data, the high page, and three registers of the
# bridge. When the chip has asked for nothing for a while, the test looks
# at the debug port, and when the port shows a parked CPU, it reads r0
# there. A program may come with more files:
#
#   name.bus    every request that the chip must send on the bus. The
#               program cannot see the bus, and the model can.
#   name.stop   the line of a CPU that has stopped with a double fault,
#               which is then the right end of the program.
#   name.events the bytes that the keyboard sends, each with the number
#               of instructions that the chip has fetched before it.
#
# The gates are about seven times slower than the hardware description, so
# on them the test runs the programs of GATE_PROGRAMS only.

import os
import struct
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, First, RisingEdge, Timer
from cocotb.utils import get_sim_time

CLK_PERIOD_NS = 20  # a 50 MHz clock
RP_DELAY_NS = 7     # the model answers out of step with the clock
WAIT_LIMIT = 100000 # clocks to wait for the chip before giving up
END_CLOCKS = 40     # clocks for the chip to end a transaction and run an instruction
# The bits of the debug port that the checks read. The port shows 644 bits.
# The last one, bit 643, tells that the chip has taken the safe start; the
# test holds SAFE_N high, so the first test checks that the bit is 0. The
# other checks read the 643 bits before it.
DBG_BITS = 643
DBG_SAFE_BIT = 643
DBG_R0_BITS = 160 # the first bits of the debug port: the state of the CPU and r0

# Bits of the header of a request
HDR_WRITE = 0x80  # a write; a read otherwise
HDR_NEXT = 0x40   # a fetch of "the next word", which carries no address
HDR_FETCH = 0x08  # a fetch of an instruction
HDR_KERNEL = 0x04 # the CPU is in kernel mode

# Headers of requests without the two low bits, which the bus unit sets
HDR_FETCH_WORD = 0x2C # a fetch of 4 bytes in kernel mode with its address
HDR_WRITE_WORD = 0xA4 # a write of 4 bytes in kernel mode
HDR_OWN_READ = 0x24   # a read of 4 bytes by the CPU itself

# Codes of the status that answers a request
STAT_OK = 0
STAT_ERROR = 1      # nothing answers at the address, or not to this kind of access
STAT_PROTECTION = 2 # the address is for kernel mode only, or holds no instructions
STAT_BAD_NEXT = 4   # "the next word" with no fetch to continue

# The program of the first test, at the start of the boot ROM
INST_LI_R1 = 0x00FB0190 # li   0xfb r1   the mask that lets line 2 in
INST_LI_R2 = 0x00210290 # li   0x21 r2   the data port of the interrupt controller
INST_OUTB = 0x00001207  # outb r1 r2
INST_SR = 0x00101014    # sr   r1 16(r0)
INST_STI = 0x00000003   # sti
INST_HLT = 0x00000000   # hlt

RESET_IP = 0x80800000
ROM_START = 0x00800000
RAM_WORD = 0x00000010    # the word that sr writes
VECTOR_WORD = 0x00000028 # vector 10: line 2 of the interrupt controller
HANDLER = 0x80800040

# Values of the debug port: flags Z, I; cr0 F, T
FLAGS_RESET = 0x02
FLAGS_HALTED = 0x12
FLAG_I = 0x10
CR0_RESET = 0x4
CR0_IN_TRAP = 0xC
CR0_T = 0x8
CAUSE_LINE_2 = 0x000000A
CPU_AT_REST = 0 # the state between two instructions
BUS_DONE = 0    # the status of a transaction that has gone well

# The memory of the machine, as the bridge serves it (asc.h of the platform)
RAM_SIZE = 0x30000            # RAM, from the address 0
ROM_SIZE = 0x40000            # the boot ROM, from ROM_START
DATA_START = 0x1000           # the data of an image, in RAM after the page of the vectors
HIGH_START = 0xFFFFF000       # the high page: a little RAM at the end of the addresses
HIGH_SIZE = 0x400
RP_START = 0x00FF0000         # the registers of the bridge
RP_SIZE = 0x10000
RP_USER_START = 0x00FF1000    # the only page of them that takes accesses in user mode
RP_USER_SIZE = 0x1000
RP_ID_ADDR = 0x00FF0000       # reads as the bytes "ALM2"
RP_SCRATCH_ADDR = 0x00FF0004  # keeps what is written to it
RP_RAM_SIZE_ADDR = 0x00FF0008 # reads as the amount of RAM in bytes
RP_ID = 0x324D4C41
IMAGE_MAGIC = 0x61736232      # the first word of an image, "asb2"
DIRTY_BYTE = 0xFF             # RAM is not empty after a reset; a program must not count on zeros

# The programs
PROGRAMS_DIR = Path(__file__).parent / "programs"
PASS_CODE = 0x600D
QUIET_CLOCKS = 1000 # a CPU that asks for nothing for so long has halted
KBD_HALF_CLOCKS = 8 # clocks that the keyboard's clock wire stays low, and stays high, for each bit
KBD_FRAME_BITS = 11 # a start bit, eight bits of the byte, a parity bit, and a stop bit

# The programs that run on the gates too, about 600000 clocks in all: the
# groups of instructions, the exceptions, the two programs of the
# sequential fetch, of which the second turns paging on, the instruction
# cache, dot4, and the array of the dot products in user mode.
GATE_PROGRAMS = [
    "cpu_add_sub", "cpu_array_user", "cpu_bitwise", "cpu_branch", "cpu_bus_error", "cpu_call_ret",
    "cpu_data_move", "cpu_dot4", "cpu_double_fault", "cpu_excpt_invalid", "cpu_fetch_next", "cpu_icache",
    "cpu_misaligned", "cpu_mul_dot4", "cpu_nested_trap", "cpu_privilege", "cpu_reg_special", "cpu_shift",
    "mmu_fetch_next",
]

# The gds workflow runs the test with GATES=yes
ON_GATES = os.environ.get("GATES") == "yes"
PROGRAMS = sorted(path.stem for path in PROGRAMS_DIR.glob("*.bin"))
if ON_GATES:
    PROGRAMS = [name for name in PROGRAMS if name in GATE_PROGRAMS]

# Clocks that a program may take: about twice those of the longest one
RUN_LIMIT = 400000 if ON_GATES else 2000000


def field(word, high, low):
    return (word >> low) & ((1 << (high - low + 1)) - 1)


class Shown:
    """The bits of the debug port. A bit can be unknown: the instruction
    register has no value before the first fetch (asc2-kb/cpu-design.md)."""

    def __init__(self, word, unknown):
        self.word = word
        self.unknown = unknown

    def field(self, high, low):
        """The bits from `high` to `low`, or -1 if any of them is unknown."""
        if field(self.unknown, high, low):
            return -1
        return field(self.word, high, low)

    @property
    def stopped(self):
        """The CPU has stopped with a double fault."""
        return self.field(107, 107) == 1

    @property
    def parked(self):
        """The CPU has halted and no interrupt can wake it: interrupts are
        off, or the CPU is inside a handler."""
        flags = self.field(96, 91)
        cr0 = self.field(100, 97)
        return self.field(106, 106) == 1 and flags >= 0 and cr0 >= 0 and (not flags & FLAG_I or cr0 & CR0_T != 0)


def value_of(signal):
    """The value of a signal as a number, or -1 while any bit is unknown."""
    value = signal.value
    return int(value) if value.is_resolvable else -1


class Memory:
    """What the bridge serves to a program: the boot ROM with the text of
    the image, RAM with its data, the high page, and the registers that the
    programs use. It answers as the emulator of the platform does, and it
    writes every request down as the runner of the tests there does."""

    def __init__(self, image):
        magic, data_size, text_size = struct.unpack_from("<III", image)
        assert magic == IMAGE_MAGIC and len(image) == 12 + text_size + data_size, "the file is not an image"
        self.rom = bytearray(ROM_SIZE)
        self.rom[:text_size] = image[12:12 + text_size]
        self.ram = bytearray([DIRTY_BYTE]) * RAM_SIZE
        self.ram[DATA_START:DATA_START + data_size] = image[12 + text_size:]
        self.high = bytearray(HIGH_SIZE)
        self.scratch = 0
        self.next_addr = None # where a fetch of "the next word" reads
        self.fetches = 0
        self.requests = []

    def access_register(self, addr, write, wdata):
        """An access to a register of the bridge."""
        if addr == RP_ID_ADDR and not write:
            return STAT_OK, RP_ID
        if addr == RP_SCRATCH_ADDR:
            if write:
                self.scratch = wdata
            return STAT_OK, self.scratch
        if addr == RP_RAM_SIZE_ADDR and not write:
            return STAT_OK, RAM_SIZE
        return STAT_ERROR, 0

    def access_at(self, addr, size, write, fetch, kernel, wdata):
        """An access of `size` bytes at a physical address."""
        if addr < RAM_SIZE:
            held, start = self.ram, addr
        elif ROM_START <= addr < ROM_START + ROM_SIZE and not write:
            held, start = self.rom, addr - ROM_START
        elif HIGH_START <= addr < HIGH_START + HIGH_SIZE:
            held, start = self.high, addr - HIGH_START
        elif RP_START <= addr < RP_START + RP_SIZE:
            # User programs reach one page. No fetches, and whole words only.
            in_user_page = RP_USER_START <= addr < RP_USER_START + RP_USER_SIZE
            if (not kernel and not in_user_page) or fetch:
                return STAT_PROTECTION, 0
            if size != 4:
                return STAT_ERROR, 0
            return self.access_register(addr, write, wdata)
        else:
            return STAT_ERROR, 0

        if write:
            held[start:start + size] = wdata.to_bytes(4, "little")[:size]
            return STAT_OK, 0
        return STAT_OK, int.from_bytes(held[start:start + size], "little")

    def access(self, hdr, addr, wdata):
        """Does what a request asks for. Returns the code of the status and
        the value that was read."""
        size = 1 << field(hdr, 5, 4)
        write = hdr & HDR_WRITE != 0
        fetch = hdr & HDR_FETCH != 0
        kernel = hdr & HDR_KERNEL != 0

        # "The next word" follows the last fetch, if that one went well
        if hdr & HDR_NEXT and self.next_addr is None:
            code, rdata = STAT_BAD_NEXT, 0
        else:
            if hdr & HDR_NEXT:
                addr = self.next_addr
            code, rdata = self.access_at(addr, size, write, fetch, kernel, wdata)
        if fetch:
            self.next_addr = addr + size if code == STAT_OK and addr + size < 1 << 32 else None
            self.fetches += 1

        kind = "next" if hdr & HDR_NEXT else "fetch" if fetch else "write" if write else "read"
        data = wdata if write else rdata
        self.requests.append(f"{kind},{'k' if kernel else 'u'},{size},{addr:08x},{data:08x},{code}")
        return code, rdata


class Bench:
    """The pins of the chip and the bridge's side of them."""

    def __init__(self, dut):
        self.dut = dut
        self.ack = 0
        self.irq = 0
        self.dbg_ck = 0
        self.dbg_di = 0
        self.kbd_clk = 1
        self.kbd_data = 1
        self.stop = 1
        self.rp_drives = False
        self.rp_out = 0
        self.seq = 0 # the sequence bit that the next header must carry
        self.errors = []

    # The pins by their names
    def drive(self):
        # Input pin 3 is SAFE_N, which the chip reads at its reset: low for
        # the safe start. The test holds it high from the reset on, the level
        # of a silent serial line.
        self.dut.ui_in.value = (self.stop << 7 | self.kbd_data << 6 | self.kbd_clk << 5
                                | self.dbg_di << 4 | 1 << 3 | self.dbg_ck << 2 | self.irq << 1 | self.ack)
        # The bridge pulls a pin of the bus up while it does not drive it
        self.dut.uio_in.value = self.rp_out if self.rp_drives else 0xFF

    def uo(self, bit):
        value = value_of(self.dut.uo_out)
        return -1 if value < 0 else (value >> bit) & 1

    @property
    def req(self):
        return self.uo(0)

    @property
    def dbg_do(self):
        return self.uo(1)

    @property
    def chip_drives(self):
        return self.uo(2)

    @property
    def frame(self):
        return self.uo(3)

    @property
    def uio_oe(self):
        return value_of(self.dut.uio_oe)

    def check(self, ok, what):
        if not ok:
            self.dut._log.error("FAILED: %s", what)
            self.errors.append(what)

    async def clocks(self, count):
        await ClockCycles(self.dut.clk, count)

    async def reset(self, record):
        """Holds the chip in its reset for 40 clocks. `record` tells whether
        the waveform of what follows is kept: a program runs for too long."""
        self.dut.record.value = 1 if record else 0
        self.dut.ena.value = 1
        self.dut.rst_n.value = 0
        self.drive()
        await self.clocks(40)

    async def check_quiet(self, count, what):
        """Watches the bus for `count` clocks, in which the chip must start nothing."""
        old_req = self.req
        quiet = True
        for _ in range(count):
            await RisingEdge(self.dut.clk)
            if self.req != old_req or self.frame != 0 or self.chip_drives != 0 or self.uio_oe != 0:
                quiet = False
        self.check(quiet, what)

    # The model of the bridge

    async def req_changed(self, limit):
        """Waits for the next change of REQ, for about `limit` clocks at
        most. The model answers every change of REQ with a change of ACK,
        so the two are equal until the chip changes REQ again."""
        late = Timer(limit * CLK_PERIOD_NS, unit="ns")
        while self.req != self.ack ^ 1:
            if await First(self.dut.uo_out.value_change, late) is late:
                return False
        return True

    async def wait_req(self):
        self.check(await self.req_changed(WAIT_LIMIT), "the chip did not change REQ")
        self.check(not (self.rp_drives and self.uio_oe != 0), "the chip and the bridge drive the bus together")

    async def answer(self):
        await Timer(RP_DELAY_NS, unit="ns")
        self.ack ^= 1
        self.drive()

    async def take(self):
        """Takes a byte that the chip sends."""
        await self.wait_req()
        self.check(self.uio_oe == 0xFF and self.chip_drives == 1, "the chip does not drive the byte it sends")
        value = value_of(self.dut.uio_out)
        await self.answer()
        return value

    async def give(self, value):
        """Gives the chip a byte and waits until the chip has taken it."""
        self.rp_out = value
        self.rp_drives = True
        self.drive()
        await self.answer()
        await self.wait_req()

    async def transaction(self, access):
        """Serves one transaction: takes the header, the address, and the
        bytes of a write, and gives the status and the bytes of a read.
        `access` is given the header, the address, and the written value,
        and returns the code of the status and the value to read. Returns
        what the chip has asked for, or nothing if a byte of it is unknown."""
        addr = 0
        wdata = 0
        hdr = await self.take()
        self.check(self.frame == 1, "FRAME is low inside a transaction")
        if hdr < 0:
            self.check(False, "the header of a request is unknown")
            return None
        size = 1 << field(hdr, 5, 4)
        self.check(size <= 4 and not (hdr & HDR_WRITE and hdr & HDR_FETCH) and (hdr & HDR_FETCH or not hdr & HDR_NEXT),
                   f"the header {hdr:#04x} asks for nothing that the bus has")

        # A request for "the next word" carries no address
        if not hdr & HDR_NEXT:
            for i in range(4):
                addr |= (await self.take()) << (8 * i)
        if hdr & HDR_WRITE:
            for i in range(size):
                wdata |= (await self.take()) << (8 * i)

        if addr < 0 or wdata < 0:
            self.check(False, "a byte of the request is unknown")
            return None

        # The chip hands the bus over: it drives nothing at this change of REQ
        await self.wait_req()
        self.check(self.uio_oe == 0 and self.chip_drives == 0, "the chip drives the bus after it has handed it over")

        # The status repeats the sequence bit of the header; code 0 is "done"
        code, rdata = access(hdr, addr, wdata)
        await self.give((hdr & 1) << 7 | ((~hdr) & 1) << 6 | code)
        if not hdr & HDR_WRITE and code == STAT_OK:
            for i in range(size):
                await self.give((rdata >> (8 * i)) & 0xFF)

        # The bridge hands the bus back
        self.rp_drives = False
        await self.answer()

        # The sequence bit changes with every transaction that got its status
        self.check((hdr & 3) == self.seq, "the two low bits of the header are not a zero and the sequence bit")
        self.seq ^= 1
        return hdr, addr, wdata

    async def serve(self, expected_hdr, expected_addr, expected_wdata, rdata, what):
        """Serves one transaction, in which the chip must ask for what is
        expected; `expected_wdata` is zero for a read, and a write does not
        use `rdata`."""
        asked = await self.transaction(lambda hdr, addr, wdata: (STAT_OK, rdata))
        if asked is None:
            self.check(False, what + " (the request is unknown)")
            return
        hdr, addr, wdata = asked
        self.check((hdr & 0xFC) == expected_hdr and addr == expected_addr and wdata == expected_wdata,
                   f"{what} (header {hdr:#04x}, address {addr:#010x}, data {wdata:#010x})")

    async def serve_read(self, expected_hdr, expected_addr, rdata, what):
        await self.serve(expected_hdr, expected_addr, 0, rdata, what)

    async def serve_write(self, expected_hdr, expected_addr, expected_wdata, what):
        await self.serve(expected_hdr, expected_addr, expected_wdata, 0, what)

    async def send_key(self, byte):
        """Sends a byte as a keyboard does: a start bit of 0, the eight
        bits from the lowest one up, a parity bit that makes the number of
        ones odd, and a stop bit of 1. Each bit is on the data wire while
        the clock wire is low and then high."""
        parity = (bin(byte).count("1") + 1) & 1
        frame = byte << 1 | parity << 9 | 1 << 10
        for i in range(KBD_FRAME_BITS):
            self.kbd_data = (frame >> i) & 1
            self.kbd_clk = 0
            self.drive()
            await self.clocks(KBD_HALF_CLOCKS)
            self.kbd_clk = 1
            self.drive()
            await self.clocks(KBD_HALF_CLOCKS)

    async def run(self, memory, keys, limit):
        """Serves the bus from `memory` until the program has parked the
        CPU or the CPU has stopped, and returns the state of the CPU and r0
        as the debug port shows them then. Returns nothing if the program
        has not ended within `limit` clocks, or if the chip has broken a
        rule of the bus. `keys` are the bytes of the keyboard, each with
        the number of fetches after which it is due; a byte waits until
        the one before it has left the wires."""
        keys = list(keys)
        sending = None
        end = get_sim_time("ns") + limit * CLK_PERIOD_NS
        while get_sim_time("ns") < end and not self.errors:
            if keys and memory.fetches > keys[0][0] and (sending is None or sending.done()):
                sending = cocotb.start_soon(self.send_key(keys.pop(0)[1]))
            if await self.req_changed(QUIET_CLOCKS):
                await self.transaction(memory.access)
                continue

            # The chip asks for nothing: the CPU has halted. It may wait
            # for an interrupt of its timer, and then the run goes on. A
            # request that comes during the look waits for its answer.
            shown = await self.read_debug(DBG_R0_BITS)
            if shown.stopped or shown.parked:
                return shown
        return None

    # The debug port

    async def read_debug(self, bits):
        """Reads the first `bits` bits of the debug port. A rise of its
        clock selects bit 0 if its data input is high, and the next bit
        otherwise."""
        word = 0
        unknown = 0
        for i in range(bits):
            self.dbg_di = 1 if i == 0 else 0
            self.drive()
            await self.clocks(4)
            self.dbg_ck = 1
            self.drive()
            await self.clocks(4)
            self.dbg_ck = 0
            self.drive()
            await self.clocks(4)
            bit = self.dbg_do
            if bit < 0:
                unknown |= 1 << i
            else:
                word |= bit << i
        return Shown(word, unknown)


@cocotb.test()
async def test_project(dut):
    bench = Bench(dut)
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())

    # 1. The reset
    await bench.reset(record=True)
    bench.check(bench.uio_oe == 0 and bench.chip_drives == 0, "the chip drives the bus during the reset")
    bench.check(bench.req == 0 and bench.frame == 0, "REQ or FRAME is high during the reset")
    uo_out = value_of(dut.uo_out)
    bench.check(uo_out >= 0 and field(uo_out, 7, 4) == 0b0001, "the free outputs do not have their levels")
    dut.rst_n.value = 1

    # 2. STOP holds the CPU before its first instruction
    await bench.check_quiet(300, "the CPU has started a transaction while STOP is high")
    shown = await bench.read_debug(DBG_SAFE_BIT + 1)
    bench.check(shown.field(31, 0) == RESET_IP, "the debug port does not show the reset address in ip")
    bench.check(shown.field(DBG_SAFE_BIT, DBG_SAFE_BIT) == 0,
                "the debug port shows a safe start, and SAFE_N is high")
    bench.check(shown.field(96, 91) == FLAGS_RESET and shown.field(100, 97) == CR0_RESET,
                "the debug port does not show flags and cr0 after a reset")
    bench.check(shown.field(127, 127) == 1 and shown.field(105, 101) == CPU_AT_REST
                and shown.field(106, 106) == 0 and shown.field(107, 107) == 0,
                "the debug port does not show a CPU that waits between two instructions")
    bench.check(shown.field(642, 640) == 0,
                "the debug port does not show an open port and zeros in the upper bits of cr0 after a reset")

    # 3. The program
    bench.stop = 0
    bench.drive()
    await bench.serve_read(HDR_FETCH_WORD, ROM_START, INST_LI_R1,
                           "the first request is not a fetch at the start of the boot ROM")
    await bench.serve_read(HDR_FETCH_WORD, ROM_START + 4, INST_LI_R2,
                           "the second request is not a fetch of the second instruction")
    await bench.serve_read(HDR_FETCH_WORD, ROM_START + 8, INST_OUTB,
                           "the third request is not a fetch of the third instruction")
    await bench.serve_read(HDR_FETCH_WORD, ROM_START + 12, INST_SR,
                           "the fourth request is not a fetch of the fourth instruction")
    await bench.serve_write(HDR_WRITE_WORD, RAM_WORD, 0x000000FB, "sr does not write r1 to its word of RAM")
    await bench.serve_read(HDR_FETCH_WORD, ROM_START + 16, INST_STI,
                           "the request after the write is not a fetch of the fifth instruction")
    await bench.serve_read(HDR_FETCH_WORD, ROM_START + 20, INST_HLT,
                           "the next request is not a fetch of the sixth instruction")
    await bench.clocks(END_CLOCKS)
    await bench.check_quiet(300, "the halted CPU has started a transaction")
    bench.check(bench.uio_oe == 0 and bench.chip_drives == 0 and bench.frame == 0,
                "the bus is not released after the transactions")

    shown = await bench.read_debug(DBG_BITS)
    bench.check(shown.field(31, 0) == RESET_IP + 20 and shown.field(63, 32) == INST_HLT,
                "the debug port does not show the hlt and its address")
    bench.check(shown.field(96, 91) == FLAGS_HALTED and shown.field(100, 97) == CR0_RESET,
                "the debug port does not show flags with I set")
    bench.check(shown.field(127, 127) == 1 and shown.field(105, 101) == CPU_AT_REST
                and shown.field(106, 106) == 1 and shown.field(107, 107) == 0,
                "the debug port does not show a halted CPU")
    bench.check(shown.field(110, 108) == BUS_DONE, "the debug port does not show the status of the last transaction")

    # 4. The interrupt line. A pulse of two clocks is noise and starts nothing.
    old_req = bench.req
    bench.irq = 1
    bench.drive()
    await bench.clocks(2)
    bench.irq = 0
    bench.drive()
    await bench.clocks(200)
    bench.check(bench.req == old_req and bench.frame == 0, "a short pulse on the interrupt line has started a transaction")

    bench.irq = 1
    bench.drive()
    await bench.serve_read(HDR_OWN_READ, VECTOR_WORD, HANDLER, "the CPU does not read vector 10 for the interrupt line")
    await bench.serve_read(HDR_FETCH_WORD, HANDLER & 0x7FFFFFFF, INST_HLT,
                           "the CPU does not fetch at the address of the handler")
    await bench.clocks(END_CLOCKS)
    await bench.check_quiet(300, "the CPU has started a transaction in the handler with interrupts off")
    bench.irq = 0
    bench.drive()

    # 5. The record of the trap on the debug port
    shown = await bench.read_debug(DBG_BITS)
    bench.check(shown.field(31, 0) == HANDLER, "the debug port does not show the address of the handler in ip")
    bench.check(shown.field(90, 64) == CAUSE_LINE_2, "the debug port does not show vector 10 in cr5")
    bench.check(shown.field(96, 91) == FLAGS_RESET and shown.field(100, 97) == CR0_IN_TRAP,
                "the debug port does not show flags and cr0 inside a handler")
    bench.check(shown.field(127, 127) == 1 and shown.field(105, 101) == CPU_AT_REST
                and shown.field(106, 106) == 1 and shown.field(107, 107) == 0,
                "the debug port does not show a halted CPU in the handler")
    bench.check(shown.field(159, 128) == 0 and shown.field(191, 160) == 0xFB and shown.field(223, 192) == 0x21,
                "the debug port does not show r0, r1, and r2")
    bench.check(shown.field(543, 512) == RESET_IP + 24, "the debug port does not show the address after the hlt in cr1")
    bench.check(shown.field(639, 608) == FLAGS_HALTED, "the debug port does not show the flags before the interrupt in cr4")

    assert not bench.errors, f"{len(bench.errors)} checks failed, the first: {bench.errors[0]}"


@cocotb.test()
@cocotb.parametrize(program=[cocotb.Param(name, name) for name in PROGRAMS])
async def test_program(dut, program):
    name = program
    bench = Bench(dut)
    bench.stop = 0
    memory = Memory((PROGRAMS_DIR / f"{name}.bin").read_bytes())
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_NS, unit="ns").start())

    # The bytes of the keyboard: lines of a number and a byte
    keys = []
    events_file = PROGRAMS_DIR / f"{name}.events"
    if events_file.exists():
        lines = [line for line in events_file.read_text().splitlines() if line and not line.startswith("#")]
        keys = [tuple(int(part, 0) for part in line.split(",")) for line in lines]

    await bench.reset(record=False)
    dut.rst_n.value = 1
    shown = await bench.run(memory, keys, RUN_LIMIT)
    assert not bench.errors, f"{len(bench.errors)} checks failed, the first: {bench.errors[0]}"
    assert shown is not None, f"the program has not parked the CPU within {RUN_LIMIT} clocks"

    # The end of the program
    stop_file = PROGRAMS_DIR / f"{name}.stop"
    if stop_file.exists():
        assert shown.stopped, "the CPU has not stopped with a double fault"
        shown = await bench.read_debug(DBG_BITS)
        line = (f"The CPU stopped with a double fault at ip {shown.field(31, 0):#010x}: cr1 {shown.field(543, 512):#010x}, "
                f"cr2 {shown.field(575, 544):#010x}, cr4 {shown.field(639, 608):#04x}, cr5 {shown.field(90, 64):#010x}\n")
        assert line == stop_file.read_text(), f"the stop is not the one of {stop_file.name}: {line}"
    else:
        assert not shown.stopped, f"the CPU has stopped with a double fault at ip {shown.field(31, 0):#010x}"
        r0 = shown.field(159, 128)
        assert r0 == PASS_CODE, f"the program has failed its check {r0} ({r0:#x})"

    # The requests on the bus
    bus_file = PROGRAMS_DIR / f"{name}.bus"
    if bus_file.exists():
        expected = bus_file.read_text().splitlines()[1:]
        for number, (line, expected_line) in enumerate(zip(memory.requests, expected), 1):
            assert line == expected_line, f"request {number} is {line}, and {bus_file.name} has {expected_line}"
        assert len(memory.requests) == len(expected), \
            f"the chip has sent {len(memory.requests)} requests, and {bus_file.name} has {len(expected)}"
