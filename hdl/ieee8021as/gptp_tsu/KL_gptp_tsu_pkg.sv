/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_gptp_tsu_pkg: the record in which KL_gptp_tsu tells when a gPTP event message left.
 */
package KL_gptp_tsu_pkg;

  typedef struct packed {
    logic        missed;       //! at least one record found no place in the queue just before this one
    logic        ok;           //! stamp_ns is a time; 0: the message left, but no time can be given
    logic [3:0]  msg_type;     //! messageType of the frame
    logic [15:0] sequence_id;  //! sequenceId of the frame
    logic [63:0] stamp_ns;     //! the PHC when the frame reached the wire; 0 without ok
  } gptp_tx_stamp_t;

endpackage : KL_gptp_tsu_pkg
