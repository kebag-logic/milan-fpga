// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//! What both benches share: the verdicts, one register access with its judgement, and the window's identity.
//!
//! Included inside the bench module. `HOST is the path of its axi3_host. contract.svh, which run.py writes, has the
//! numbers and tables of the two generated contract headers under their names, BASE_C (the window's bus address),
//! MHZ_C (the clock the design was built for) and CHI_HOLES_C (addresses in the window that no block covers).

bit    held [string];              //! each check's verdict so far
string order [$];                  //! the checks in the order of their first judgement
string now = "";                   //! the check that runs
int    faults_before = 0;
int    told = 0;                   //! findings printed for this check
localparam int TOLD_C = 5;         //! a broken design has hundreds; the first ones say what is wrong

localparam int CHI_C   = BASE_C + CHI_BLK_CHI_OFFSET;
localparam int CSR_C   = BASE_C + CHI_BLK_CSR_OFFSET;
localparam int MBX_C   = BASE_C + CHI_BLK_MBX_OFFSET;
localparam int MOVER_C = BASE_C + CHI_BLK_MOVER_OFFSET;

//! The bounds, in clocks of `sys`: README.md has their derivation. They are not moved after a run.
localparam int SINGLE_C = 200;                          //! one access with nothing open before it
localparam int FIRST_C  = 2 * 514 + SINGLE_C;           //! the first one, while the registers are being filled
localparam int EIGHT_C  = 8 * SINGLE_C;                 //! the last of eight asked for at once

//! The bus's three kinds of burst, and the address of beat `n` in one of `beats` beats from `addr` on. A beat has
//! 1, 2 or 4 bytes for a `size` of 0, 1 or 2. Only the first beat of a burst may begin between two such places.
localparam logic [1:0] FIXED_C = 2'b00, RISING_C = 2'b01, WRAPPING_C = 2'b10;
function automatic logic [31:0] beat_addr(input logic [31:0] addr, input int beats, input logic [1:0] kind,
                                          input int n, input logic [1:0] size = 2'd2);
  automatic logic [31:0] bytes = 32'd1 << size;       // unsigned like the address, for the divisions
  automatic logic [31:0] whole = bytes * beats;
  case (kind)
    FIXED_C:    return addr;
    WRAPPING_C: return addr / whole * whole + (addr + bytes * n) % whole;
    default:    return n == 0 ? addr : addr / bytes * bytes + bytes * n;
  endcase
endfunction

localparam int LENGTHS_C [5] = '{2, 3, 5, 9, 16};       //! each bit of a burst's length alone, then all four

//! The bits of the bus that carry a beat of this size at this address.
function automatic logic [31:0] lanes(input logic [31:0] addr, input logic [1:0] size);
  automatic logic [31:0] bytes = 32'd1 << size;
  lanes = '0;
  for (int b = addr % 4; b < addr % 4 / bytes * bytes + bytes; b++) lanes[8 * b +: 8] = 8'hFF;
endfunction

function automatic void need(input bit ok, input string what);
  if (ok) return;
  held[now] = 1'b0;
  told = told + 1;
  if (told <= TOLD_C) $display("  %s: %s", now, what);
endfunction

//! Close the check before, whose answers must all have kept to the protocol, and begin `name`.
task automatic check(input string name);
  if (now != "") need(`HOST.faults == faults_before, $sformatf("%0d answers broke the protocol",
                                                              `HOST.faults - faults_before));
  `HOST.drop = 1'b1;               // what a failed check left open does not reach the next one
  repeat (2) @(posedge `HOST.aclk);
  #1 faults_before = `HOST.faults;
  `HOST.forget();
  now = name;
  told = 0;
  if (name != "") begin held[name] = 1'b1; order.push_back(name); end
endtask

//! Print every verdict and end the run. run.py takes no verdict from a run without the last line.
task automatic verdicts();
  check("");
  foreach (order[n]) $display("%s %s", order[n], held[order[n]] ? "PASS" : "FAIL");
  $display("END");
  $finish;
endtask

//! A read of one word that must give `want` in the bits of `mask`.
task automatic reads(input int addr, input logic [31:0] want, input string what, input logic [31:0] mask = '1);
  logic [31:0] got;
  `HOST.rd(addr, got);
  need((got & mask) === (want & mask), $sformatf("%s at %h reads %h, not %h", what, addr, got & mask, want & mask));
endtask

//! The longest wait since the check began, held against its bound.
task automatic bounded(input int bound, input string what);
  $display("  %s: longest wait, %s: %0d clocks of %0d", now, what, `HOST.longest, bound);
  need(`HOST.longest <= bound, $sformatf("%s waits %0d clocks", what, `HOST.longest));
endtask

//! Word `n` of the CHI block's directory, four for each block.
function automatic logic [31:0] directory(input int n);
  automatic int block = n / (CHI_DIR_STRIDE / 4);
  case (4 * (n % (CHI_DIR_STRIDE / 4)))
    CHI_DIR_REG_BLOCK:  return CHI_BLK_IDENT_TBL[block] << CHI_DIR_BLOCK_IDENT_LSB
                               | CHI_BLK_FEATURE_TBL[block] << CHI_DIR_BLOCK_FEATURE_LSB
                               | int'(CHI_BLK_IDENT_TBL[block] != CHI_BLK_MOVER_IDENT) << CHI_DIR_BLOCK_PRESENT_LSB;
    CHI_DIR_REG_OFFSET: return CHI_BLK_OFFSET_TBL[block];
    CHI_DIR_REG_BYTES:  return CHI_BLK_BYTES_TBL[block];
    default:            return 0;
  endcase
endfunction

//! The CHI block's words about itself, in the ARM's form with `streams` each way.
task automatic identity(input int streams);
  reads(CHI_C + CHI_REG_ID, CHI_MAGIC << CHI_ID_MAGIC_LSB | CHI_MAJOR << CHI_ID_MAJOR_LSB | CHI_MINOR, "CHI_ID");
  reads(CHI_C + CHI_REG_HOST, CHI_BUS_AXI4_LITE << CHI_HOST_BUS_LSB | CHI_CPU_ZYNQ_PS << CHI_HOST_CPU_LSB
                              | MHZ_C << CHI_HOST_CTRL_MHZ_LSB, "CHI_HOST");
  reads(CHI_C + CHI_REG_FEATURES, 0, "CHI_FEATURES");
  reads(CHI_C + CHI_REG_SHAPE, streams << CHI_SHAPE_STREAM_IN_LSB | streams << CHI_SHAPE_STREAM_OUT_LSB
                               | 1 << CHI_SHAPE_INTERFACES_LSB, "CHI_SHAPE");
  reads(CHI_C + CHI_REG_DIR_COUNT, CHI_N_BLOCKS, "CHI_DIR_COUNT");
  for (int n = 0; n < CHI_N_BLOCKS * CHI_DIR_STRIDE / 4; n++)
    reads(CHI_C + CHI_DIR_BASE + 4 * n, directory(n), "a word of the directory");
  reads(MOVER_C, 0, "the absent MOVER block");
endtask
