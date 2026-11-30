<!-- To open as a public issue on Mister-M-alt/FPGA-gPTP BEFORE pushing round 2 of PR #117.
     The branch's engine comment and the PR text cite it as #118, the next free number at 11:30 on 11-30.
     If it is opened under another number, replace "#118" in hdl/top/KL_gptp_engine.sv (one comment line),
     docs/HDL_DEVELOPER.md (one line) and the PR text: comments and docs only, no logic, no image change. -->

**Title:** A one-octet frame after an accepted Announce releases the Announce context while that Announce is still pending

**Body:**

Found in review of PR #117 (#116). Pre-existing: main `a96d11e` behaves the same. PR #117 does not change it, and states it as a known exception beside the release arm.

**Mechanism**

On a beat that is both SOF and EOF (a one-octet frame), the release countdown's arm in `hdl/top/KL_gptp_engine.sv` reads `ann_frame_capture_r` before the SOF assignment updates it. It therefore judges the one-octet frame by its predecessor's qualification.

After an accepted Announce, that flag is still set. A one-octet frame arriving after that Announce's event (two clocks after its EOF) and before its handler ends re-arms the countdown. Nothing cancels it, so the reservation is cleared three clocks later while the owner is still queued or running.

The parser accepts one-octet frames on this byte face by design: one counted drop, no event.

**Effect**

Behind a stalled dispatch, the owner is queued, then the one-octet frame, then a chasing Announce:

- the chaser is captured into the owner's frozen context;
- both commit;
- the owner's commit carries the chaser's path;
- the chaser is not counted as a drop.

With dispatch free, the window is the owner's handler latency, about 500 clocks in the engine suite. This breaks the single-owner rule of the frozen context (802.1AS-2011 10.3.10.2.1 and 10.3.11 qualify and apply each Announce from one coherent message). The next Announce repairs the state.

**Reach**

A parent that drops frames shorter than 9 octets ahead of the engine's receive face never presents a one-octet frame. The milan-fpga integration's tap does this, so it cannot show the defect.

**Candidate fix, not applied in #117**

Arm from the ending frame's own qualification, so that a one-octet frame arms nothing, for example `if (ann_frame_capture_r && !rx_sof_i)`. A one-octet frame never writes word 8, so it never needs its own release. A countdown already running from a predecessor still releases that predecessor's reservation.

Expected checks:

- a directed engine check: owner queued, a one-octet frame two or more idle clocks after its EOF, then a chaser; the chaser is one counted drop, one commit, the owner's path;
- the same check with dispatch free, inside the handler window;
- a mutation control for the new term;
- #116's phase 8q unchanged.
