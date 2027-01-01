// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// The split CPU and its program memory (#1409): fetch_soc.py's SoC runs probe.S. The bench drives the clocks and the
// resets, and follows each line that the instruction cache asks for, word by word and cycle by cycle.
//
//   C1  every line of rom that the program walks over arrives once, in order, its first word 3 cycles after the
//       command and the other 15 in the cycles after it
//   C2  a jump past the last bank brings error with every word, and the processor takes an instruction access fault
//   C3  a processor reset at any cycle of a line leaves no word behind, and the program starts right after it
//   C4  a line outside rom comes over the bus, with the words that were stored there
//   C5  the data side reads rom over the bus while a line arrives, and both are right
//   C6  a line of sram straight after a line of rom, and a line of rom straight after one of sram: every word comes
//       from its own side, and the lines come in the program's order
`include "expect.svh"
`define FETCH `CPU.FetchL1Plugin_logic_bus
`define TRACE `CPU.WhiteboxerPlugin_logic

module bench;
`include "checks.svh"

  localparam int FIRST_WORD_C = 3;
  localparam int LINE_WORDS_C = 16;
  localparam int LAST_WORD_C = FIRST_WORD_C + LINE_WORDS_C - 1;
  localparam int STRAIGHT_AFTER_C = 3;     //! from a line's last word to the next command; none comes sooner
  localparam logic [31:0] RESET_LINE_C = 32'd64;
  localparam int TIMEOUT_C = 200000;       //! of the whole run, in cycles
  localparam int START_TIMEOUT_C = 4000;   //! from a reset to the end of the entry

  bit clk = 0, rst = 1, cpu_reset = 0;
  always #5 clk = ~clk;

  logic rom_cyc, rom_stb, rom_ack, rom_err;
  logic [31:0] rom_adr, rom_dat_r;
  logic uart_tx_valid;
  logic [7:0] uart_tx_data;

  sim dut (.sys_clk(clk), .sys_reset(rst), .milan_clk(clk), .audio_clk(1'b0), .audio_tdm_clk(1'b0),
           .cpu_reset(cpu_reset), .serial_source_valid(uart_tx_valid), .serial_source_ready(1'b1),
           .serial_source_data(uart_tx_data), .serial_sink_valid(1'b0), .serial_sink_ready(), .serial_sink_data(8'd0),
           .rom_bus_cyc(rom_cyc), .rom_bus_stb(rom_stb), .rom_bus_ack(rom_ack), .rom_bus_err(rom_err),
           .rom_bus_adr(rom_adr), .rom_bus_dat_r(rom_dat_r));

  logic [31:0] image [ROM_BANKS_END_C / 4];
  logic [31:0] turns [TURN_LINES_C];       // the lines of the program's turns between rom and sram, in order
  initial begin
    $readmemh("image.hex", image);
    $readmemh("turns.hex", turns);
  end

  // ---- the line in flight ------------------------------------------------------------------------------------

  bit          in_flight = 0;
  logic [31:0] line;
  int          age;                        // cycles since its command
  int          words;                      // words it has brought
  int          walked [int];               // whole lines of the walk, by address
  int          bad_lines = 0, past_lines = 0, sram_lines = 0, bad_past = 0, bad_sram = 0, strays = 0;
  bit          shared_lines [int];         // lines of the walk during which the bus read a word of rom, by address
  int          bad_reads = 0;
  int          turned = -1;                // lines of the turns asked for, -1 before them
  int          bad_turns = 0;
  int          turns_to_sram = 0, turns_to_rom = 0;   // those straight after a line of the other side
  int          rest = 0;                   // cycles since the last word of the line before
  int          least_rest = TIMEOUT_C;     // between any two lines from the walk on
  bit          reset_cycles [int];         // the cycles of the entry's second line in which a reset came

  function automatic bit in_rom(input logic [31:0] address);
    return address < ROM_BYTES_C;
  endfunction

  // rom holds the code of sram in the same order
  function automatic logic [31:0] sram_word(input logic [31:0] address);
    return image[(SRAM_SOURCE_C + address - SRAM_CODE_C) / 4];
  endfunction

  function automatic logic wrong_word(input logic [31:0] address, input logic [31:0] data);
    return data !== (in_rom(address) ? image[address / 4] : sram_word(address));
  endfunction

  task automatic judge_word();
    automatic logic [31:0] data = `FETCH``_rsp_payload_data;
    automatic logic error = `FETCH``_rsp_payload_error;
    automatic logic [31:0] address = line + 32'(4 * words);
    automatic string got = $sformatf("word %08x: %08x, error %b, %0d cycles after the command", address, data, error,
                                     age);
    if (in_rom(line) && age != FIRST_WORD_C + words) begin bad_lines++; wrong({"late or early ", got}); end
    if (turned >= 0) begin
      if (wrong_word(address, data) || error !== 1'b0) begin bad_turns++; wrong({"turn ", got}); end
    end else if (!in_rom(line)) begin
      if (wrong_word(address, data) || error !== 1'b0) begin bad_sram++; wrong({"sram ", got}); end
    end else if (address >= ROM_BANKS_END_C) begin
      if (error !== 1'b1) begin bad_past++; wrong({"past the last bank, ", got}); end
    end else if (wrong_word(address, data) || error !== 1'b0) begin bad_lines++; wrong({"rom ", got}); end
  endtask

  task automatic end_line();
    in_flight = 0;
    rest = 0;
    if (turned >= 0) return;
    if (!in_rom(line)) sram_lines++;
    else if (line >= ROM_BANKS_END_C) past_lines++;
    else if (line >= WALK_C) walked[int'(line)]++;
  endtask

  // Judge the order of the turns, and count those that come straight after a line of the other side.
  task automatic follow_turns(input logic [31:0] address);
    if (address == TURNS_ROM_C) turned = 0;
    if (turned >= 0) begin
      if (turned >= TURN_LINES_C || address != turns[turned]) begin
        bad_turns++;
        wrong($sformatf("line %08x as number %0d of the turns", address, turned));
      end
      if (turned > 0 && in_rom(address) != in_rom(line) && rest == STRAIGHT_AFTER_C)
        if (in_rom(address)) turns_to_rom++; else turns_to_sram++;
      turned++;
    end
    if (walked.num() > 0 && rest < least_rest) least_rest = rest;
  endtask

  always @(posedge clk) begin : follow_lines
    if (dut_in_reset()) begin
      if (!rst && `FETCH``_rsp_valid) begin strays++; wrong("a word in a reset"); end
      if (in_flight && line == RESET_LINE_C) reset_cycles[age + 1] = 1;
      in_flight = 0;
    end else begin
      if (in_flight) age++;
      else rest++;
      if (`FETCH``_rsp_valid) begin
        if (!in_flight) begin strays++; wrong("a word without a line"); end
        else begin
          judge_word();
          words++;
          if (words == LINE_WORDS_C) end_line();
        end
      end
      if (`FETCH``_cmd_valid && `FETCH``_cmd_ready) begin
        if (in_flight) begin bad_lines++; wrong("a command before the end of the line before"); end
        follow_turns(`FETCH``_cmd_payload_address);
        in_flight = 1;
        line = `FETCH``_cmd_payload_address;
        age = 0;
        words = 0;
      end
    end
  end

  function automatic bit dut_in_reset();
    return rst || `CPU.cpuResetCtrl_reset;
  endfunction

  // ---- the data side's reads of rom --------------------------------------------------------------------------

  always @(posedge clk) if (rom_cyc && rom_stb && rom_ack) begin : follow_bus
    if (rom_dat_r !== image[rom_adr[15:0]]) begin
      bad_reads++;
      wrong($sformatf("bus read of word %0d: %08x", rom_adr, rom_dat_r));
    end
    if (in_flight && in_rom(line) && line >= WALK_C && line < ROM_BANKS_END_C) shared_lines[int'(line)] = 1;
  end

  // ---- what the program commits ------------------------------------------------------------------------------

  logic [31:0] reports [int][$];           // the words stored to each report address, in order
  int          access_faults = 0, other_traps = 0;
  event        entry_right, entry_wrong;

  always @(posedge clk) if (!dut_in_reset()) begin : follow_program
    if (`TRACE``_commits_ports_0_valid) begin
      if (`TRACE``_commits_ports_0_pc == GOOD_C) -> entry_right;
      if (`TRACE``_commits_ports_0_pc == BAD_C) -> entry_wrong;
      if (`TRACE``_storeCommit_fire)
        reports[int'(`TRACE``_storeCommit_address - REPORT_C)].push_back(`TRACE``_storeCommit_data);
    end
    if (`TRACE``_trap_ports_0_valid) begin
      if (!`TRACE``_trap_ports_0_interrupt && `TRACE``_trap_ports_0_cause == 1) access_faults++;
      else begin other_traps++; wrong($sformatf("trap cause %0d", `TRACE``_trap_ports_0_cause)); end
    end
  end

  function automatic bit reported(input int offset, input logic [31:0] want [$]);
    return reports.exists(offset) && reports[offset] == want;
  endfunction

  // ---- the run -----------------------------------------------------------------------------------------------

  int right_starts = 0, wrong_starts = 0;

  task automatic pulse_cpu_reset();
    cpu_reset <= 1;
    @(posedge clk);
    cpu_reset <= 0;
  endtask

  // Reset the processor in cycle `at` of the entry's second line, then wait for the entry's end.
  task automatic reset_in_line(input int at);
    do @(posedge clk); while (dut_in_reset() || !(`FETCH``_cmd_valid && `FETCH``_cmd_ready
                                                  && `FETCH``_cmd_payload_address == RESET_LINE_C));
    repeat (at - 1) @(posedge clk);
    pulse_cpu_reset();
    start_ends();
  endtask

  task automatic start_ends();
    fork begin
      fork
        begin @(entry_right); right_starts++; end
        begin @(entry_wrong); wrong_starts++; wrong("the entry's result after a reset"); end
        begin repeat (START_TIMEOUT_C) @(posedge clk); wrong_starts++; wrong("no start after a reset"); end
      join_any
      disable fork;
    end join
  endtask

  task automatic run_program();
    repeat (8) @(posedge clk);
    rst <= 0;
    for (int at = 1; at <= LAST_WORD_C; at++) begin
      reset_in_line(at);
      pulse_cpu_reset();
    end
    wait (reports.exists(0) && !in_flight);
  endtask

  initial begin : run
    fork
      run_program();
      begin repeat (TIMEOUT_C) @(posedge clk); wrong("the program did not end in time"); end
    join_any
    judge();
  end

  task automatic judge();
    automatic int lines = 0;
    for (int address = WALK_C; address < ROM_BANKS_END_C; address += 64)
      if (walked.exists(address) && walked[address] == 1) lines++;
    verdict("C1", bad_lines == 0 && lines == WALK_LINES_C);
    verdict("C2", bad_past == 0 && past_lines == 2 && access_faults == 2 && other_traps == 0
                  && reported(8, '{1, 1}) && reported(12, '{ROM_BANKS_END_C, ROM_LAST_WORD_C})
                  && reported(16, '{ROM_BANKS_END_C, ROM_LAST_WORD_C}));
    verdict("C3", strays == 0 && wrong_starts == 0 && right_starts == LAST_WORD_C
                  && reset_cycles.num() == LAST_WORD_C);
    verdict("C4", bad_sram == 0 && sram_lines >= 1 && reported(20, '{SRAM_RESULT_C}));
    verdict("C5", bad_reads == 0 && shared_lines.num() >= WALK_LINES_C / 2
                  && reported(4, '{WALK_SUM_C}));
    verdict("C6", bad_turns == 0 && turned == TURN_LINES_C && turns_to_sram == TURNS_C && turns_to_rom == TURNS_C
                  && least_rest == STRAIGHT_AFTER_C);
    $display("  %0d lines of the walk, %0d past the last bank, %0d of sram", lines, past_lines, sram_lines);
    $display("  resets in %0d cycles of a line, %0d right starts", reset_cycles.num(), right_starts);
    $display("  the bus read rom during %0d of these lines", shared_lines.num());
    $display("  %0d lines of sram and %0d of rom asked for %0d cycles after one of the other side", turns_to_sram,
             turns_to_rom, STRAIGHT_AFTER_C);
    $display("END");
    $finish;
  endtask
endmodule
