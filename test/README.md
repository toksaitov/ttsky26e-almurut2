# Test of the Chip

The test runs real programs on the chip and checks what the chip does at its pins. A small model of the bridge stands in for the microcontroller of the board: it gives the chip its memory over the bus and reads the registers of the CPU through the debug port. There are 27 tests: one test of the pins and 26 programs.

## Running the Test

```bash
make
```

This runs the 27 tests on the hardware description. It prints a line for each test and ends with `TESTS=27 PASS=27 FAIL=0`. It needs cocotb 2.1 ([requirements.txt](requirements.txt)), Icarus Verilog 13, and `sv2v`, which turns the SystemVerilog of [src/](../src) into Verilog that Icarus can read.

```bash
make GATES=yes PDK_ROOT=...
```

This runs the test on the gates of the layout. It needs `gate_level_netlist.v`, which the gds workflow copies here from its layout run, and the cell models of the PDK under `PDK_ROOT`. The gates simulate about seven times slower, so this run has 20 tests: the test of the pins and 19 programs.

On GitHub, the test workflow ([test.yaml](../.github/workflows/test.yaml)) runs the first command on every push, and the gds workflow ([gds.yaml](../.github/workflows/gds.yaml)) runs the second on the layout that it has built.

## Files

| File | What it is |
| --- | --- |
| [test.py](test.py) | The tests and the model of the bridge |
| [tb.v](tb.v) | The test bench: it holds the chip and gives its pins to the test |
| [Makefile](Makefile) | Builds the simulation from the source files that [info.yaml](../info.yaml) lists |
| [programs/](programs) | The 26 programs, assembled |

## Test of the Pins

The first test, `test_project`, gives the chip a program of six instructions and checks each step at the pins:

1. During the reset the chip drives no pin of the bus.
2. While STOP is high the CPU waits at its reset address.
3. With STOP low the CPU fetches from the boot ROM, writes a word to RAM, lets interrupts in, and halts.
4. A short pulse on the interrupt line wakes nothing. A level wakes the CPU, and it fetches its handler.
5. The debug port shows the registers of the CPU.

## Programs

Each of the other tests runs one program. A program checks one part of the machine and reports the result itself: it halts with `0x600d` in `r0` when all its checks have passed, and with the number of the failed check otherwise. The test reads `r0` through the debug port.

| Programs | What they check |
| --- | --- |
| `cpu_data_move`, `cpu_add_sub`, `cpu_bitwise`, `cpu_shift`, `cpu_branch`, `cpu_call_ret`, `cpu_reg_special` | The groups of instructions and their flags |
| `cpu_mul_dot4`, `cpu_dot4` | `mul` and `dot4` |
| `cpu_array`, `cpu_array_user`, `cpu_learn`, `cpu_sat` | The AI accelerator: `dotv`, `dotm`, `learn`, the saturating instructions, and its use in user mode |
| `cpu_excpt_invalid`, `cpu_privilege`, `cpu_misaligned`, `cpu_bus_error`, `cpu_nested_trap`, `cpu_double_fault` | The exceptions, user mode, a trap inside a handler, and a double fault |
| `cpu_irq_pit`, `cpu_irq_kbd` | The interrupts of the timer and of the keyboard |
| `cpu_fetch_next`, `cpu_icache` | The fetch of the next word without its address, and the instruction cache |
| `mmu_lookup`, `mmu_user_fault`, `mmu_fetch_next` | Paging: the two levels of page tables, the page faults, and a user program that gets its pages at the first access |

The programs are test programs of the platform, from [asc2-tests/asm/](https://github.com/toksaitov/asc2-project/tree/main/asc2-tests/asm) of [asc2-project](https://github.com/toksaitov/asc2-project), where the emulator runs them too. Their sources are there, and each one explains in its comments the part of the machine that it checks. This repository has no assembler, so [programs/](programs) holds the programs assembled. In `asc2-tests/chip/` of the platform, `make cocotb-check` fails if a file here is out of date, and `make cocotb-copy` writes the files anew.

Five programs come with a second file of the same name:

| File | Programs | What it holds |
| --- | --- | --- |
| `.bus` | `cpu_fetch_next`, `cpu_icache`, `mmu_fetch_next` | Every request that the chip must send on the bus. The test compares the list with what the chip has sent, so it shows which fetches the cache has saved |
| `.stop` | `cpu_double_fault` | The state of a CPU that has stopped after a double fault, which is the right end of this program |
| `.events` | `cpu_irq_kbd` | The bytes that the keyboard sends, and when it sends each one |

## Model of the Bridge

The model answers the bus as the bridge does. It gives a program the memory that the emulator of the platform gives it:

| Addresses | What is there |
| --- | --- |
| `0x00000000` to `0x0002ffff` | RAM, with the data of the program at `0x1000` |
| `0x00800000` to `0x0083ffff` | The boot ROM with the code of the program, where the CPU starts |
| `0x00ff0000`, `0x00ff0004`, `0x00ff0008` | Three registers of the bridge: the bytes `ALM2`, a word that keeps what is written to it, and the amount of RAM |
| `0xfffff000` to `0xfffff3ff` | The high page: a little RAM at the end of the addresses |

Any other address answers with a bus error. The RAM starts filled with `0xff`, since RAM is not empty after a reset. The model also plays the keyboard on its two wires.

A program has ended when the CPU has halted with interrupts off. The limit for a program is 2000000 clocks, twice those of the longest one, and 400000 clocks on the gates.

## Test on the Gates

`make GATES=yes` runs the test of the pins and the 19 programs of the list `GATE_PROGRAMS` in [test.py](test.py), about 600000 clocks in all. The seven longest programs run on the hardware description only: `cpu_array`, `cpu_learn`, `cpu_sat`, `cpu_irq_pit`, `cpu_irq_kbd`, `mmu_lookup`, and `mmu_user_fault`.

## Tests of the Platform

The platform has more test programs than this test runs, and its own test of the chip in Verilator runs them all: [asc2-tests/](https://github.com/toksaitov/asc2-project/tree/main/asc2-tests). Not here are:

* the programs for the console, the disk, the screen, the button, and the interrupt of the bridge, which this model does not have;
* the program for the lock of the debug port, which hides `r0` from the test;
* three programs of paging, `mmu_soft_fill`, `mmu_fault`, and `mmu_tlb`, of 800000 to 1600000 clocks each;
* the long programs of `asc2-tests/long/`, which run for millions of instructions.

## Waveform

The run writes the waveform `tb.fst`. It holds the first test only: the test turns the dump off before the programs.
