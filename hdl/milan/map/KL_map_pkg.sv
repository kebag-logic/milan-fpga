// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// KL_map_pkg: the types between KL_chan_maps and milan_datapath.
// Types that the control face shares are in KL_mbx_pkg.
package KL_map_pkg;
  //! software's write to a map: a pulse, and what stands in CHMAP_SEL and CHMAP_WORD (0x904, 0x908)
  typedef struct packed {
    logic        en;    //! one clock
    logic        side;  //! 1: output maps, 0: input maps
    logic  [5:0] addr;  //! a cluster of the inputs, or stream * 8 + channel of the outputs
    logic [15:0] data;  //! the word as docs/CHANNEL_MAP_64.md has it
  } map_csr_wr_t;

  //! one write to the render crossbar's map RAM
  typedef struct packed {
    logic       p;     //! one clock
    logic [5:0] addr;  //! the place in the RAM
    logic [7:0] word;  //! {mapped, 0, stream[2:0], channel[2:0]}
  } map_render_wr_t;

  //! one write to the capture crossbar's map RAM
  typedef struct packed {
    logic        p;     //! one clock
    logic  [5:0] slot;  //! stream * 8 + channel
    logic [12:0] word;  //! {enable, half, source[2:0], index[7:0]}
  } map_capture_wr_t;

  //! what the maps are doing
  typedef struct packed {
    logic boot_busy;  //! from the reset until both crossbars hold the maps
    logic txn_open;   //! a transaction on the edit face is open
    logic live_wr_p;  //! one clock: an edit changed a map, whoever asked for it but KL_map_records' restore
  } map_state_t;
endpackage : KL_map_pkg
