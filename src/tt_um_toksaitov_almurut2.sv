// Almurut II, the system on a chip of ASC2 (the AUCA Simple Computer), as
// a project of Tiny Tapeout. This is the top module. It connects the pins
// of the project to the three parts of the chip: the filters of the reset
// and of the interrupt line, the bus unit, and asc_soc with the CPU and
// its devices.
//
//   pin         name     function
//   clk                  the clock, from the bridge
//   rst_n                the reset, low to reset, from the bridge
//   ui_in[0]    ACK      the strobe of the bridge on the bus
//   ui_in[1]    IRQ      high while a device of the bridge asks
//   ui_in[2]    DBG_CK   the clock of the debug port
//   ui_in[3]    SAFE_N   read at the reset: low for the safe start
//   ui_in[4]    DBG_DI   the data input of the debug port
//   ui_in[5]    KBD_CLK  the clock line of the keyboard
//   ui_in[6]    KBD_DATA the data line of the keyboard
//   ui_in[7]    STOP     while high, the CPU waits between two instructions
//   uo_out[0]   REQ      the strobe of the chip on the bus
//   uo_out[1]   DBG_DO   the data output of the debug port
//   uo_out[2]   UIO_OE   high while the chip drives uio
//   uo_out[3]   FRAME    high while a transaction is open
//   uo_out[4]            free, high as a silent serial line
//   uo_out[5]   BUS_OFF  high once the chip has given the bus up, until a reset
//   uo_out[7:6]          free, low
//   uio[7:0]    D7..D0   the bytes of the bus
//
// The bridge is the microcontroller beside the chip, the RP2350B of the
// Tiny Tapeout demo board. In the platform repository, asc2-project,
// asc2-kb/bus-protocol-v1.md describes the bus, and asc2-kb/tt-devboard.md
// tells which pin of the RP2350B meets each of these.
//
// Tiny Tapeout boards put a serial line on ui_in[3] and uo_out[4], and it
// rests high. So SAFE_N is high for the chip as it is, and uo_out[4] stays
// high. The comment at the flops of SAFE_N below gives its timing.
//
// Every input except clk changes at any time. Each one but uio_in goes
// through two flops in the module that uses it before anything else reads
// it; the bus unit reads uio_in only after ACK has come through its own.
//
// Test builds only: with ASC_TEST_TICK defined, the module has two more
// inputs, which asc_soc.sv describes. The chip is built without the
// define.
module tt_um_toksaitov_almurut2 (
    input  logic [7:0] ui_in,
    output logic [7:0] uo_out,
    input  logic [7:0] uio_in,
    output logic [7:0] uio_out,
    output logic [7:0] uio_oe,
`ifdef ASC_TEST_TICK
    input  logic       test_tick_on,
    input  logic       test_tick,
`endif
    input  logic       ena,
    input  logic       clk,
    input  logic       rst_n
);
    logic        rst;
    logic        irq;

    logic        bus_start;
    logic        bus_idle;
    logic [7:0]  bus_hdr;
    logic [31:0] bus_addr;
    logic [31:0] bus_wdata;
    logic [7:0]  bus_status;
    logic [31:0] bus_rdata;
    logic        bus_uio_oe;
    logic        bus_req;
    logic        bus_frame;
    logic        bus_off;

    logic [15:0] bus_dbg;

    logic        dbg_do;

    logic        unused_rst_raw;

    // Outputs of the reset filter (above) and of the bus unit that nothing
    // reads. The status has a code from 0 to 5, so its upper bits are zeros.
    logic        unused_bus_done;
    logic        unused_bus_ack_glitch;
    logic        unused_bus_fault;
    logic [1:0]  unused_bus_fault_why;
    logic        unused_bus_status;

    // ena is high whenever the design has power
    logic        unused_inputs;

    // SAFE_N goes through two flops, as every input that changes at any
    // time, and through two flops more, so that the level in hand is two
    // clocks older than the samples of the reset pin beside it. It is
    // taken only in clocks in which each of the last eight samples of the
    // reset pin is a reset (rst_full), the very condition that starts a
    // reset of the chip. The first sample of a released reset pin closes
    // the door, and nothing but eight samples of reset in a row, a new
    // reset of the whole chip, opens it again: a short pulse on RST_N
    // after the release does not, and neither does the filtered reset,
    // which holds for eight clocks more. The two clocks of age cover a
    // sample of the reset pin that settles one or two clocks late at the
    // first clock after a time without a clock.
    //
    // The rule for the board: SAFE_N has its level for five running
    // clocks before RST_N rises, and, if the clock is to stop during the
    // reset, for five running clocks before the clock stops. It keeps
    // that level until RST_N has risen and has stayed high, without a
    // bounce, for eight running clocks. A level that changes later than
    // that, or a reset pin that bounces while SAFE_N changes, can select
    // the wrong start. The simplest board sets SAFE_N once, before the
    // first reset, and never changes it. None of these flops has a
    // reset: they fill from the pin during the reset.
    logic        safe_meta_q;
    logic        safe_sync_q;
    logic [1:0]  safe_old_q;
    logic        rst_full;
    logic        safe_q;

    asc_reset_filter reset_filter (
        .clk         (clk),
        .rst_n_async (rst_n),
        .rst         (rst),
        .rst_raw     (unused_rst_raw),
        .rst_full    (rst_full)
    );

    asc_irq_filter irq_filter (
        .clk       (clk),
        .irq_async (ui_in[1]),
        .irq       (irq)
    );

    asc_bus bus (
        .clk        (clk),
        .rst        (rst),
        .start      (bus_start),
        .idle       (bus_idle),
        .hdr        (bus_hdr),
        .addr       (bus_addr),
        .wdata      (bus_wdata),
        .done       (unused_bus_done),
        .status     (bus_status),
        .rdata      (bus_rdata),
        .uio_in     (uio_in),
        .uio_out    (uio_out),
        .uio_oe     (bus_uio_oe),
        .req        (bus_req),
        .frame      (bus_frame),
        .off        (bus_off),
        .ack_async  (ui_in[0]),
        .ack_glitch (unused_bus_ack_glitch),
        .fault      (unused_bus_fault),
        .fault_why  (unused_bus_fault_why),
        .dbg        (bus_dbg)
    );

    asc_soc soc (
        .clk            (clk),
        .rst            (rst),
        .bus_start      (bus_start),
        .bus_idle       (bus_idle),
        .bus_hdr        (bus_hdr),
        .bus_addr       (bus_addr),
        .bus_wdata      (bus_wdata),
        .bus_status     (bus_status[2:0]),
        .bus_rdata      (bus_rdata),
        .bus_dbg        (bus_dbg),
        .irq_rp         (irq),
        .safe           (safe_q),
        .kbd_clk_async  (ui_in[5]),
        .kbd_data_async (ui_in[6]),
`ifdef ASC_TEST_TICK
        .test_tick_on   (test_tick_on),
        .test_tick      (test_tick),
`endif
        .stop_async     (ui_in[7]),
        .dbg_ck_async   (ui_in[2]),
        .dbg_di_async   (ui_in[4]),
        .dbg_do         (dbg_do)
    );

    always_ff @(posedge clk) begin
        safe_meta_q <= ~ui_in[3];
        safe_sync_q <= safe_meta_q;
        safe_old_q  <= {safe_old_q[0], safe_sync_q};
        if (rst_full) begin
            safe_q <= safe_old_q[1];
        end
    end

    always_comb begin
        uo_out            = {2'b00, bus_off, 1'b1, bus_frame, bus_uio_oe, dbg_do, bus_req};
        uio_oe            = {8{bus_uio_oe}};
        unused_inputs     = &{ena, 1'b0};
        unused_bus_status = &{bus_status[7:3], 1'b0};
    end
endmodule
