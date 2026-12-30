# `gptp_txts` - the gPTP egress timestamp closed loop

One live simulation containing the whole causal path from the engine's last
committed byte to the wire, grading the timestamp the plane returns against
the instant the pads actually launched the frame.

## Contents

- **[What is inside the loop](#what-is-inside-the-loop)** -- where each piece comes from, and which one is converted rather than written
- **[The two seams, and why the oracle is independent](#the-two-seams-and-why-the-oracle-is-independent)** -- the design reads the MAC's transmit stream, the oracle reads the pads
- **[Clocks](#clocks)** -- the product's ratio, the oscillator offset and the swept phase, and what is compressed instead
- **[What it proves, and what it does not](#what-it-proves-and-what-it-does-not)** -- the digital claim it carries, and the physical one it does not
- **[Running it](#running-it)** -- the command, its mutation arm, and the interpreter that re-converts the MAC

## What is inside the loop

| Piece | Where it comes from |
|---|---|
| gPTP engine | the pinned `gptp-processor` submodule, unmodified |
| plane, ledger, launch observer | `hdl/ieee8021as/gptp_plane/`, unmodified |
| PHC | `hdl/ieee8021as/ptp_timestamp/timestamp_counter.sv` |
| merge in front of the MAC | `hdl/ieee17221/adp/adp_tx_arbiter.sv`, the product mux |
| link guard | `hdl/common/KL_link_guard.sv`, at a bench-scaled settle |
| MAC transmit chain | CONVERTED from the product's own migen source by `sw/litex/gen_mac_tx_model.py` |

The converted chain is both `mac_tx_cdc` halves, the `last_be` conversion and
the loopback mux, the store-and-forward `tx_sf`, `LiteEthMACCore` with
preamble, FCS, padding and width conversion, the inter-frame gap stage and
the PHY transmit register stage, in the product's own shadow clock domains.
`make` regenerates it and refuses a stale artifact before compiling anything:
with the pinned LiteX interpreter it is re-converted and compared byte for
byte, and without it the artifact is still compared against the `MilanMAC`
source region it came from, its recorded pins and its own bytes.

That is one half of the claim. The other half - that the conversion BEHAVES
like the source - is `sw/litex/test_gptp_tx_timestamp.py`, in the LiteX
simulation aggregate: it drives one fixed stimulus through this artifact
(`pad_trace_main.cpp`, built by `make padtrace`, the chain alone) and the
same stimulus through the migen objects themselves, and requires the two pad
traces to agree frame for frame, octet for octet and gap for gap.

## The two seams, and why the oracle is independent

The launch observer under test reads `phy.sink` - the product connection,
exported from the converted chain. The harness's oracle reads the PADS,
counts octets there itself, and takes the reference launch instant from PHC
samples it collected at the plane's own clock edges. It never reads the
design's computed t1 and never adjusts anything to reach an expected answer,
so a dropped register stage moves the answer by a whole clock period instead
of being absorbed.

## Clocks

125 MHz at the wire, 100 MHz at the MAC system side, 50 MHz at the plane -
the product's shape, so the egress correction this bench grades is the
product's own 426 ns. The wire clock carries a relative frequency offset at
the declared 200 ppm envelope and the system clock's phase is swept, because
the two domains are independent oscillators in the product and a bench that
held their phase still would sample one value of the dominant error term and
report it as the mean. The engine's own timers are generated for a faster
second so a protocol run fits in a simulation; no timestamp arithmetic
changes with that.

`make run-mii` builds the same harness over the MII stages of the same chain
(#829): 25 MHz at the wire, one octet per two clocks, and an oracle that reads
the nibbles on four-bit pads and takes its alignment from the delimiter. It
runs twice, with the MAC system side at 80 MHz and at 100 MHz, because that
fault's report left the system clock's part open. The correction it grades is
3770 ns, derived in
[GPTP_PLANE.md](../../../docs/design/GPTP_PLANE.md#the-100-mbs-mii-shape).

`make run` also runs `--torn-reinit`: a manual reinit lands while a peer
response is mid-egress, at twelve beat positions. The fence must tear a frame,
each case must end in one episode, and the next exchange must reach the pads.
On the switch build the same mode is an expected failure owed to #1058: the
live switch's transmit wiring loses the next exchange, and a pass is refused.

Every run also steps the PHC inside our own answer to a peer's request (#1337),
by software's way (a settime) and by the servo's (an adjust). The step comes at
ten times after the request, in the clock of the request's first beat, in the
clock in which the engine takes the arrival time, and once while three requests
wait. An answer that the step falls into must stay without its Follow_Up; every
other one must be complete and true. Eight controls plant a wrong mark.

`make step-sweep` puts that step at every clock, from before the request's first
beat to behind the launch, for one request and for three directly after one
another. The marks move in single clocks, so a wrong one can be wrong in one
clock only. Eight parts share the clocks and run side by side, and the first
wrong case ends its part. Four controls plant such marks. The default target
runs it once, on the 1 Gbit/s shape.

`make run-switch` builds the AX7101's switching chain (#1032), deferred to
#1058 and in no shipping image: the plane and
observer armed to switch, once at GMII and once at MII. Its plane adds the
AX7101's egress latency at each shape, 219 ns at GMII and 568 ns at MII, and
the oracle subtracts the one in force. So an egress pair applied from the
other shape moves the mean by 349 ns, and its control
(`switch_mii_egress_unapplied`) fails the bias check.

At GMII the switch build also runs `--old-answer` (#1347). Our answer waits
behind other traffic when the link goes down, and leaves after it is back. The
peer's next request carries the same sequenceId, so the old answer's result can
meet the new answer. The new answer's Follow_Up must be true, at eight distances
between the two. It may be missing only when the results meet. The run prints how
often they met. Its control (`barrier_leaves_the_waiting_entries`) lets the old
frame keep its time.

## What it proves, and what it does not

It proves the reconstruction is the launch: every frame inside the published
digital bound, a mean inside one nanosecond over two hundred phase-varied
frames (1.754 ns on the MII shape, whose limit adds what the declared wire-clock
offset leaves over the longer interval), and the same answer whether the frame
left an empty MAC or queued behind other traffic. It measures the retired
capture in the same run and prints how far ahead of the launch it was, isolated
and queued, which is the defect as a number.

It proves nothing physical. No measured PHY latency, no pad clock-to-out, no
cable, no silicon. Its reference plane is the registered GMII launch edge,
and the physical terms belong to the qualification issues that own them.

## Running it

    make -C tb/verilator/gptp_txts

The default target runs the suite on both shapes and then `mutants.py`, which
plants one defect at a time - the observation point, each register-stage term
of the correction, the measured cycle distance, and on the MII shape the
one-octet-per-clock reading of #829, the first-symbol term, the transmit tick,
the measured cycle distance again and the history guard at three values - and
requires the suite to notice, restoring the exact source afterwards. It then
removes the two binaries, because each holds its shape's last defect.

    MILAN_LITEX_PYTHON=/path/to/litex/python make -C tb/verilator/gptp_txts

names the interpreter that can re-convert the chain. Without it the suite
still runs and still checks the artifact, and says which level it checked.
