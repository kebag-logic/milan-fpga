/*
 * SPDX-FileCopyrightText: 2026 Kebag Logic
 * SPDX-License-Identifier: CERN-OHL-W-2.0
 */
/*
 * KL_media_if_latency_pkg: the delays of the media interfaces, each computed from the parameters of its interface.
 *
 * All interfaces of a clock domain share one media event (KL_media_domain_event): the instant at which a frame starts
 * at the pins. The delays here are counted from it, so a new interface brings its own delays and no second loop.
 *
 * Marker latency  From the start of a frame at the pins to the strobe that closes this frame at the capture crossbar.
 *                 The strobe less this latency is the frame's own instant (IEEE 1722-2016 4.3.5). It has three terms:
 *                   the bits up to the last bit of the closing pair,
 *                   the front end's write into its FIFO,
 *                   the FIFO's read side: 4 to 5 datapath clocks, 4.5 on average.
 *                 Each term is rounded to 1 ns.
 * Closing pair    The pair of a frame that reaches the crossbar last. On a TDM bus it is the last pair the crossbar
 *                 keeps, which on a wide bus stands inside the frame (pair 3 of 16 on TDM32). With an I2S pair
 *                 beside the bus (KL_pair_blend) it is the I2S pair, because KL_aaf_capture_i2s delivers a pair when
 *                 its frame has ended. Closed on a TDM pair, the frame would hold the I2S pair of the frame before.
 * Capture         From the media tick to a pair's samples: the longest wait for the tick and the walk over the slots.
 *                 The talkers build their fixed delay from them (Milan v1.2 5.3.7.6; IEEE 1722-2016 10.7, Eq. 14).
 * Out-lead        The number of frames between a read for the render side and the frame that presents it at the pins.
 *
 * docs/design/TIME_SYNC.md and docs/design/MEDIA_CLOCK_FOLLOWING.md show where the delays are used.
 */

`default_nettype none

package KL_media_if_latency_pkg;

  localparam longint NS_PER_S_C = 64'd1_000_000_000;

  //! n periods of a clock of hz, in ns, rounded to the nearest
  function automatic longint cyc_ns(input longint n, input longint hz);
    return (n * NS_PER_S_C + hz / 2) / hz;
  endfunction

  //! the same for half periods
  function automatic longint half_cyc_ns(input longint halves, input longint hz);
    return (halves * NS_PER_S_C + hz) / (2 * hz);
  endfunction

  //! the TDM pair that closes a frame, when the crossbar keeps frame_pairs of them
  function automatic int close_pair(input int frame_pairs);
    return frame_pairs - 1;
  endfunction

  //! the crossbar's slot whose strobe closes a frame. With an I2S pair beside the bus, that pair has slot 0
  function automatic int close_slot(input int frame_pairs, input int blend);
    return (blend != 0) ? 0 : close_pair(frame_pairs);
  endfunction

  //! the closing pair comes from the I2S front end: an interface without TDM slots, or an I2S pair beside the bus
  function automatic bit close_is_i2s(input int tdm_slots, input int blend);
    return (tdm_slots == 0) || (blend != 0);
  endfunction

  //! bit periods from the start of a frame to the edge that samples the last bit of pair k (slots 2k and 2k + 1). The
  //! first slot begins data_delay bits after the start
  function automatic longint pair_end_bits(input int k, input int word_bits,
                                           input int data_delay);
    return 64'd2 * (longint'(k) + 64'd1) * longint'(word_bits) + longint'(data_delay) - 64'd1;
  endfunction

  //! marker latency, ns
  //!   mark_bits   pair_end_bits() of the closing pair
  //!   bit_hz      bit clock of the bus
  //!   wr_hz       clock that writes the front end's FIFO
  //!   wr_cyc      its clocks from the last bit of a pair to the write: 1 for a TDM front end, 5 for the I2S one
  //!   axis_hz     datapath clock, which reads the FIFO
  function automatic longint mark_lat_ns(input longint mark_bits, input longint bit_hz,
                                         input longint wr_hz, input longint wr_cyc,
                                         input longint axis_hz);
    return cyc_ns(mark_bits, bit_hz) + cyc_ns(wr_cyc, wr_hz) + half_cyc_ns(9, axis_hz);
  endfunction

  //! ns from the start of a frame to the first bit of slot k at the pins
  function automatic longint slot_msb_ns(input int k, input int word_bits,
                                         input int data_delay, input longint bit_hz);
    return cyc_ns(longint'(k) * longint'(word_bits) + longint'(data_delay), bit_hz);
  endfunction

  //! Datapath clocks from the media tick to the strobe of pair slot k (KL_chan_map_capture). Before slot 0: the tick's
  //! register, the start of the walk, lb_pairs + 1 clocks for the loopback queues, the strobe's register.
  //! Then gap_cyc + 2 clocks a slot.
  function automatic longint walk_pair_cyc(input int lb_pairs, input int gap_cyc, input int k);
    return 64'd4 + longint'(lb_pairs) + (longint'(gap_cyc) + 64'd2) * longint'(k);
  endfunction

  //! Longest wait of a closed frame for its media tick, in datapath clocks: the distance of two ticks, rounded up, and
  //! one clock for its phase. A frame waits that long when it closes on a tick that takes an older frame
  function automatic longint age_max_cyc(input longint axis_hz, input longint fs_hz);
    return (axis_hz + fs_hz - 1) / fs_hz + 64'd1;
  endfunction

  //! ns from a read for the TDM render lane to the serializer. `rank` is the lane's place among the interfaces the
  //! render queue serves. In datapath clocks:
  //!   (rank + 1) x streams x pairs + 3   the queue's reads up to and with this lane, and its tick
  //!   1                                  the render crossbar
  //!   slots + 2                          the slots into the serializer's bank, and the frame into its FIFO
  //! then 3 serializer clocks for the crossing, or at the longest 6 and one datapath clock.
  function automatic longint out_pipe_ns(input int rank, input int streams, input int pairs,
                                         input int slots, input longint axis_hz,
                                         input longint ser_hz, input bit longest);
    return cyc_ns((longint'(rank) + 64'd1) * longint'(streams) * longint'(pairs) + 64'd3 +
                  64'd1 + longint'(slots) + 64'd2 + (longest ? 64'd1 : 64'd0), axis_hz) +
           cyc_ns(longest ? 64'd6 : 64'd3, ser_hz);
  endfunction

  //! Out-lead in whole frames. The read for frame n comes ev_lat_ns after the start of frame n and needs pipe_ns to the
  //! serializer, which takes it at the next start of a frame. That is frame n + out_lead_frames, so the read must
  //! fetch the samples of that frame
  function automatic int out_lead_frames(input longint ev_lat_ns, input longint pipe_ns,
                                         input longint fs_hz);
    return int'(((ev_lat_ns + pipe_ns) * fs_hz + NS_PER_S_C - 1) / NS_PER_S_C);
  endfunction

  //! 1 if every delay from pipe_min_ns to pipe_ns leads to the same frame, with guard_ns to spare on both sides
  function automatic bit out_lead_ok(input longint ev_lat_ns, input longint pipe_min_ns,
                                     input longint pipe_ns, input longint fs_hz,
                                     input longint guard_ns);
    longint k = longint'(out_lead_frames(ev_lat_ns, pipe_ns, fs_hz));
    return ((ev_lat_ns + pipe_min_ns - guard_ns) * fs_hz >= (k - 1) * NS_PER_S_C) &&
           ((ev_lat_ns + pipe_ns + guard_ns) * fs_hz <= k * NS_PER_S_C);
  endfunction

endpackage : KL_media_if_latency_pkg

`default_nettype wire
