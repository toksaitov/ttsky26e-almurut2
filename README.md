![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/fpga/badge.svg)

# Almurut II

Almurut II is the system on a chip of ASC2, the AUCA Simple Computer: a 32-bit computer with its own instruction set, named Alm, an AI accelerator, and its own Unix-like kernel, named Rach2. The computer is small enough to study from end to end and capable enough to run Linux. It is made for courses in computer architecture and organization, operating systems, systems programming, and artificial intelligence. This repository is the chip for the Tiny Tapeout shuttle TTSKY26e: 16 tiles (8x2) of the SKY130 process, with a layout timed for 79.8 MHz. The whole computer already runs at 37.5 MHz on an FPGA. The page of the chip in the datasheet, [docs/info.md](docs/info.md), tells how it works and how to test it.

The chip holds the CPU with an instruction cache, the AI accelerator, an interrupt controller, a timer, and a keyboard controller. The accelerator keeps twelve weights and twelve inputs on the chip and computes a layer of a small neural network, or a step of its training, in one instruction. A microcontroller beside the chip, the RP2350B of the Tiny Tapeout demo board, is its bridge to memory, storage, and various peripherals, over a narrow bus of the chip's own design, so the same chip can use any screen, disk, or device that the bridge supports.

## Platform

ASC2 runs three operating systems: Rach2, its own kernel with a file system, a shell, and utilities; xv6, the teaching system of MIT; and Linux 6.18, the mainline kernel with the MMU and paging. Linux boots into a BusyBox shell on the logic of this chip and on the Tang Nano 20K FPGA board with 8 MB of RAM, and it runs without the MMU too.

The software and tools of ASC2 are in its platform repository, [asc2-project](https://github.com/toksaitov/asc2-project): an emulator, a simulation of the chip in Verilator, an assembler, two C compilers, TinyCC and Clang with an LLVM backend for Alm, the three operating systems with their utilities and showcase programs, the firmware of the bridge for the demo board and for the bench, versions of the chip for two FPGA boards, the DE10-Lite and the Tang Nano 20K, and the tests. Its Readme tells how to build each part and how to run the whole computer on the demo board, with a tour of the AI accelerator, 3D graphics, and games. The roadmap continues with a port of GCC, the debuggers GDB and LLDB, and a target for QEMU.

## Layout

* [info.yaml](info.yaml): the project for Tiny Tapeout: the size in tiles, the top module, the source files, and the names of the pins.
* [src/](src): the hardware description in SystemVerilog, with the top module in [src/tt_um_toksaitov_almurut2.sv](src/tt_um_toksaitov_almurut2.sv), and the settings of the layout in [src/config.json](src/config.json) and [src/signoff.sdc](src/signoff.sdc).
* [docs/info.md](docs/info.md): the page of the chip in the datasheet.
* [test/](test): the cocotb test, with a small model of the bridge and 26 programs that check themselves on the chip; [test/README.md](test/README.md) tells how to run it and what the programs check.
* [.github/workflows/](.github/workflows): the workflows of the Tiny Tapeout template: the layout with its precheck and the test on the gates ([gds.yaml](.github/workflows/gds.yaml)), the test ([test.yaml](.github/workflows/test.yaml)), the datasheet page ([docs.yaml](.github/workflows/docs.yaml)), and the FPGA build ([fpga.yaml](.github/workflows/fpga.yaml)).

## License

Copyright 2026 Dmitrii Toksaitov

Licensed under the [Apache License, Version 2.0](LICENSE).
