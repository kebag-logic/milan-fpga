#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""
endstation_builder.py - declarative Milan End-Station builder.

One YAML definition drives gateware arguments, the AEM model, lwSRP tables,
the protocol-processor memory reservation, and human-readable build plan. Generated
artifacts stay per configuration so concurrent board builds never exchange
shape or identity data.

Outputs under OUTDIR/<config-stem>/:

  soc_params.json        arguments for sw/litex/milan_soc.py
  aem_overlay.json       descriptor-model input
  aecp_aem_rom.svh       review-only descriptor representation
  lwsrp_table.json/.svh  reservation math and CSR reset values
  platform_shape.json    protocol-processor DRAM reservation
  build_plan.md          derived capabilities and resource estimate
  gptp_ucode.hex         fabric time-sync program when enabled
  gen/adp_shape_defaults.svh
                         per-config RTL shape include

With --write-fragment, the matching per-board sweep fragment is refreshed.
With --write-rtl, the selected configuration also takes ownership of the
tracked ADP shape include. Product identity is carried by the AEM image that
the SoC build pairs with its bitstream.

Input schema: kebag-logic/milan-endstation-config, version 1.2.x. Schema 1.2
added only optional keys (the `names:` block, entity.locale, entity.vendor_oui
and entity.entity_capabilities), each defaulting to the value every image
before it carried, so a 1.1.x config is accepted unchanged. See the annotated
configs/endstation_*.yaml examples and README-parameters.md.

Usage:
  python3 sw/builder/endstation_builder.py configs/endstation_arty_current.yaml
  python3 sw/builder/endstation_builder.py <cfg.yaml> -o <outdir>
  python3 sw/builder/endstation_builder.py <cfg.yaml> --write-fragment
  python3 sw/builder/endstation_builder.py <cfg.yaml> --write-rtl
  python3 sw/builder/endstation_builder.py <cfg.yaml> --placement split

The product software contract is cacheless RV32 bare metal with the fabric
plane as the sole gPTP owner. Configurations outside that contract are refused
before any output is written.

One target is not an FPGA product: board.target host, the descriptor-only
host profile (#983, HOST_TARGET). Its config feeds the descriptor generators
(emit_aem_overlay, the AEM image, the firmware's adp_entity.py, aecp_entity.py
and srp_entity.py) for a board that runs the split control firmware on the
mailbox model, its gPTP owner that board's own PHC. build() refuses it: it has
no gateware to write.
"""

import argparse
import ast
import hashlib
import importlib.util
import json
import re
import runpy
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover
    sys.exit("endstation_builder: PyYAML required (python3 -m pip install pyyaml)")

#: Every path in this module is a `Path`. The two places a `str` crosses out
#: of it are named where they happen: `cfg["source"]` (serialised into every
#: generated artifact) and the `{label: path}` map `build()` returns, which
#: `test_builder.py` hands straight to `subprocess.run` and to `json.loads`.
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent

# Keep the capture receipt's hashed recipe as the single clock authority. It
# is run by its path: tb/ is a namespace package, so a regular `tb` package
# anywhere on sys.path would win an import of it.
BAREMETAL_CLK_HZ = runpy.run_path(ROOT / "tb/verilator/nvm_capture_cpu/recipe.py")["CPU_HZ"]
sys.path.insert(0, str(ROOT))

SCHEMA_ID = "kebag-logic/milan-endstation-config"
SCHEMA_MAJOR = "1"
EUI64_MAX = (1 << 64) - 1
MAC48_MAX = (1 << 48) - 1


def _repo_relative(path: Path) -> str:
    """`path` written the way every generated artifact names its inputs.

    A `str`, and deliberately so: this is what becomes `cfg["source"]`, which
    is serialised into soc_params.json, into the `//  Source      :` banner of
    every emitted include and into the build plan, and is matched character
    for character by check_entity_shape.py and by test_builder's
    tracked-config lookup. A `Path` there would render the same today and
    raise on the first `json.dump`.

    A path INSIDE the tree is named relative to the repository root, which is
    what the tracked configs produce. A path outside it - test_builder builds
    ~20 throwaway variants under /tmp - keeps its absolute form rather than
    the `../../tmp/...` walk-up `os.path.relpath` used to emit: an absolute
    path says where the config was without depending on where the builder ran.
    """
    absolute = path if path.is_absolute() else Path.cwd() / path
    if absolute.is_relative_to(ROOT):
        return str(absolute.relative_to(ROOT))
    return str(absolute)

OVERLAY_SCHEMA_ID = "kebag-logic/aem-overlay"
OVERLAY_SCHEMA_VERSION = "2.2.0"     # 2.x: per-stream STREAM_PORT layout
                                     # 2.1: role-tagged cluster pools +
                                     #      per-cluster object_name (D8/D10)
                                     # 2.2: the "adp" identity block - the
                                     #      Table 7-2 fields the descriptor
                                     #      image must repeat
                                     # (schema 1.2's "names" block and
                                     # entity "locale" appear only when a
                                     # config declares them, so 2.2 stands)

LWSRP_SCHEMA_ID = "kebag-logic/lwsrp-table"
LWSRP_SCHEMA_VERSION = "1.0.0"       # 1.x: SR class + 0x680 resets + rows

PLATFORM_SCHEMA_ID = "kebag-logic/platform-shape"
PLATFORM_SCHEMA_VERSION = "2.0.0"    # 2.x: gateware DRAM reservation only

# Base EUI-64 prefix for hash-derived entity_model_id values, and the default
# of the schema 1.2 `entity.vendor_oui` key (derive_model_id). Changing it,
# here or by declaring the key, re-identifies every hash-derived model - never
# change it casually.
MODEL_ID_OUI = 0x001BC5              # Kebag Logic vendor OUI (00-1B-C5)
MODEL_ID_HASH_BITS = 40              # EUI-64 bits taken from the sha256 under a 24-bit OUI
#: The vendor prefix widths a hash-derived entity_model_id may be folded under:
#: an IEEE RA MA-L assignment's 24-bit OUI (the hash fills 40 bits) or an MA-S
#: assignment's 36-bit OUI-36 (the hash fills 28). `entity.vendor_oui` is the
#: one or the other by its digit count: up to 6, or 9.
MODEL_ID_PREFIX_BITS = (24, 36)

#: The singleton object_names a config may declare (schema 1.2 `names:`),
#: with the literal each descriptor carries when it does not. IMPORTED from
#: the descriptor layer that writes them, so the accepted keys and their
#: defaults have one owner (avdecc/aem_descriptors.py).
sys.path.insert(0, str(ROOT / "avdecc"))
from aem_descriptors import MAX_STREAM_FORMATS, OBJECT_NAMES, UINT32_MAX  # noqa: E402

#: CLOCK_SOURCE object_name by source type, and the `names.clock_sources`
#: keys a config may declare (schema 1.2). This builder owns these literals:
#: _overlay_clock_sources writes them into the overlay the image is built
#: from. `stream` names the per-AAF-listener INPUT_STREAM source #629
#: restored (#389 had retired it): one name for every listener, numbered
#: " <k>" after it when the shape has more than one listener.
CLOCK_SOURCE_NAMES = {"internal": "Internal", "crf": "CRF Clock",
                      "stream": "Stream Clock"}
#: The `clocking.media_clock_sources` word each `names.clock_sources` key
#: names. Only `stream` differs: the config asks for `input_stream` sources.
CLOCK_SOURCE_NAME_KEY_SOURCE = {"internal": "internal", "crf": "crf",
                                "stream": "input_stream"}
#: The CLOCK_SOURCE index order, by class (#629 decision D1 = L1): INTERNAL,
#: then the CRF sink's source, then one source per AAF listener in
#: STREAM_INPUT order. An absent class takes no index, so where INTERNAL and
#: CRF are both declared CRF is index 1 and AAF listener k is index 2 + k.
CLOCK_SOURCE_CLASS_ORDER = ("internal", "crf", "input_stream")

#: An AEM string field (1722.1-2021 7.2): 64 octets of UTF-8, with no NUL
#: when the text fills it. cstr() truncates on the encoded bytes, so a longer
#: declaration would be served cut, possibly through a character.
AEM_STRING_BYTES = 64

CLUSTER_POLICIES = ("cap-at-interface", "cluster-per-stream-channel",
                    "role-pools")

#: D8 cluster ROLES. Every AUDIO_CLUSTER the builder emits carries one, and
#: the role is what names it (D10: "Input"/"Output" x N told a controller
#: nothing - a Hive operator could not tell the pilot tone from a dead TDM
#: slot from a loopback lane). The role is a MODEL fact derived from the
#: platform declaration, never a hardcoded pool:
#:   physical - a routed audio-interface channel (audio_interface.
#:              physical_channels, per direction). ZERO is a legal and
#:              important value: the AX7101 platform ships _connectors = []
#:              (sw/litex/platforms/alinx_ax7101.py), so milan_soc.py leaves
#:              i2s_pads = None and drives i_i2s_sdout_i = 0, and the TDM
#:              pins are tied off in the wrapper too ("neither board has a
#:              TDM header today", sw/litex/milan_soc.py) - the board has no
#:              audio input AT ALL and a "TDM16" physical pool on it would be
#:              an advertisement the fabric cannot back.
#:   virtual  - a cluster past the physical width under the legacy policies
#:              (wire-truth rule: extra stream channels are virtual, missing
#:              physical channels render 0).
#:   pilot    - the KL_tone_gen pilot, one cluster per talker port (D8).
#:   loopback - a RECEIVED stream channel offered back as a talker source
#:              (D8's stream-loopback lane; same media-clock domain, so
#:              coherent). On a board with no audio input this is the only
#:              source that can give a talker per-channel-distinct audio.
#:   unrouted - the one mono cluster of a STREAM_PORT_INPUT that owns no
#:              physical render channel (#584): Milan v1.2 5.3.3.8 requires
#:              at least one AUDIO_CLUSTER in every Stream Port Input. It
#:              projects onto no render key, so a mapping to it is stored,
#:              returned and saved and changes no route. No input mapping
#:              steers the loopback lane (its feed is the depacketizer
#:              clone), so no input cluster is named for it.
CLUSTER_ROLES = ("physical", "virtual", "pilot", "loopback", "unrouted")

#: audio_interface.cluster_mapping.render_ports (#584): which STREAM_PORT_INPUTs
#: own the physical render channels under role-pools. `every` is D8's model and
#: the default; `first` binds every one of them to STREAM_PORT_INPUT 0's
#: clusters, in order.
RENDER_PORTS = ("every", "first")

#: role -> AUDIO_CLUSTER object_name template (D10). {n} is the index WITHIN
#: the role segment; the physical/virtual names carry the interface label so
#: "TDM16 In 3" reads as the wire it is.
IFACE_LABEL = {"i2s_philips": "I2S", "tdm8": "TDM8", "tdm16": "TDM16",
               "tdm32": "TDM32", "aes3": "AES3", "spdif": "S/PDIF",
               "usb_audio": "USB"}


class ConfigError(Exception):
    """Raised for any config that violates the schema or board physics."""


# ------------------------------------------------------------------ tables --
# Board physical truth (cross-checked against configs; the config carries the
# values so the emitted argv is reviewable, the table rejects impossibilities).
BOARDS = {
    "arty": dict(
        part="xc7a100t",                     # Arty A7-100 (FPGA_PARTS)
        phy="mii-100", link_mbps=100,
        sys_clk_hz_default=100_000_000,      # milan_soc.py --sys-clk-freq default
        gmii_knobs=False,                    # --gtx-tx-invert is a GMII fix
        eth_ports=(),                        # single PHY: no --eth-port choice
    ),
    "ax7101": dict(
        part="xc7a100t",
        phy="gmii-1g", link_mbps=1000,
        sys_clk_hz_default=100_000_000,
        gmii_knobs=True,
        eth_ports=("e1", "e2"),              # e2 = ship port since 2026-07-22
    ),
}

#: Each FPGA part a board can carry, and the hard application processor
#: beside its fabric: None for a PL-only part, the processor for an SoC FPGA.
#: On an SoC FPGA that processor is the image's one control host, and the
#: image instantiates no soft-core CPU (NFR-SCOUT-02; check_control_hosts).
#: Closed on purpose: a part missing here is refused, so a new SoC FPGA cannot
#: pass as PL-only by omission. Gate 43 holds milan_soc.py's --board and
#: --fpga-part choices to BOARDS and this table.
FPGA_PARTS = {
    "xc7a100t": None,           # Artix-7: the AX7101 and the Arty A7-100
    "xc7a200t": None,           # Artix-7: the AX7101's FBG484 variant (--fpga-part, #911)
    "xc7z020": "Cortex-A9",     # Zynq-7020: no board here builds it yet
}

#: THE HOST PROFILE (#983): a DESCRIPTOR-ONLY target, outside BOARDS on
#: purpose. Its entity runs the split placement's control firmware as a host
#: program on the mailbox model (sw/firmware/ctrl/host/mbx_model.c) of another
#: board, whose gPTP owner is that board's own PHC, not this repository's
#: fabric plane. It feeds the same descriptor generators (emit_aem_overlay,
#: the AEM image, the firmware's adp_entity.py, aecp_entity.py and
#: srp_entity.py) through the same stream, clocking, format and model-id
#: checks; it elaborates no gateware, so build() refuses it by name and no
#: FPGA table here (BOARDS, INTERFACES, SOC_DEFAULTS, the engine pins) admits
#: it. A product configuration's one gPTP owner stays the fabric plane (#259):
#: an FPGA target that names a gptp_owner is refused (_load_board).
HOST_TARGET = "host"
#: board.gptp_owner: who owns gPTP time on a host-profile board. One value:
#: that board's PHC, steered by its own gPTP program.
HOST_GPTP_OWNERS = ("host-phc",)
#: board.constraints a host profile declares: the port's rate (SRP's class A
#: ceiling, Milan v1.2 5.6) and its shaper queue count (srp.class_queue's
#: bound), defaulting as every board's does.
HOST_CONSTRAINTS = ("link_mbps", "num_queues")
HOST_LINK_MBPS = (100, 1000)
#: The audio interface families a host profile may declare: what that board's
#: media program moves samples through, never a fabric front-end. Each takes
#: its channel width from the config (audio_interface.channels), as a USB
#: Audio Class 2 function is configured, not from a fixed bus width.
HOST_INTERFACES = {
    "usb_audio": dict(word_bits=(16, 24, 32), rtl="host"),
}
#: The gptp: keys a host profile must state: the Announce dataset its own
#: gPTP program sends and the port number it announces from. The
#: AVB_INTERFACE descriptor repeats them (IEEE 1722.1-2021 7.2.8), and there
#: is no engine in this tree to read them from, so none takes a default.
HOST_GPTP_STATED = ("priority1", "priority2", "clock_class", "clock_accuracy",
                    "offset_scaled_log_variance", "log_sync_interval",
                    "log_announce_interval", "log_pdelay_interval",
                    "port_number")

# Physical audio interfaces (item-4 subtask). channels = per direction.
# `rtl` says how far the fabric has got for this kind:
#   present - front-end RTL AND the milan_datapath/milan_soc plumbing exist
#             (i2s_philips: KL_i2s_playback / aaf_talker_i2s; the tdm family:
#             KL_tdm_capture -> KL_aaf_packetizer, milan_soc.py
#             --audio-interface)
#   serdes  - the ser/des RTL exists and is TB-proven, but the datapath
#             generate + the --audio-interface value do not (yet) carry it.
#             That is the AES3/S-PDIF state since 2026-07-26: KL_aes3_rx +
#             KL_aes3_tx implement the whole biphase-mark transport and
#             tb/verilator/aes3 proves it, so the config SELECTS the family
#             member and its SV parameters (emit_interface_params below);
#             only the SoC wiring is still a planned mark.
INTERFACES = {
    "i2s_philips": dict(channels=2,  word_bits=(16, 24),     rtl="present"),
    "tdm8":        dict(channels=8,  word_bits=(16, 24, 32), rtl="present"),
    "tdm16":       dict(channels=16, word_bits=(16, 24, 32), rtl="present"),
    "tdm32":       dict(channels=32, word_bits=(16, 24, 32), rtl="present"),
    "aes3":        dict(channels=2,  word_bits=(16, 20, 24), rtl="serdes",
                        consumer=0),
    "spdif":       dict(channels=2,  word_bits=(16, 20, 24), rtl="serdes",
                        consumer=1),
}

#: The AES3/S-PDIF family (hdl/ieee1722/aaf/KL_aes3_rx.sv + KL_aes3_tx.sv).
#: ONE core serves both transports: CONSUMER_P picks the channel-status
#: dialect (0 = AES3-2009 professional, 1 = IEC 60958-3 consumer) and nothing
#: else. UI_PER_FRAME_C is the transport's own arithmetic: 2 subframes x 32
#: cells x 2 unit intervals, so the serial clock is
#: sampling_rate_hz * 128 * OVERSAMPLE_P.
AES3_RX_MODULE = "KL_aes3_rx"
AES3_TX_MODULE = "KL_aes3_tx"
AES3_UI_PER_FRAME = 128           #: unit intervals per AES3 frame (2 subframes)
AES3_OVERSAMPLE = 4               #! clk_audio_i cycles per UI (KL_aes3_tx default)
AES3_LOCK_BLOCKS = 2              #: clean 192-frame blocks before locked_o
AES3_BLOCK_FRAMES = 192           #: AES3-2009 4.3 channel-status block

# SoC-glue policy defaults (overridable via the optional `soc:` section).
# These mirror today's ship recipe = sw/litex/sweep.sh BASE (design flags).
SOC_DEFAULTS = dict(
    cpu="vexiiriscv",
    cpu_count=1,
    software_profile="baremetal",
    xlen=32,
    full=True,
    timing_opt=True,
    # The product profile is cacheless.
    scala_args=[],
)

# What the RTL supports TODAY (milan_datapath.sv). Anything beyond validates
# but lands in the plan as "planned", never as an error (builder contract).
RTL_TODAY = dict(
    max_aaf_listeners=1,
    max_talkers=1,
    crf_sink=True,
    interfaces={"i2s_philips", "tdm8", "tdm16", "tdm32"},
    render_channels=2,          # wire-truth rule: extra stream chans virtual
    sampling_rates={48000},
)

CRF_FORMAT_DEFAULT = "0x041060010000BB80"     # CRF AUDIO_SAMPLE 48k, gen_aem_store
# ^ Milan 7.3.2 Table 7.1 (PDF-verified): v=0, subtype 4 (CRF), type 1
#   (CRF_AUDIO_SAMPLE), timestamp_interval 96, timestamps_per_pdu 1, pull 0,
#   base_frequency 48000 -> ATDECC format string 0x041060010000BB80. Used for
#   BOTH the CRF sink (Milan 7.2.2) and the CRF output (Milan 7.2.3).
# Milan v1.2 5.3.3.4: the default is also the listener minimum.
BUFLEN_DEFAULT_NS = 2126000

# --------------------------------------------------------- lwSRP constants --
# Item-4 emitter: the lwSRP (802.1Q MSRP/MVRP) reservation table. The config
# was the single source of truth for what had been hand-written twice -
# hdl/ieee8021q/srp/lwsrp_pkg.sv (SR class + timers + bandwidth math) and the
# 0x680 CSR reset defaults in hdl/common/csr/milan_csr.sv.
# THE PACKAGE IS DELETED (2026-08-12) with the engine that compiled it. What
# survives is the 0x680 half: milan_csr.sv still `include-s the generated
# gen/lwsrp_csr_defaults.svh and still serves those words to software, so
# test_builder gate 18a still parses milan_csr and asserts the emission
# agrees. The SR-class / timer / bandwidth constants below now have no RTL
# comparand at all; they are held to the CLAUSE instead (gate 18b's Milan
# 4.3.3.2 worked examples), which is the only honest check left for them.

#: SR classes. Milan v1.2 §5.6 defines class A only for a Milan end station;
#: the table is keyed so a class-B RTL round has somewhere to land.
SRP_SR_CLASSES = {
    "A": dict(class_id=6, priority=3, intervals_ps=8000),
}
SRP_RANK = 1                      #: PriorityAndRank rank bit (emergency = 0)
AVTP_AAF_HDR_BYTES = 24           #: IEEE 1722-2016 Fig 26 AAF AVTPDU header
AAF_SAMPLE_OCTETS = 4             #: AAF format INT_32BIT (§7.3.5)
L2_HDR_BYTES = 18                 #: DA 6 + SA 6 + VLAN 4 + EtherType 2
#: MILAN v1.2 4.3.3.2 Table 4.4's mandated trailing octet. The table reads
#: MaxFrameSize = 24*N + 24 + 1 for AAF PCM32 48 kHz and its own note explains
#: why the byte is there: "One more byte is added to take the fact into
#: account, that the sampling clock of the PAAD may be a bit faster than the
#: nominal frequency". It is a DECLARATION headroom, not a byte on the wire -
#: so it belongs to max_frame_bytes and never to l2_frame_bytes.
MILAN_TSPEC_HEADROOM_B = 1
#: Milan v1.2 4.3.3.2's four-step bandwidth recipe, one constant per step -
#: the split hdl/ieee8021q/srp/lwsrp_pkg.sv used to carry as
#: MSRP_L2_OVERHEAD_C / MSRP_MIN_L2_BYTES_C / MSRP_WIRE_OVERHEAD_C for
#: KL_lwsrp_bw_gate to run. That package and that gate are DELETED, so these
#: three are now the ONLY copy. The split is kept anyway: folding steps 1 and
#: 3 into a single +42 drops step 2's clamp, which is right for every frame
#: big enough not to need it and wrong for the CRF Media Clock at
#: MaxFrameSize 29. test_builder gate 18d holds them to the clause's own
#: worked kb/s figures instead of to the deleted package.
SRP_L2_OVERHEAD_B = 22            #: step 1: eth hdr 14 + VLAN 4 + FCS 4
SRP_MIN_L2_BYTES_B = 68           #: step 2: minimum TAGGED frame, a CLAMP
SRP_WIRE_OVERHEAD_B = 20          #: step 3: preamble 8 + IPG 12
#: 802.1Q idleSlope overhead: preamble 8 + eth hdr 14 + VLAN 4 + FCS 4 + IPG 12
#: (= lwsrp_pkg::MSRP_FRAME_OVERHEAD_C). MaxFrameSize is therefore the MSDU
#: (the AVTPDU), NOT the L2 frame: MaxFrameSize + 42 = the full wire slot.
#: KEPT for the l2_frame_bytes reporting only - it is steps 1 and 3 ADDED
#: TOGETHER, and folding the recipe into it is precisely the bug 0x0020 took
#: out of the RTL: the fold silently deletes step 2's clamp, so every stream
#: short enough to be padded on the wire reserves less than it occupies.
SRP_FRAME_OVERHEAD_B = 42
SRP_CTX_IDX_BITS = 5              #: KL_lwsrp_top ctx_idx_i width -> 32 rows
                                  #: (widened 2026-08-05 with the dedicated
                                  #: listener-0 row, VERSION 0x0023)
#: MSRP TSpec MaxFrameSize of the CRF Media Clock Stream = the PADDED MSDU of
#: the tagged 60-octet frame KL_crf_tx builds (60 - 14 eth - 4 tag). It is NOT
#: the 28-octet CRF AVTPDU: the pad is on the wire and the bridge budgets for
#: it, so 42 + SRP_FRAME_OVERHEAD_B = the 84-octet wire slot the stream really
#: occupies. MaxIntervalFrames is 1, the floor a TSpec can express for a 2 ms
#: stream against class A's 125 us classMeasurementInterval.
#: MILAN v1.2 4.3.3.2 Table 4.4 row "CRF, 1 timestamp per PDU" states this
#: outright: MaxFrameSize = 28 + 1, the 28-octet CRF AVTPDU plus the same
#: headroom octet every row in the table carries. Declaring the PADDED MSDU
#: (42) instead was our own arithmetic standing in for the clause, and it
#: reserved 5376 kb/s where the table mandates 5632. The two stop being in
#: tension once the recipe keeps step 2: 29 clamps up to the 68-octet minimum
#: tagged frame -> an 88-octet wire slot, which covers the real 84.
CRF_SRP_MAXFRAME_B = 28 + MILAN_TSPEC_HEADROOM_B
SRP_QUEUE_BITS = 3                #: LWSRP_CTRL[4:2] class-A queue select
#: (widened from [3:2] with the 802.1Q-order map: class A lives on the TOP
#: queue, q4 at NUMBER_OF_QUEUES = 5. The field keeps 3 bits at N=5 because
#: ceil(log2 5) is still 3 - so it can still name queues that do not exist,
#: which is why milan_datapath gates the slope MUX on qidx < NUM_QUEUES.)

#: lwSRP policy defaults = EXACTLY today's RTL reset words, so a config with
#: no `srp:` section emits the deployed gateware bit-for-bit (the
#: no-regression axiom this builder follows everywhere else).
SRP_DEFAULTS = dict(
    sr_class="A",
    vid=2,                                   # USER: VID 2 is THE SR vid
    stream_dmac_base="0x91E0F000FE01",       # MAAP range; stream t = base + t
    accumulated_latency_ns=0,
    class_queue=4,                           # reset PCP3 -> TC3 -> q4 map
                                             # (802.1Q order: q4 = class A)
    enable_at_reset=False,
    talker_declare_at_reset=False,
    bandwidth_limit_pct=75,                  # Milan §5.6 / 802.1Q §34.3.1
    # MILAN v1.2 4.2.7.1.1 Table 4.3, which SUPERSEDES 802.1Q Table 10-7 for a
    # PAAD: LeaveTime is 5000 ms, not the base standard's 600. These words are
    # retained in the legacy reference table. They assert the donor fixed
    # profile; no CSR routes these numbers into processor timers.
    join_time_ms=200,
    leave_time_ms=5_000,
    leaveall_time_ms=10_000,
    tspec_policy="derived",                  # fixed wire TSpec/budget model
    max_frame_bytes=224,                     # legacy 0x690 scratch/reset seed
    interval_frames=1,
    rtl_table=False,                         # write the tracked hdl/ .svh
)
SRP_TSPEC_POLICIES = ("derived",)

#: MAAP allocates stream destinations at runtime in every supported config.
#: Every declared talker requires `board.features.maap: true`.
#: Numeric `srp.stream_dmac_base` values are legacy table/ABI scratch.
SRP_DMAC_DYNAMIC = "maap"

# ------------------------------------------------- optional-block features --
# docs/design/AREA_BUDGET.md tier 1: blocks a deployment may not be able to
# use, each behind an ELABORATION-TIME milan_datapath parameter. The config
# key is `board.features.<name>`; EVERY ONE DEFAULTS TO true = PRESENT, so a
# config that omits the whole block emits exactly today's argv and today's
# gateware (the no-regression axiom).
#
#   name -> (milan_soc.py flag, milan_datapath parameter, one-line summary)
#
# The flag is emitted by emit_soc_argv ONLY when the feature is false, so a
# default config's argv is byte-identical to what sweep.sh carries.
OPTIONAL_BLOCKS = {
    "media_clock_servo": ("--no-media-clock-servo", "MCSERVO_P",
                          "KL_mmcm_drp_servo - the audio-MMCM media-clock "
                          "actuator (CRF recovery; the only remote source "
                          "advertised since #389)"),
    "latency_taps":      ("--no-latency-taps", "LTAP_P",
                          "KL_aaf_latency_taps - the per-stage AAF latency "
                          "instrumentation behind CSR 0x870-0x8B0"),
    "maap":              ("--no-maap", "MAAP_P",
                          "KL_maap - IEEE 1722 Annex B dynamic stream-DMAC "
                          "allocation and defence"),
    "i2s_playback":      ("--no-i2s-playback", "I2SPB_P",
                          "KL_i2s_playback - the DAC serializer and its "
                          "rate servo"),
    "rx_mac_filter":     ("--no-rx-mac-filter", "RXFILT_P",
                          "rx_mac_filter + tcam - the RX station-address / "
                          "dest-MAC filter"),
    "render_lpf":        ("--no-render-lpf", "LPF_P",
                          "KL_pcm_lpf - the 2nd-order Butterworth on the DAC "
                          "render tap"),
    "datapath_probes":   ("--no-datapath-probes", "DPROBES_P",
                          "the APRB + PBK probe groups (0x8B4-0x8D0) - "
                          "closed-finding diagnostics"),
}

#: Revision of the AEM descriptor BYTE LAYOUT, an input to every hash-derived
#: entity_model_id (see model_shape). 1 was the IEEE 1722.1-2013 layout this
#: project shipped until 2026-08-13; 2 is 1722.1-2021, which Milan v1.2 clause
#: 2 is what normatively binds: STREAM_INPUT/OUTPUT gained redundant_offset,
#: number_of_redundant_streams and timing (formats_offset 132 -> 138, §7.2.6
#: Table 7-8) and AVB_INTERFACE gained number_of_controls and base_control
#: (98 -> 102 octets, §7.2.8 Table 7-13).
#:
#: 3 (2026-08-14) finishes that move. AUDIO_CLUSTER was left on the 2013 length
#: when the rest went to 2021: 1722.1-2013 Table 7.27 ends at `format`, offset
#: 86, for 87 octets, and 1722.1-2021 Table 7-27 ADDS aes3_data_type_reference
#: (offset 87, length 1) and aes3_data_type (offset 88, length 2) for 90. The
#: descriptor had been truncated deliberately, under a code comment citing 2021
#: for the opposite of what 2021 says, to silence a trace-level "Remaining
#: bytes in buffer" line from la_avdecc - whose own constant is the 2013 one
#: and whose length test is a minimum, so the surplus was never an error.
#:
#: THIS IS WHY THE REVISION EXISTS. A hash-derived entity_model_id is taken
#: over the config SHAPE (stream counts, rates, names), so a change to the
#: emitted descriptor BYTES is invisible to it: the model would change while
#: its id did not, which is exactly the stale-controller-cache failure
#: 1722.1-2021 §6.2.2.8 forbids. Bumping this number is what makes a layout
#: change reach every id.
#:
#: 4 (#981) rotates every hash-derived id with no byte of any descriptor
#: moved but the id. Since rev 3 the generators changed descriptors the
#: config shape never saw (AVB_INTERFACE's length, #584's input-port
#: clusters), so ids such as the 1x1's were served for more than one model.
#: Gate 40 (model_id_ledger.py) now reads the emitted bytes and refuses the
#: next such change under an unchanged id: bump this number with it.
AEM_LAYOUT_REV = 4

#: DRAM the protocol processor owns: the AEM descriptor image it serves
#: READ_DESCRIPTOR from, plus the AECP response buffer it writes. Sized for
#: headroom rather than fit - the largest entity model this project builds is
#: 23,216 bytes at the 8x8 shape, and DRAM is the resource this design has to
#: spare (the die does not: the response buffer held as fabric flops was
#: 5,079 FF and it was those flops that failed placement).
PP_MEM_BYTES = 0x10_0000

PLATFORM_DEFAULTS = dict(
    mac_address=None,                        # required: must differ per board
    pp_mem_phys=0x4FE0_0000,
    # Only promiscuous is accepted, matching the existing reset/boot posture.
    # board.features.rx_mac_filter independently selects hardware presence.
    rx_address_filter="promiscuous",         # existing reset and boot posture
)

# ------------------------------------------------------ resource estimator --
# Approximate pre-Vivado FPGA resource model (gaps item-4 subtask, USER
# 2026-07-22): per-module cost table x instance counts from the config, with
# a budget verdict vs the part. Calibrated 2026-07-22 against the REAL
# hierarchical place report of the shipping Arty build ("arty mf48" below):
#   ~/litex-milan/work/build_arty_eto_milanfinal48/gateware/
#       digilent_arty_utilization_hierarchical_place.rpt
# cross-checked against the AX7101 build ("ax mf38", totals within 2.4%):
#   ~/litex-milan/work/build_ax7101_eppo_milanfinal38/gateware/
#       alinx_ax7101_utilization_hierarchical_place.rpt
# HOUSE RULE (area-70 campaign): hierarchical figures are trusted for the
# LARGE blocks only (CPU, milan_datapath children, MAC/DDR/interconnect);
# small-module
# rows are labeled low-confidence (cross-hierarchy LUT combining skews them).
# bram36 = RAMB36 + RAMB18/2 equivalents.
#
# NxN rows (P12, replacing the item-5 UPPER BOUNDs): the shared engines
# exist and are merged, so per-stream scaling is FIRST INSTANCE at the
# measured x1 cost + a per-extra-context MARGINAL row derived from yosys
# OOC synth_ecp5 of the merged engine at N=1 vs N=8 (delta/7; ECP5 LUT4
# charged 1:1 against Artix LUT6 = deliberately safe-side). Raw stats
# (2026-07-22, this tree):
#   KL_avtp_rx_monitor_ctx  N1 1349/992 LUT4/FF  N8 1904/1194 (+79/+29 per ctx)
#   KL_stream_table         N1   75/68           N8  110/537  (+5/+67)
#   KL_pcm_route            N1   20/2            N8   88/16   (+10/+2)
#   KL_aaf_packetizer       N1 1153/527/0BRAM16  N8 957/742/3 (LUT SHRINKS:
#     staging+TCTX migrate to BRAM; +31 FF, +0.43 BRAM16K per ctx)
#   KL_acmp_lstn_ctx        N1 2982/2228         N8 3651/2209 (+96/+0)
#   KL_lwsrp_ctx            N1  219/418          N8  319/428  (+14/+1.4)
#   KL_lwsrp_ctx_tx   LANES1  902/260      LANES7 1651/299    (+125/+6.5)
#   KL_lwsrp_walker   LANES1  667/572      LANES7  980/734    (+52/+27)
#   KL_lwsrp_bw_gate (30b P12 trim) N1 163/202   N8 839/581   (+97/+54)

PART_XC7A100T = dict(lut=63400, ff=126800, bram36=135, dsp=240)
RESOURCE_CATS = ("lut", "ff", "bram36", "dsp")

# Budget verdict thresholds (worst category, % of PART_XC7A100T).
VERDICT_OK_BELOW = 70.0      # area-70 directive: keep slice headroom
VERDICT_TIGHT_UPTO = 80.0

CAL_CLUSTERS = 16            # aecp_entity row includes the 16-cluster AEM ROM
CAL_L2_BYTES = 65536         # cpu_vexii row includes the 64 KB L2 of mf48
ROM_BYTES_PER_CLUSTER = 128  # ~104 B AUDIO_CLUSTER (1722.1 7.2.16) + map row
                             # + directory slice; RAMB36 = 4096 B


def _cost(lut, ff, bram36, dsp, src, confidence):
    return dict(lut=lut, ff=ff, bram36=bram36, dsp=dsp,
                src=src, confidence=confidence)


RESOURCE_COSTS = {
    # -- config-independent base (large blocks: measured, high confidence) --
    "soc_infra": _cost(13995, 14010, 42.5, 0,
                       "arty mf48 hier-place row '(digilent_arty)' top leaf "
                       "(LiteX glue + LiteEth MAC + LiteDRAM DDR + shared "
                       "interconnect; conservative because the aggregate "
                       "predates later subtree removal; "
                       "39 RAMB36 + 7 RAMB18)",
                       "measured"),
    "cpu_vexii": _cost(17981, 12132, 41.0, 16,
                       "arty mf48 row 'VexiiRiscvLitex_*' subtree incl 64 KB "
                       "L2 (33 RAMB36 + 16 RAMB18)", "measured"),
    "l2_size_delta_4k": _cost(0, 0, 1.0, 0,
                              "model: 1 RAMB36 per 4 KB of L2 vs the 64 KB "
                              "calibration build (ax mf38 32 KB cross-check "
                              "exact: 41-8=33)", "model"),
    "traffic_controller": _cost(1903, 1342, 6.0, 24,
                                "arty mf48 row 'traffic_controller' (4 CBS "
                                "class engines - class-level, not per-stream)",
                                "measured"),
    "aecp_entity": _cost(5644, 3089, 2.5, 0,
                         "arty mf48 row 'aecp_listener' (KL_aecp_top incl "
                         "16-cluster AEM ROM store)", "measured"),
    "aem_rom_extra_cluster": _cost(0, 0, ROM_BYTES_PER_CLUSTER / 4096.0, 0,
                                   f"model: {ROM_BYTES_PER_CLUSTER} B ROM per "
                                   "cluster beyond 16 (tracked ROM = 3675 B "
                                   "for 34 descriptors)", "model"),
    "crf_rx": _cost(2699, 8457, 0, 0, "arty mf48 row 'crf_rx' (KL_crf_rx)",
                    "measured"),
    "csr": _cost(1628, 2024, 1.0, 0,
                 "arty mf48 row 'csr' (milan_csr, 2 RAMB18)", "measured"),
    "ptp_timestamp": _cost(814, 1667, 0, 0,
                           "arty mf48 row 'ptp_timestamp' (ptp_ts_top)",
                           "measured"),
    "rx_filter": _cost(539, 1570, 0, 0,
                       "arty mf48 row 'rx_filter' (tcam MAC database)",
                       "measured"),
    "i2s_renderer": _cost(562, 628, 1.0, 0,
                          "arty mf48 row 'i2s_player' (KL_i2s_playback; per "
                          "physical audio interface)", "measured"),
    "lwsrp_base": _cost(1523, 1083, 1.5, 1,
                        "arty mf48 row 'lwsrp' (KL_lwsrp_top: tx + bw_gate + "
                        "rx walker/registrars, 1 RAMB36 + 1 RAMB18)",
                        "measured"),
    "datapath_misc": _cost(893, 1417, 0, 0,
                           "arty mf48 rows adp_adv+acmp_responder+crf_tx+"
                           "link_guard+tone_gen+ctl_tx_mux+ethernet_counters "
                           "(summed)",
                           "low (small-module hierarchical rows; area-70 "
                           "rule: cross-hierarchy LUT combining skews them)"),
    # -- shared-engine scaling (P12): first instance = measured x1 of the
    #    engine complex; extras = yosys-derived marginal rows below --
    "aaf_listener_engine": _cost(1223, 2094, 2.0, 1,
                                 "arty mf48 rows aaf_rx_depkt+avtp_rx_parser+"
                                 "avtp_rx_monitor+pcm_lpf (summed; the shared "
                                 "RX engine complex, charged ONCE) + 0.5 "
                                 "BRAM36 for the P2 LCTX context RAM the mf48 "
                                 "calibration predates",
                                 "measured x1 (shared engine)"),
    "aaf_listener_ctx_extra": _cost(94, 98, 0, 0,
                                    "yosys OOC N=1->8 delta/7 of monitor_ctx"
                                    "+stream_table+pcm_route (79+5+10 LUT4, "
                                    "29+67+2 FF; LUT4:LUT6 1:1 = safe-side)",
                                    "shared-engine marginal (yosys-derived)"),
    "aaf_talker_engine": _cost(338, 645, 0, 0,
                               "arty mf48 row 'aaf_talker' (capture front-end "
                               "+ shared KL_aaf_packetizer, charged ONCE)",
                               "measured x1 (shared engine)"),
    "aaf_talker_ctx_extra": _cost(0, 31, 0.25, 0,
                                  "yosys OOC packetizer N=1->8: LUT SHRINKS "
                                  "(-28/ctx, staging+TCTX migrate to BRAM -> "
                                  "clamped 0), +31 FF, +0.43 BRAM16K = 0.25 "
                                  "BRAM36 per ctx (rounded up)",
                                  "shared-engine marginal (yosys-derived)"),
    "maap_claim_ctx": _cost(480, 267, 0, 0,
                            "arty mf48 row 'maap_engine' (KL_maap; ONE block "
                            "claim covers all N streams, NXN §3.3 - no "
                            "per-stream claim contexts)",
                            "measured x1 (shared engine)"),
    "maap_dmac_slot_extra": _cost(9, 2, 0, 0,
                                  "model: per-stream derived-DMAC adder slot "
                                  "(dmac = claimed_base + t; NXN §6 MAAP "
                                  "shared delta 60 LUT / 7 ctx)",
                                  "model (NXN §3.3)"),
    "acmp_listener_ctx": _cost(1569, 1527, 0, 0,
                               "arty mf48 row 'acmp_listener_sm' "
                               "(KL_acmp_lstn_ctx shared frame engine + ctx "
                               "RAM, charged ONCE)",
                               "measured x1 (shared engine)"),
    "acmp_lstn_ctx_extra": _cost(96, 0, 0, 0,
                                 "yosys OOC KL_acmp_lstn_ctx N_SINKS 1->8 "
                                 "delta/7 (+96 LUT4, FF flat)",
                                 "shared-engine marginal (yosys-derived)"),
    "lwsrp_attr_ctx": _cost(191, 36, 0, 0,
                            "yosys OOC per extra attribute lane: "
                            "KL_lwsrp_ctx (+14 LUT4) + ctx_tx (+125) + "
                            "walker key lane (+52); per context beyond "
                            "today's 1L+1T+CRF",
                            "shared-engine marginal (yosys-derived)"),
    "lwsrp_bw_slot_extra": _cost(97, 54, 0, 0,
                                 "yosys OOC KL_lwsrp_bw_gate (30-bit P12 "
                                 "trim) N_STREAMS 1->8 delta/7; per talker "
                                 "stream beyond 1",
                                 "shared-engine marginal (yosys-derived)"),
    # -- optional-block prunes (docs/design/AREA_BUDGET.md tier 1) ------------
    # THREE of the six blocks already have POSITIVE rows above (`rx_filter`,
    # `i2s_renderer`, `maap_claim_ctx` + `maap_dmac_slot_extra`), all of them
    # Vivado-derived; pruning those simply counts the existing row 0, which is
    # more accurate than subtracting a yosys number from a Vivado one.
    # The three rows below are for blocks this table never charged for:
    # the servo and the taps are MISSING from it entirely, and the render LPF
    # is folded inside `aaf_listener_engine`. They are SUBTRACTIVE and counted
    # 1 only when board.features prunes the block, so a default config counts
    # them 0 and its estimate is BYTE-IDENTICAL to what this table produced
    # before they existed - the gate-11 calibration against the real mf48
    # place report is untouched by them.
    #
    # Figures = yosys ESTIMATES, not placement results: synth_xilinx -family
    # xc7 with HIERARCHY PRESERVED on milan_datapath at the ship shape
    # (N_STREAMS=8, AUDIO_IF_SLOTS_P=16), per-module `stat`, 2026-07-27.
    # The whole-design `-flatten` delta was rejected for two of these six:
    # it reports the flip-flop total as BIT-IDENTICAL after removing blocks
    # that elaboration shows carry 1691 and 756 flops, which cannot be a
    # measurement. See AREA_BUDGET.md "Which method to trust".
    "prune_media_clock_servo": _cost(-814, -789, 0, -1,
                                     "yosys hier OOC: KL_mmcm_drp_servo 807/745"
                                     "/1DSP + cdc_handshake 5/40 + cdc_pulse "
                                     "2/4 (ESTIMATE, 2026-07-27)",
                                     "measured (yosys hierarchical ESTIMATE)"),
    "prune_latency_taps": _cost(-948, -614, 0, 0,
                                "yosys hier OOC: KL_aaf_latency_taps 0/32 + "
                                "2 x KL_aaf_latency_chain 474/291 (ESTIMATE, "
                                "2026-07-27)",
                                "measured (yosys hierarchical ESTIMATE)"),
    "prune_render_lpf": _cost(-864, -756, 0, -1,
                              "yosys hier OOC: KL_pcm_lpf 864/756/1DSP "
                              "(ESTIMATE, 2026-07-27). The shipping Vivado "
                              "place report prices the same block at 428-445 "
                              "LUT / 756 FF - the FF figures agree exactly, "
                              "the LUT figure is yosys running ~2x high",
                              "measured (yosys hierarchical ESTIMATE)"),
}


def resource_instances(cfg: dict[str, Any],
                       overlay: dict[str, Any]) -> list[tuple[str, int]]:
    """Ordered (module, instance-count) pairs for the config. Counts of 0
    drop out; l2_size_delta_4k may be negative (smaller L2 than the
    calibration build)."""
    L, T = len(cfg["listeners"]), len(cfg["talkers"])
    crf = 1 if cfg["clocking"]["crf_sink"] else 0
    clusters = overlay["descriptor_counts"]["AUDIO_CLUSTER"]
    return [
        ("soc_infra", 1),
        ("cpu_vexii", 1),
        ("l2_size_delta_4k",
         (cfg["constraints"]["l2_bytes"] - CAL_L2_BYTES) // 4096),
        ("traffic_controller", 1),
        ("aecp_entity", 1),
        ("aem_rom_extra_cluster", max(0, clusters - CAL_CLUSTERS)),
        ("crf_rx", crf),
        ("csr", 1),
        ("ptp_timestamp", 1),
        # tier-1 prunes with an EXISTING Vivado-derived row: pruning counts
        # the row 0 rather than subtracting a yosys figure from a Vivado one
        ("rx_filter", 1 if cfg["features"]["rx_mac_filter"] else 0),
        ("i2s_renderer", 1 if cfg["features"]["i2s_playback"] else 0),
        ("datapath_misc", 1),
        # P12 shared-engine scaling: engines charged ONCE, extra stream
        # contexts via the yosys-derived marginal rows
        ("aaf_listener_engine", min(L, 1)),
        ("aaf_listener_ctx_extra", max(0, L - 1)),
        ("aaf_talker_engine", min(T, 1)),
        ("aaf_talker_ctx_extra", max(0, T - 1)),
        ("maap_claim_ctx", min(T, 1) if cfg["features"]["maap"] else 0),
        ("maap_dmac_slot_extra",
         max(0, T - 1) if cfg["features"]["maap"] else 0),
        ("acmp_listener_ctx", min(L, 1)),
        ("acmp_lstn_ctx_extra", max(0, L - 1)),
        ("lwsrp_base", 1),
        ("lwsrp_attr_ctx", (L - 1) + (T - 1)),
        ("lwsrp_bw_slot_extra", max(0, T - 1)),
    ] + [
        # tier-1 prunes with NO existing row (the servo and the taps are
        # missing from the table; the render LPF is folded inside
        # aaf_listener_engine): a SUBTRACTIVE row counted 1 ONLY when the
        # feature is pruned, so a default config's row list ends exactly
        # where it did before.
        (f"prune_{name}", 0 if block_present(cfg, name) else 1)
        for name in ("media_clock_servo", "latency_taps", "render_lpf")
    ]


def block_present(cfg: dict[str, Any], name: str) -> bool:
    """Is optional block `name` built for this config?

    Every synthesis prune has exactly one declaration under board.features;
    the argv and resource estimate both consume this answer.
    """
    return bool(cfg.get("features", {}).get(name, True))


def resource_verdict(worst_pct: float) -> str:
    """Budget verdict vs the part: OK (<70%), TIGHT (70-80%, area-70
    directive), OVER (>80%)."""
    if worst_pct < VERDICT_OK_BELOW:
        return "OK"
    if worst_pct <= VERDICT_TIGHT_UPTO:
        return "TIGHT"
    return "OVER"


def estimate_resources(cfg: dict[str, Any],
                       overlay: dict[str, Any]) -> dict[str, Any]:
    """Approximate LUT/FF/BRAM36/DSP estimate for the config vs xc7a100t.
    Deterministic; returns dict(items, totals, pct, worst, verdict,
    upper_bound)."""
    items, tot = [], {k: 0.0 for k in RESOURCE_CATS}
    upper = False
    for name, n in resource_instances(cfg, overlay):
        if n == 0:
            continue
        c = RESOURCE_COSTS[name]
        sub = {k: n * c[k] for k in RESOURCE_CATS}
        for k in RESOURCE_CATS:
            tot[k] += sub[k]
        ub = "UPPER BOUND" in c["confidence"] and \
            (n > 1 or name == "lwsrp_attr_ctx")
        upper = upper or ub
        items.append(dict(module=name, instances=n,
                          per_instance={k: c[k] for k in RESOURCE_CATS},
                          subtotal=sub, confidence=c["confidence"],
                          provenance=c["src"], upper_bound=ub))
    totals = {k: (round(tot[k], 2) if k == "bram36" else int(round(tot[k])))
              for k in RESOURCE_CATS}
    pct = {k: round(100.0 * tot[k] / PART_XC7A100T[k], 1)
           for k in RESOURCE_CATS}
    worst = max(RESOURCE_CATS, key=lambda k: pct[k])
    return dict(part="xc7a100t", part_budget=dict(PART_XC7A100T),
                items=items, totals=totals, pct=pct,
                worst_category=worst, worst_pct=pct[worst],
                verdict=resource_verdict(pct[worst]), upper_bound=upper)


# ================================================================ item 00 ====
#  THE WIRE CHANNEL CONSTANT - what the FABRIC emits, not what we declare.
#
#  Every other derivation in this file turns one declaration into another. This
#  one is read off the RTL and the SoC glue, because on 2026-07-27 the 8x8
#  talkers advertised 8-channel AAF (0x0205022002006000) while the framer emitted
#  stereo, and every gate in the repo stayed green - config, generated svh, CSR
#  and descriptor counts all agreed with each other and none of them could see
#  the wire. A Milan-validated listener bound to talker 0, passed the 5.5.1.2
#  format check, returned ACMP SUCCESS with a correct MAAP dmac and MSRP
#  latency, and counted UNSUPPORTED_FORMAT on 296,294 of 296,294 frames.
#
#  THE CHAIN, module by module (hdl/ieee1722/aaf/, sw/litex/milan_soc.py):
#
#    KL_aaf_packetizer  partitions its pair-slot space by a prefix sum of
#                       chans/2, so one talker at C channels needs C/2 pair
#                       slots FED WITH SAMPLES. Unfed slots do not shrink the
#                       frame - the talker simply never emits one.
#    KL_aaf_capture_i2s  hardwires `pair_slot_o = 4'd0`: ONE pair, slot 0.
#    KL_tdm_capture      S/2 pairs on slots 0..S/2-1 - IF something drives its
#                       bclk/fsync/data. On every SoC in this tree
#                       milan_soc.py ties `i_tdm_bclk_i = 0, i_tdm_fsync_i = 0,
#                       i_tdm_data_i = 0` ("neither board has a TDM header
#                       today"), so fsync never toggles and the front-end
#                       yields NOTHING. A config naming a tdm kind is an
#                       advertised capability the fabric cannot back - the same
#                       defect as the channel count, one layer down.
#
#  Note what this means for the AX7101: it has `_connectors = []`, so there is
#  no pmoda, so `i2s_pads = None` and `i_i2s_sdout_i = 0`. Its capture front-end
#  clocks in a constant zero and produces ONE pair of digital SILENCE - which
#  is exactly the 2-channel frame the reference device received where 8 were
#  promised.
#
#  NOT DERIVED FROM `clusters` - that was tried on 2026-07-27 and reverted: it
#  refused endstation_arty_current, which ships `clusters: 8` with a 2ch format
#  and demonstrably works on the wire. `clusters` is the AEM AUDIO_CLUSTER
#  count and is not the wire width.
# =============================================================================

#: milan_datapath AUDIO_IF_SLOTS_P per interface kind. MIRRORS emit_soc_argv:
#: only the tdm kinds emit --audio-interface, so everything else elaborates the
#: stereo I2S front-end (slots 0).
AUDIO_IF_SLOTS = {"tdm8": 8, "tdm16": 16, "tdm32": 32}

#: KL_aaf_packetizer MAX_CHANS_C / the even-2..8 rule of its chans field.
WIRE_CHANS_MIN, WIRE_CHANS_MAX = 2, 8

#: Bit clocks per TDM slot the whole family rides (#399). See tdm_slot_bits()
#: for why a 24-bit word length does not make a 24-bclk slot.
TDM_SLOT_BITS = 32

#: The widest sample the capture front-ends and the pair bus between them and
#: KL_aaf_packetizer carry (KL_tdm_capture_master smp_w, 24 bits). A declared
#: word length above it is carried TRUNCATED, which is a plan mark, not a
#: silent acceptance.
AUDIO_SAMPLE_BITS = 24


SOC_PY = HERE.parent / "litex" / "milan_soc.py"
_TDM_WIRED_CACHE = {}

#: Per-board pad routing oracle (HANDOVER 8.3b): the same module the SoC's
#: front-end refusal uses, so the builder's pair-supply arithmetic and the
#: elaborated fabric answer from one place and cannot drift.
sys.path.insert(0, str(HERE.parent / "litex" / "platforms"))
import board_audio_routing as bar  # noqa: E402


def tdm_bus_wired(soc_text: str | None = None) -> bool:
    """Does any SoC in this tree DRIVE the TDM capture bus?

    THE SINGLE SOURCE OF TRUTH for "is a TDM front-end real on this board",
    read out of the SoC glue rather than believed, so that wiring a TDM header
    changes every answer that depends on it - the argv, the plan mark and the
    wire-accountability gate - without an edit in any of them.

    TWO WAYS THE BUS CAN BE REAL, and the question is NOT the same for both.

      SLAVE (KL_tdm_capture).  bclk/fsync are INPUTS a codec must drive.  So
      the question is "does anything assign them something other than 0", and
      today add_milan_datapath ties all three to 0 with nothing overriding
      them via extra_ports: fsync never toggles, the front-end yields no pairs
      at all, and every talker built on it emits NO FRAME.

      MASTER (KL_tdm_capture_master, 2026-07-28).  bclk/fsync are OUTPUTS the
      FABRIC generates off its own MMCM clock, so asking whether anything
      drives i_tdm_fsync_i is asking the wrong question - it will always be 0
      and always should be.  The right question is whether the SoC can BUILD a
      master at all: does it pass AUDIO_IF_MASTER_P to milan_datapath and give
      it the clk_tdm_i to divide.  A master with nothing on tdm_data_i still
      frames at the declared width (it captures digital SILENCE, exactly as
      the pmoda-less AX7101 I2S front-end does today) - which is why the pads
      are NOT part of this question either: what is being asked is "can this
      fabric put N channels per frame on the wire", and the answer for a
      master is yes.  Whether those channels carry audio is the pads' problem
      and is reported separately.
    """
    if soc_text is None:
        if "cached" not in _TDM_WIRED_CACHE:
            try:
                _TDM_WIRED_CACHE["cached"] = tdm_bus_wired(
                    SOC_PY.read_text())
            except OSError:
                _TDM_WIRED_CACHE["cached"] = False
        return _TDM_WIRED_CACHE["cached"]
    # MASTER: the parameter must be PASSED (a dp_params entry), not merely
    # mentioned in a comment or an argparse help string - both of which this
    # file is full of. Anchor on the assignment form add_milan_datapath uses.
    if re.search(r'dp_params\[\s*["\']p_AUDIO_IF_MASTER_P["\']\s*\]\s*=', soc_text) \
       and re.search(r"i_clk_tdm_i\s*=", soc_text):
        return True
    # SLAVE: collect every assignment and ask whether ANY is non-zero.
    # Deliberately not a negative lookahead after `\s*=\s*`: that backtracks
    # the whitespace to width zero and then happily matches the space in front
    # of the `0`, so `i_tdm_fsync_i = 0` reads as "wired" and the check
    # inverts itself.
    vals = re.findall(r"i_tdm_fsync_i\s*=\s*([^\s,)]+)", soc_text)
    return bool(vals) and any(v != "0" for v in vals)


def soc_audio_const(name: str, fallback: int,
                    soc_text: str | None = None) -> int:
    """A named integer audio constant READ OUT of sw/litex/milan_soc.py (#399).

    Same rule as the two oracles around this one: the SoC glue owns what the
    fabric elaborates, so the builder READS those numbers instead of keeping a
    second copy that can drift. Three are asked for -
    `AUDIO_IF_FS_HZ_DEFAULT` and `AUDIO_IF_WORD_BITS_DEFAULT` (the argv
    defaults, so a flag is emitted only when the declaration is OFF the shape
    that ships) and `AUDIO_CLK_HZ` (the fixed audio-MMCM contract rate a
    `clocking.audio_pll_hz` declaration is refused against). `fallback` covers
    a tree whose SoC glue is not readable; it is the value that file carries
    today, and the gate compares the two.
    """
    if soc_text is None:
        try:
            soc_text = SOC_PY.read_text()
        except OSError:
            return fallback
    m = re.search(r"^%s\s*=\s*([0-9_]+)\s*$" % re.escape(name),
                  soc_text, re.M)
    return int(m.group(1).replace("_", "")) if m else fallback


def tdm_bus_master(soc_text: str | None = None) -> bool:
    """Is the TDM bus real because the FABRIC drives it (vs a codec)?

    Separated from tdm_bus_wired() because only a master needs
    --audio-interface-master in the argv and a second MMCM output in the CRG,
    and because the two answers will diverge the day a board really does wire
    a codec-driven slave header."""
    if soc_text is None:
        try:
            soc_text = SOC_PY.read_text()
        except OSError:
            return False
    return bool(
        re.search(r'dp_params\[\s*["\']p_AUDIO_IF_MASTER_P["\']\s*\]\s*=', soc_text)
        and re.search(r"i_clk_tdm_i\s*=", soc_text))


def interface_is_placeholder(cfg: dict[str, Any],
                             wired: bool | None = None) -> bool:
    """True when the config NAMES a TDM interface the fabric cannot provide.

    USER 2026-07-27: "the tdm can be a placeholder" - declaring the interface
    the product will have is legitimate and the declaration STAYS. What is not
    legitimate is letting that placeholder silently change the gateware: the
    tdm kinds drive --audio-interface, which elaborates KL_tdm_capture on a bus
    tied to zero, and THAT build's talkers emit nothing at all. So a
    placeholder is carried as a `planned` mark and is NOT emitted into the soc
    argv - which is exactly how the shipping bitstream was hand-built, and now
    it is the rule rather than an undocumented act of care."""
    if wired is None:
        wired = tdm_bus_wired()
    return bool(AUDIO_IF_SLOTS.get(cfg["interface"]["kind"])) and not wired


def audio_if_slots(cfg: dict[str, Any],
                   wired: bool | None = None) -> int:
    """milan_datapath AUDIO_IF_SLOTS_P this config elaborates (0 = I2S).

    A placeholder interface elaborates the I2S front-end the board really has,
    so this reports 0 for it - the number the BUILD uses, not the number the
    config wishes for."""
    if interface_is_placeholder(cfg, wired):
        return 0
    return AUDIO_IF_SLOTS.get(cfg["interface"]["kind"], 0)


def tdm_slot_bits(cfg: dict[str, Any]) -> int:
    """Bit clocks per TDM slot this config elaborates (milan_datapath
    AUDIO_IF_WORD_BITS_P) - THE ONE PLACE the 24-in-32 rule is written (#399).

    `audio_interface.word_length_bits` declares the sample's VALID bits, not
    the slot they ride in, and the two are different facts: `24` means 24 valid
    bits MSB-aligned inside a 32-bclk slot, which is what every config in this
    tree says in prose and what the fabric elaborates. The front-ends take the
    top 24 bits of the slot whatever its width, and the pair bus between them
    and the packetizer is 24 bits, so a narrower VALID-bit declaration changes
    no wire and needs no parameter - only a narrower BUS would, and no shape
    here asks for one. Hence 32 for the whole TDM family today; the day a
    16-bclk bus is declared, this function is the only thing that changes and
    `--audio-word-bits` carries it the rest of the way.
    """
    return TDM_SLOT_BITS if audio_if_slots(cfg) else 0


def i2s_pair_blended(cfg: dict[str, Any],
                     wired: bool | None = None) -> bool:
    """HANDOVER 8.3b: does this build BLEND the stereo I2S pair beside the
    TDM master (milan_datapath AUDIO_IF_I2S_PAIR_P -> KL_pair_blend)?

    The I2S pair rides pair slot 0 - "channels 1/2 stay the I2S Pmod" (USER
    2026-07-28), the bench analog loop - and the TDM pairs follow at slots
    1..S/2, so the supply grows by one pair. True exactly when the SoC will
    pass the parameter: a TDM MASTER build on a board that routes BOTH the
    Pmod I2S2 and a `tdm` header (the AX7101 routes no pmoda, so it stays a
    solo master with no argv or Instance change)."""
    if interface_is_placeholder(cfg, wired) or not tdm_bus_master():
        return False
    if not AUDIO_IF_SLOTS.get(cfg["interface"]["kind"]):
        return False
    board = cfg["board_target"]
    return bar.routes_tdm(board) and bar.routes_i2s_pmod(board)


#: THE RENDER CROSSBAR'S PHYSICAL KEY LANES, mirroring the milan_datapath
#: localparams CHMAP_RPHYS_{I2S,TDM}_{BASE,N}_C: {lane: (first key, width)}.
#: avdecc/aem_assemble.py carries the SAME table and sw/builder/test_builder.py
#: pins both against the RTL, in the shape of the existing AEM_DMAP_PHYS_C
#: gate - three literals in three consumers is how a projection drifts.
RENDER_PHYS_LANES = {"i2s": (0, 2), "tdm": (2, 8)}


def validate_render_lane(cfg: dict[str, Any]) -> None:
    """THE RENDER LANE BOUND (issue #447).

    `physical_channels.render` is already bounded by the interface FAMILY
    width; that is not the number a build can actually back. The crossbar
    renders through a per-lane key window, and the lane a build uses follows
    from the DAC's presence and the declared bus, not from a channel count. A
    shape declaring more physical input clusters than its lane has keys would
    advertise AUDIO_CLUSTERs that reach no pin, which is the class of defect
    the wire-accountability gate exists to stop, so it is refused at build time
    rather than advertised.

    THE SLAVE TDM LANE IS ALL-OR-NOTHING, which the width bound alone does not
    say: KL_tdm_render frames its bank as the whole bus frame, so on a
    codec-driven bus a render lane is the full bus width or it is pruned.

    A MASTER lane may be NARROWER than its bus (#584). Capture and render ride
    ONE serial frame and KL_tdm_render_master schedules its bits off the bus
    frame position its capture half exports, so its frame IS the bus frame -
    and since #584 it frames all of the bus's slots (BUS_SLOTS_P) while
    storing only the first `render` of them, serializing zero in the rest.
    That is what lets the 8x8's TDM32 bus back its first render channel alone
    through the crossbar's 8-key TDM window, which a full 32-slot lane could
    never fit.
    """
    want = int(cfg["interface"]["physical_channels"]["render"])
    if want <= 0:
        return
    lane = render_lane(cfg)
    if lane is None:
        raise ConfigError(
            f"audio_interface.physical_channels.render {want} on a build with "
            "no physical render endpoint: board.features.i2s_playback is false "
            "and this build declares no TDM bus, so the render crossbar has no "
            "lane to project onto. Declare render: 0 (the listeners are "
            "headless), keep the DAC, or declare a TDM interface.")
    width = render_lane_width(cfg)
    if want > width:
        raise ConfigError(
            f"audio_interface.physical_channels.render {want} exceeds the "
            f"{lane} render lane's {width} crossbar key(s). The render lane is "
            "derived from board.features.i2s_playback and the declared audio "
            f"interface, not from the interface's {cfg['interface']['channels']}"
            " channel width; a cluster beyond it would reach no pin.")
    if lane == "tdm":
        slots = AUDIO_IF_SLOTS.get(cfg["interface"]["kind"], 0)
        if want != slots and not (want < slots and tdm_bus_master()):
            keys = RENDER_PHYS_LANES["tdm"][1]
            fix = (f"declare render: {slots}" if slots <= keys else
                   f"the crossbar's {keys}-key TDM lane cannot back a "
                   f"{slots}-slot frame, so this bus backs no render lane")
            raise ConfigError(
                f"audio_interface.physical_channels.render {want} on a "
                f"codec-driven {cfg['interface']['kind']} bus of {slots} "
                "slots. Both directions ride ONE frame and the slave render "
                "serializer frames its bank as the whole bus frame, so a "
                f"slave TDM render lane is the FULL bus width: {fix}, or "
                "render: 0 to leave the lane pruned. Only a MASTER lane "
                "(KL_tdm_render_master, BUS_SLOTS_P) may be narrower.")


def render_lane(cfg: dict[str, Any]) -> str | None:
    """WHICH crossbar render lane this config's physical input clusters land on.

    NOT a new config key: derived from facts the config already declares,
    because the crossbar's key space is a property of the FABRIC and the lane
    a board uses is a property of the BOARD.

      i2s   the DAC lane is elaborated (board.features.i2s_playback), so the
            physical render endpoint is the stereo line-out - which is what
            every Arty shape has always meant by `render`, TDM capture bus or
            not.
      tdm   no DAC, but the config declares a TDM bus, so the physical render
            endpoint is that bus's serial output.
      None  neither: this config has no physical render endpoint and its
            listeners are truthfully headless.

    Read from the DECLARED interface, never from the placeholder answer. The
    projection this decides is part of the ENTITY MODEL, and the entity model
    a controller enumerates may not depend on whether some SoC in this tree
    happens to drive a bus today: that would make the generated descriptors
    move when an unrelated file is edited. The placeholder rule lives in
    render_slots() instead, where it belongs - it governs what the GATEWARE
    elaborates, which is the thing a placeholder must not silently change.
    """
    if cfg["features"]["i2s_playback"]:
        return "i2s"
    if AUDIO_IF_SLOTS.get(cfg["interface"]["kind"]):
        return "tdm"
    return None


def render_lane_base(cfg: dict[str, Any]) -> int:
    """The FIRST render-crossbar physical key of this config's render lane.

    The separately derived term of the input projection. `pool["first"]` keeps
    its one existing meaning - the audio-interface CHANNEL index, which is also
    what the cluster NAMER consumes - so cluster object names on every shape
    stay byte-identical while the physical key lands on the right lane."""
    lane = render_lane(cfg)
    return RENDER_PHYS_LANES[lane][0] if lane else 0


def render_lane_width(cfg: dict[str, Any]) -> int:
    """How many physical render channels this config's lane can actually back.

    NOT the interface family width: a TDM8 bus with the DAC lane elaborated
    renders through TWO crossbar keys, not eight, and a shape declaring more
    would advertise input clusters the fabric cannot reach."""
    lane = render_lane(cfg)
    if lane is None:
        return 0
    width = RENDER_PHYS_LANES[lane][1]
    if lane == "tdm":
        width = min(width, AUDIO_IF_SLOTS.get(cfg["interface"]["kind"], 0))
    return width


def render_slots(cfg: dict[str, Any], wired: bool | None = None) -> int:
    """milan_datapath AUDIO_IF_RENDER_SLOTS_P this config ELABORATES.

    Zero unless the declared render lane is the TDM bus, that bus is a fabric
    fact rather than a placeholder (audio_if_slots), and the board actually
    ROUTES the header the serializer drives: the pin is `tdm.dout`, so a
    render lane on an unrouted header must be a build failure and never a
    bitstream. The same per-board oracle the SoC's own front-end refusal reads
    answers the last question, and the same placeholder rule that withholds
    --audio-interface withholds this."""
    if render_lane(cfg) != "tdm" or audio_if_slots(cfg, wired) <= 0:
        return 0
    n = int(cfg["interface"]["physical_channels"]["render"])
    if n <= 0:
        return 0
    return n if bar.routes_tdm(cfg["board_target"]) else 0


def framer_pair_supply(cfg: dict[str, Any],
                       wired: bool | None = None) -> int:
    """Pair slots the capture front-end actually delivers to the packetizer.

    `wired` overrides the milan_soc.py reading; it exists so a gate can ask
    "what would this config do if a TDM header WERE wired" without editing
    the SoC. None = read the fabric, which is the answer that matters."""
    slots = audio_if_slots(cfg, wired)
    if slots == 0:
        return 1                      # KL_aaf_capture_i2s: pair_slot_o = 4'd0
    return slots // 2 + (1 if i2s_pair_blended(cfg, wired) else 0)


def framer_declared_channels(cfg: dict[str, Any]) -> int:
    """The WIDEST channels_per_frame any of this config's talkers advertises.

    The REQUIREMENT, stated by the entity itself: a listener may bind any
    declared format, so the framer has to be able to emit the widest of them.
    Read from the AAF stream-format qword's own channels_per_frame field
    (IEEE 1722-2016 7.3.3) - the one field a listener actually validates - and
    NOT from `clusters`, which is the AEM AUDIO_CLUSTER count and was the
    2026-07-27 wrong attempt (it refused endstation_arty_current, which ships
    clusters 8 with a 2-channel format and demonstrably works on the wire)."""
    want = 0
    for t in cfg["talkers"]:
        for fmt in t["formats"]:
            c = fmt_channels(fmt)
            if c is not None:
                want = max(want, c)
    return want or WIRE_CHANS_MIN


def framer_wire_channels(cfg: dict[str, Any],
                         wired: bool | None = None) -> int:
    """channels_per_frame this fabric puts in a talker's AAF PDU.

    = milan_datapath TALKER_WIRE_CHANS_P = KL_aaf_packetizer WIRE_CHANS_P =
    the reset value of every talker's chans field. Even, WIRE_CHANS_MIN..MAX.

    THE SMALLER OF WHAT IS ASKED FOR AND WHAT CAN BE FED, and both halves are
    load-bearing:

      * capped by the SUPPLY, because the milan_datapath elaboration guard
        refuses a width the capture front-end cannot feed. That cap is the
        measured 8ch-vs-2ch gap: an I2S front-end supplies ONE pair, so an
        8-channel declaration is emitted as 2 and a Milan-validated listener
        discards 100 % of the frames (silicon 2026-07-27, 296,294/296,294).

      * capped by the DECLARATION, because TALKER_WIRE_CHANS_P is a build
        parameter and not a maximum to be filled. When the TDM master landed
        (2026-07-28) the supply jumped from 1 pair to 4 (TDM8) / 8 (TDM16) /
        16 (TDM32) and an uncapped derivation would have made endstation_
        arty_4x4 EMIT 8 channels while advertising 4 - the same defect the
        other way round, and just as invisible to a listener until it counted
        its discards. Raising the framer means meeting the declaration, not
        overshooting it.

    So this is NOT "derive the wire width from the declaration": the
    declaration states the requirement, the front-end states the capability,
    and where they disagree the gate REPORTS it (owner item 5) rather than
    either side quietly moving. A supply of 0 pairs still reports the MINIMUM
    rather than 0: the packetizer holds its reset chans and would stamp that
    shape if it ever emitted, so 0 would claim a frame width no wire ever
    carries. That the talker emits nothing at all is a separate finding."""
    pairs = framer_pair_supply(cfg, wired)
    supply = min(WIRE_CHANS_MAX, pairs * 2)
    return max(WIRE_CHANS_MIN, min(supply, framer_declared_channels(cfg)))


def fmt_channels(fmt: str) -> int | None:
    """channels_per_frame declared by an AAF stream-format qword (the inverse
    of aaf_pcm32_48k: bits [31:22] of the low word). Returns None for a
    non-AAF format (CRF has no channel count)."""
    n = int(str(fmt), 16)
    if (n >> 56) & 0x7F != 0x02:          # IEEE 1722 subtype 2 = AAF
        return None
    return (n >> 22) & 0x3FF


#: Milan v1.2 6.2 "Base Format Type" + Table 6.1: the Base formats are AAF
#: PCM, 32-bit, at "sampling rate = SR, where SR is an element from {48 kHz,
#: 96 kHz, 192 kHz}" with "number of channels = N, where N is an element from
#: {1, 2, 4, 6, 8}", and "Each PDU shall contain NS audio samples per channel
#: and 1 timestamp (normal timestamp mode, not sparse), where NS = 6 for
#: SR = 48 kHz, NS = 12 for SR = 96 kHz, NS = 24 for SR = 192 kHz."
#: {rate_hz: (nsr, samples_per_frame)}; nsr is IEEE 1722-2016 Table 11.
BASE_RATE_HZ = {48000: (0x5, 6), 96000: (0x7, 12), 192000: (0x9, 24)}
#: Processor walk bound: protocol-processor/docs/architecture/07_memory_maps.md
#: section 3.1, L10 (AUDIO_UNIT sampling_rates at offset 144).
MAX_AUDIO_UNIT_RATES = 8
#: Milan v1.2 6.2 / Table 6.1 - the ONLY channel counts that are Base formats.
BASE_CHANNELS = (1, 2, 4, 6, 8)


def aaf_pcm32(channels: int, rate_hz: int = 48000,
              ut: bool = False) -> int:
    """One AAF PCM 32-bit stream-format qword, DERIVED from the fields rather
    than copied out of Milan Table 6.2 (test_builder gate 29 proves the
    derivation reproduces all fifteen of that table's strings).

    Field placement is IEEE 1722-2016 Annex I.2.4 / I.2.4.1 (the AAF PCM
    stream format): subtype 0x02 at bits [63:56], ut at bit 52, nsr at bits
    [51:48], format at [47:40] (Table 9: 2 = INT_32BIT), bit_depth at [39:32],
    channels_per_frame at [31:22] and samples_per_frame at [21:12].

    ut is the "up to" bit: I.2.4 - "The ut field is used to determine if the
    AAF stream source or sink is capable of sourcing or sinking a stream with
    less than the number of channels indicated by the channels_per_frame
    field.  When set to one (1) the stream source or sink is capable of using
    fewer channels than specified.  The ut field shall be set to zero (0) when
    the stream format is the current format of the stream and when used in a
    SET_STREAM_FORMAT command." - so a ut entry may never be formats[0]."""
    nsr, spf = BASE_RATE_HZ[rate_hz]
    return ((0x02 << 56) | (int(bool(ut)) << 52) | (nsr << 48)
            | (0x02 << 40) | (32 << 32) | (channels << 22) | (spf << 12))


def aaf_pcm32_48k(channels: int, ut: bool = False) -> int:
    """48 kHz spelling of aaf_pcm32, kept because it is the rate every shipping
    config runs at: 2ch=0x0205022000806000, 8ch=0x0205022002006000,
    ut8=0x0215022002006000."""
    return aaf_pcm32(channels, 48000, ut)


def base_format_rate(fmt: str) -> tuple[int, int, bool] | None:
    """(rate_hz, channels_per_frame, ut) when `fmt` is an AAF PCM 32-bit format
    at one of Milan 6.2's three Base sampling rates, else None.

    The channel count is NOT required to be one of BASE_CHANNELS here: a
    3-channel AAF PCM32 48 kHz format is not itself a Base format, but a ut
    entry carrying it still advertises the 1- and 2-channel Base formats, and
    the coverage arithmetic below needs to see it."""
    n = int(str(fmt), 16)
    ut = bool((n >> 52) & 1)
    ch = (n >> 22) & 0x3FF
    stem = n & ~((1 << 52) | (0x3FF << 22))
    for rate in BASE_RATE_HZ:
        if stem == aaf_pcm32(0, rate):
            return rate, ch, ut
    return None


def base_format_cover(fmts: Sequence[str]) -> dict[int, set[int]]:
    """{rate_hz: set(channel counts)} of Milan 6.2 Base formats an advertised
    formats list covers.

    A ut entry covers every Base channel count up to its channels_per_frame,
    which is Milan v1.2 6.5 read together with 5.3.3.4: "If a PAAD-AE supports
    any count from 1 up to N channels per frame, then it should use the ut bit,
    as specified in [AVTP, Annex I.2.4], to describe all the related formats
    using a single ATDECC format string", and "Note that a single entry in the
    formats list can describe a range of formats when using the "up to" bit as
    described in [AVTP, Annex I.2.4]"."""
    cover = {}
    for f in fmts:
        row = base_format_rate(f)
        if row is None:
            continue
        rate, ch, ut = row
        add = {c for c in BASE_CHANNELS if c <= ch} if ut \
            else {ch} & set(BASE_CHANNELS)
        # a rate appears only once something at it is a Base format: a
        # 3-channel AAF PCM32 48 kHz entry is not one (6.2: N in {1, 2, 4,
        # 6, 8}), so on its own it does not arm 6.4's family rule.
        if add:
            cover.setdefault(rate, set()).update(add)
    return cover


def base_format_complete(fmts: Sequence[str]) -> list[str]:
    """A Stream Input's formats list with Milan v1.2 6.4's family completion
    DERIVED here instead of enumerated per config.

    6.4, third paragraph: "If the PAAD-AE Base Listener advertises support for
    a 48kHz (resp. 96kHz, 192kHz) Base format in a Stream Input, then it shall
    also advertise support for all the other 48kHz (resp. 96kHz, 192kHz) Base
    formats in this Stream Input.  Note: This ensures that a Stream Input that
    supports the Base format supports all defined channel counts."

    ONE ut ENTRY PER RATE, not five fixed strings, because Section 6 says so
    itself in 6.5: "If a PAAD-AE supports any count from 1 up to N channels
    per frame, then it should use the ut bit, as specified in [AVTP, Annex
    I.2.4], to describe all the related formats using a single ATDECC format
    string" - and 5.3.3.4 confirms that a controller must read it that way:
    "Note that a single entry in the formats list can describe a range of
    formats when using the "up to" bit as described in [AVTP, Annex I.2.4]."
    It is appended, never prepended: formats[0] is the current_format, and
    IEEE 1722-2016 I.2.4 forbids ut there.

    A LISTENER RULE ONLY.  Milan 6.3 is the whole of what a Talker owes - one
    Configuration with one Stream Output advertising a Base format, Class A
    transport, and "A PAAD-AE Base Talker may advertise any Base Format that
    is reasonable for its functionality" - with no all-channel-counts rule and
    no cross-Stream-Output rate rule anywhere in Section 6.  Completing a
    Stream Output would also be a claim nothing can walk back: the framer
    emits ONE width (framer_wire_channels), and SET_STREAM_FORMAT (served
    since 0x0053) admits only that declared shape for outputs - the verdict
    reads these same per-row facts. FR-STR-03 makes adaptivity a
    listener requirement, and a listener handed a width the talker cannot
    produce discards every frame (silicon 2026-07-27: 296,294 of 296,294).

    The CRF Media Clock streams cannot reach this function: they are appended
    from clocking.crf_format / crf_output_format rather than from
    streams.listeners.  That is Milan 5.3.3.4 structurally - "If a Stream
    Input/Output supports the Avnu Pro Audio CRF Media Clock Stream Format, it
    shall not support the Avnu Pro Audio AAF Audio Stream Format, and vice
    versa" - and 6.4's own scope, "all the Stream Input which advertise
    support for a Base format"."""
    out = list(fmts)
    for rate, got in sorted(base_format_cover(fmts).items()):
        if set(BASE_CHANNELS) - got:
            out.append(
                f"0x{aaf_pcm32(max(BASE_CHANNELS), rate, ut=True):016X}")
    return out


# --------------------------------------------------------------- validation --
def _req(d, key, ctx):
    if key not in d:
        raise ConfigError(f"{ctx}: missing required key '{key}'")
    return d[key]


#: Quoted hexadecimal text: an optional 0x/0X, then ASCII hex digits with at
#: most one underscore between two digits. No sign and no whitespace.
HEX_TEXT = re.compile(r"(?:0[xX])?([0-9A-Fa-f](?:_?[0-9A-Fa-f])*)")
#: A MAC-48 written as six two-digit octets sharing one ':' or '-' separator.
MAC_OCTETS = re.compile(r"[0-9A-Fa-f]{2}([:-])[0-9A-Fa-f]{2}(?:\1[0-9A-Fa-f]{2}){4}")


def _hex_text(v: Any, bits: int, ctx: str, what: str) -> int:
    """The value of a quoted hex field `bits` wide (a multiple of four).

    Non-strings must be quoted before YAML can reinterpret their digits. The
    text must match HEX_TEXT, and its digit count, leading zeros included,
    must fit the field.
    """
    if not isinstance(v, str):
        raise ConfigError(f"{ctx}: quote the hexadecimal value as a YAML string")
    match = HEX_TEXT.fullmatch(v)
    if not match:
        raise ConfigError(
            f"{ctx}: {v!r} is not {what} (hex digits with an optional 0x and single "
            "underscores between digits; no sign or whitespace)")
    digits = match[1].replace("_", "")
    if len(digits) > bits // 4:
        raise ConfigError(
            f"{ctx}: {v!r} is outside {bits} bits ({len(digits)} hex digits, at most {bits // 4})")
    return int(digits, 16)


def _eui64(v: Any, ctx: str) -> int:
    """A quoted 64-bit hex field (EUI-64 identities and stream format words)."""
    return _hex_text(v, EUI64_MAX.bit_length(), ctx, "a hex EUI-64")


def _model_id(value: Any, ctx: str) -> int:
    """Reject reserved model identities before OUI or descriptor processing."""
    number = _eui64(value, ctx)
    if number in (0, EUI64_MAX):
        raise ConfigError(
            f"{ctx}: entity_model_id must not be zero or all ones "
            "(Milan v1.2 5.3.3.1 ENTITY; 5.6.2 ADPDU)")
    return number


def _fmt64(v, ctx):
    n = _eui64(v, ctx)
    return f"0x{n:016X}"


def _pow2(v, ctx):
    if not (isinstance(v, int) and v > 0 and (v & (v - 1)) == 0):
        raise ConfigError(f"{ctx}: {v} must be a power of two")
    return v


def _pow2_or_zero(v, ctx):
    if v == 0:
        return 0
    return _pow2(v, ctx)


PRESENTATION_TIME_OFFSET_NS = 2_000_000


def _factory_offset(raw, ctx):
    """Milan's factory value; runtime SET_STREAM_INFO remains independent."""
    value = raw.get("presentation_time_offset_ns", PRESENTATION_TIME_OFFSET_NS)
    if type(value) is not int or value != PRESENTATION_TIME_OFFSET_NS:
        raise ConfigError(
            f"{ctx}.presentation_time_offset_ns must be 2000000: Milan v1.2 "
            "5.3.7.6 requires a 2 ms factory default for every Stream Output. "
            "Use SET_STREAM_INFO for legal runtime offsets.")
    return value


def _stream_buffer_ns(stream: dict[str, Any], ctx: str, direction: str) -> int:
    """Every listener must meet the floor without truncation during packing."""
    length_ns = stream.get("buffer_length_ns", BUFLEN_DEFAULT_NS)
    if direction == "listener" and (
            type(length_ns) is not int or length_ns < BUFLEN_DEFAULT_NS):
        raise ConfigError(
            f"{ctx}.buffer_length_ns: must be an integer >= {BUFLEN_DEFAULT_NS} ns "
            "(Milan v1.2 5.3.3.4 listener buffer floor)")
    if direction == "listener" and length_ns > UINT32_MAX:
        raise ConfigError(
            f"{ctx}.buffer_length_ns: must be <= {UINT32_MAX} ns "
            "(IEEE 1722.1-2021 Table 7-8 listener buffer width)")
    return length_ns


def _validate_stream_formats(formats: Sequence[str], ctx: str, family: str) -> None:
    """Validate the final list, including derived listener family entries."""
    if len(formats) > MAX_STREAM_FORMATS:
        raise ConfigError(
            f"{ctx}: format count {len(formats)} exceeds {MAX_STREAM_FORMATS} "
            "(IEEE 1722.1-2021 Table 7-8; final list including derived entries)")
    family_word = int(CRF_FORMAT_DEFAULT, 16) if family == "CRF" else aaf_pcm32(0)
    if any(int(word, 16) >> 56 != family_word >> 56 for word in formats):
        raise ConfigError(
            f"{ctx}: must contain only {family} formats "
            "(Milan v1.2 5.3.3.4; AAF/CRF families must not mix)")
    if family == "CRF" and any(word != CRF_FORMAT_DEFAULT for word in formats):
        raise ConfigError(
            f"{ctx}: CRF format must be {CRF_FORMAT_DEFAULT} "
            "(Milan v1.2 7.3.2 Table 7.1)")


def _crf_format(value: Any, ctx: str) -> str:
    """A declared CRF input or output uses the one Milan format word."""
    word = _fmt64(value, ctx)
    _validate_stream_formats([word], ctx, "CRF")
    return word


def _streams(lst, ctx, direction, rate_hz=48000):
    if not isinstance(lst, list) or not lst:
        raise ConfigError(f"{ctx}: needs at least one {direction} stream")
    if len(lst) > 16:
        raise ConfigError(f"{ctx}: {len(lst)} streams (max 16 per direction)")
    out = []
    for k, s in enumerate(lst):
        sctx = f"{ctx}[{k}]"
        ch = _req(s, "channels", sctx)
        if not (isinstance(ch, int) and 1 <= ch <= 32):
            raise ConfigError(f"{sctx}: channels {ch} outside 1..32")
        # A config states the CURRENT format (formats[0]) and nothing else it
        # does not have to: the default is the Base format for this stream's
        # own channel count at the AUDIO_UNIT's rate, and Milan 6.4's family
        # is DERIVED below rather than transcribed into every config, where a
        # hand-copied encoding rots out of sight (endstation_arty_4x4 carried
        # a ut entry capped at 4 channels, so its Stream Inputs advertised
        # neither the 6- nor the 8-channel 48 kHz Base format).
        fmts = s.get("formats", [])
        if not isinstance(fmts, list):
            raise ConfigError(f"{sctx}.formats: must be a list of quoted hexadecimal strings")
        fmts = fmts or [f"0x{aaf_pcm32(ch, rate_hz):016X}"]
        fmts = [_fmt64(f, f"{sctx}.formats") for f in fmts]
        # IEEE 1722-2016 Annex I.2.4: "The ut field shall be set to zero (0)
        # when the stream format is the current format of the stream and when
        # used in a SET_STREAM_FORMAT command." formats[0] IS the current
        # format (1722.1-2021 7.2.6), so a ut entry may never lead the list.
        head = base_format_rate(fmts[0])
        if head and head[2]:
            raise ConfigError(
                f"{sctx}.formats: {fmts[0]} carries the AVTP I.2.4 'up to' "
                f"bit and is formats[0], which 1722.1-2021 7.2.6 reports as "
                f"current_format - I.2.4 requires ut = 0 there")
        if direction == "listener":
            for f in fmts:
                row = base_format_rate(f)
                if row and row[2]:
                    raise ConfigError(
                        f"{sctx}.formats: {f} carries the AVTP I.2.4 'up to' "
                        f"bit. Milan v1.2 6.4's family completion is derived "
                        f"from the rate and 6.2's channel counts (see "
                        f"base_format_complete), so a config restating it is "
                        f"a second answer to the same question - and the one "
                        f"that goes stale, since only the config half can be "
                        f"written with the wrong channel count")
            fmts = base_format_complete(fmts)
        _validate_stream_formats(fmts, f"{sctx}.formats", "AAF")
        clusters = s.get("clusters", ch)
        if not (isinstance(clusters, int) and 1 <= clusters <= 32):
            raise ConfigError(f"{sctx}: clusters {clusters} outside 1..32")
        # Milan v1.2 5.3.3.9 requires every Stream Port Input to omit an
        # AUDIO_MAP descriptor, which is the descriptor-model signal for a
        # dynamically mapped input. This is an invariant, not an optional
        # capability switch: accepting a static listener would generate an
        # entity model a Milan PAAD-AE is forbidden to expose.
        #
        # Stream Port Outputs may be static or dynamic. The current media
        # fabric selects its capture crossbar as one image-wide mode, so the
        # load_config validation below requires all talkers to choose the
        # same mode rather than silently misrouting a mixed image.
        map_mode = s.get("map_mode",
                         "dynamic" if direction == "listener" else "static")
        if map_mode not in ("static", "dynamic"):
            raise ConfigError(f"{sctx}: map_mode '{map_mode}' not "
                              "static|dynamic")
        if direction == "listener" and map_mode != "dynamic":
            raise ConfigError(
                f"{sctx}: map_mode static is forbidden for a Stream Port "
                "Input; Milan v1.2 5.3.3.9 requires dynamic mappings on "
                "every Stream Port Input")
        # USER 08-01: talkers may be dynamic too. Milan 5.3.3.9 leaves
        # Stream Port Outputs free, and 5.4.2.26-28 make GET/ADD/REMOVE a
        # SHALL for "each Stream Port Output that has no Audio Map" - a
        # dynamic talker port drops its AUDIO_MAP descriptor and the RTL
        # `AEM_ODYNMAP engine serves the commands and drives the capture
        # crossbar.
        map_page = s.get("map_page")
        if map_page is not None:
            if map_mode != "dynamic":
                raise ConfigError(f"{sctx}: map_page needs map_mode dynamic")
            if not (isinstance(map_page, int) and 1 <= map_page <= 11):
                raise ConfigError(f"{sctx}: map_page {map_page} outside "
                                  "1..11 (RTL GET scratch bound)")
        out.append(dict(
            name=s.get("name", f"Stream {'In' if direction == 'listener' else 'Out'} {k}"),
            channels=ch, formats=fmts, clusters=clusters,
            map_mode=map_mode, map_page=map_page,
            buffer_length_ns=_stream_buffer_ns(s, sctx, direction),
        ))
        if direction == "talker":
            out[-1]["presentation_time_offset_ns"] = _factory_offset(s, sctx)
        elif "presentation_time_offset_ns" in s:
            raise ConfigError(f"{sctx}.presentation_time_offset_ns belongs "
                              "to Stream Outputs, not listener acceptance")
    return out


# --------------------------------------------------- cluster/port layout ----
@dataclass(frozen=True)
class ClusterRules:
    """Everything EXCEPT the streams that decides a port's cluster block.

    These five travelled together as five positional arguments of
    `cluster_layout` and are read as one thing by every helper below:

      policy          one of CLUSTER_POLICIES.
      iface_channels  audio_interface.channels - the declared wire width.
      phys            per-direction physical widths {"render", "capture"},
                      or None for "as wide as the interface" (legacy).
      pools           the D8 role-pool declaration, or None/{} for none.
      lb_backed       does THIS build elaborate the rx -> talker LOOP bucket
                      (task #65), so a loopback cluster may be a power-on
                      source.
      render_ports    which input ports own the physical render channels
                      (#584): `every` (D8) or `first` (all to input port 0,
                      in order).
    """
    policy: str
    iface_channels: int
    phys: dict = None
    pools: dict = None
    lb_backed: bool = True
    render_ports: str = "every"
    input_loopback: bool = False


def _cluster_widths(rules):
    """Physical cluster width per DIRECTION (render, capture). Default = the
    declared interface width; a platform that routes no audio pins declares 0
    and every cluster on it is honestly non-physical (see CLUSTER_ROLES)."""
    if rules.phys is None:
        return rules.iface_channels, rules.iface_channels
    return int(rules.phys["render"]), int(rules.phys["capture"])


def _effective_clusters(rules, stream):
    """The stream's cluster count after the policy has had its say."""
    if rules.policy == "cap-at-interface":
        return min(stream["clusters"], rules.iface_channels)
    return stream["clusters"]


def _legacy_pool(dir_base, n, ph):
    """Legacy policies: the wire-truth rule is stated PER DIRECTION
    ("physical interface channels bind in order to the first clusters
    per direction"), so a port's roles depend on where its block sits in
    its direction, not on the port index."""
    segs, off = [], 0
    n_phys = max(0, min(n, ph - dir_base))
    if n_phys:
        segs.append(dict(role="physical", offset=0, width=n_phys,
                         first=dir_base))
        off = n_phys
    if n - off:
        segs.append(dict(role="virtual", offset=off, width=n - off,
                         first=dir_base + off))
    return segs


#: The named refusal of a STREAM_PORT that would own no AUDIO_CLUSTER (#584).
#: Milan v1.2 5.3.3.8: each Stream Port Input and each Stream Port Output of
#: a Configuration contains at least one AUDIO_CLUSTER.
CLUSTER_MINIMUM_CHECK = "STREAM_PORT_CLUSTER_MINIMUM"


def _cluster_minimum_error(direction, port_index, detail):
    """The ConfigError every zero-cluster port is refused with, by name."""
    return ConfigError(
        f"{CLUSTER_MINIMUM_CHECK}: STREAM_PORT_{direction.upper()} "
        f"{port_index} would own no AUDIO_CLUSTER, and Milan v1.2 5.3.3.8 "
        f"requires at least one in every Stream Port Input and Output. "
        f"{detail}")


def _role_pool(rules, direction, port_index, widths, render_from=0):
    """D8 pools. Order is fixed so base_cluster arithmetic is readable:
    physical, then (talker ports only) pilot and loopback.

    WHICH INPUT PORTS OWN THE PHYSICAL RENDER CHANNELS is the config's
    `render_ports` (#584). Under `every` (D8, the default) each input port
    carries all of them. Under `first` every one of them binds to
    STREAM_PORT_INPUT 0's clusters, in order, the wire-truth rule D2 states
    per direction: `render_from` is how many the earlier input ports took (port
    0 takes them all), so a channel is owned by one cluster and its render key
    is never the projection of two. A single-listener
    shape (the 1x1) is the same under both: its port 0 takes them all.

    An input port left with none owns ONE `unrouted` mono cluster: Milan
    v1.2 5.3.3.8 asks for a cluster, not a jack, and the cluster's name and
    its invalid projection say it reaches no pin."""
    ph_render, ph_capture = widths
    pools = rules.pools or {}
    segs, off = [], 0
    loop_width = min(8, 64 - ph_render - port_index * 8) if rules.input_loopback else 0
    if rules.render_ports != "first":
        render_from = 0
    if direction == "input":
        roles = (("physical", max(0, ph_render - render_from)),
                 ("input_loopback", loop_width))
    else:
        roles = (("physical", ph_capture),
                 ("input_loopback", loop_width),
                 ("pilot", 1 if pools.get("pilot") else 0),
                 ("loopback", int(pools.get("loopback", 0))))
    for role, width in roles:
        if width > 0:
            first = (render_from if role == "physical" and direction == "input"
                     else port_index * 8 if role == "input_loopback"
                     else port_index if role == "loopback" else 0)
            segs.append(dict(role=role, offset=off, width=width, first=first))
            off += width
    if not segs and direction == "input":
        return [dict(role="unrouted", offset=0, width=1, first=port_index)]
    if not segs:
        raise _cluster_minimum_error(
            direction, port_index,
            "Under cluster_mapping.policy role-pools every declared pool "
            "(physical/pilot/loopback) is 0 wide; declare at least one pool "
            "(audio_interface.cluster_mapping.pools) or use another policy")
    return segs


def _input_ports(listeners, rules):
    """The STREAM_PORT_INPUT list, one port per listener stream, each with
    its contiguous cluster block and pool segments."""
    widths = _cluster_widths(rules)
    ph_render = widths[0]
    ports_in, base, next_map, dir_base = [], 0, 0, 0
    for i, s in enumerate(listeners):
        if rules.policy == "role-pools":
            bound = sum(g["width"] for p in ports_in for g in p["pool"]
                        if g["role"] == "physical")
            pool = _role_pool(rules, "input", i, widths, render_from=bound)
            n = sum(g["width"] for g in pool)
        else:
            n = _effective_clusters(rules, s)
            pool = _legacy_pool(dir_base, n, ph_render)
        dyn = s.get("map_mode", "dynamic") == "dynamic"
        ports_in.append(dict(index=i, stream_index=i, clusters=n,
                             base_cluster=base,
                             maps=0 if dyn else 1,
                             base_map=0 if dyn else next_map,
                             map_mode=s.get("map_mode", "dynamic"),
                             map_page=s.get("map_page"), pool=pool))
        if not dyn:
            next_map += 1
        base += n
        dir_base += n
    return ports_in


def _settle_map_page(ports_in):
    """The ONE GET_AUDIO_MAP partition size every dynamic port shares.

    The RTL page origin (map_index * PAGE) is a constant multiply, so PAGE is
    a single elaboration constant. Milan 5.4.2.26 only bounds a subset's SIZE
    ("disjoint subsets whose size does not exceed 176") and requires the
    partitioning to be fixed for a Configuration - it never requires equal
    subsets - so one shared bound is conformant and a port with fewer clusters
    than the page simply gets number_of_maps = 1 with a short last partition.
    An EXPLICIT map_page must agree across dynamic ports; left unset it
    defaults to the widest port, capped at 8."""
    dynp = [p for p in ports_in if p["map_mode"] == "dynamic"]
    if not dynp:
        return
    explicit = {p["map_page"] for p in dynp if p["map_page"] is not None}
    if len(explicit) > 1:
        raise ConfigError(
            "every map_mode-dynamic listener must declare the SAME "
            f"map_page (one RTL partition constant); got "
            f"{sorted(explicit)}")
    page = explicit.pop() if explicit \
        else max(1, min(max(p["clusters"] for p in dynp), 8))
    if not 1 <= page <= 11:
        raise ConfigError(f"map_page {page} outside 1..11 (RTL "
                          "GET_AUDIO_MAP scratch bound)")
    for p in dynp:
        p["map_page"] = page


def _output_ports(talkers, rules, base, next_map):
    """The STREAM_PORT_OUTPUT list. `base` and `next_map` continue the
    cluster and AUDIO_MAP numbering the input ports already consumed."""
    widths = _cluster_widths(rules)
    ph_capture = widths[1]
    ports_out, dir_base = [], 0
    for j, s in enumerate(talkers):
        if rules.policy == "role-pools":
            pool = _role_pool(rules, "output", j, widths)
            n = sum(g["width"] for g in pool)
        else:
            n = _effective_clusters(rules, s)
            pool = _legacy_pool(dir_base, n, ph_capture)
        dyn = s.get("map_mode", "static") == "dynamic"
        ports_out.append(dict(index=j, stream_index=j, clusters=n,
                              base_cluster=base,
                              maps=0 if dyn else 1,
                              base_map=0 if dyn else next_map,
                              map_mode=s.get("map_mode", "static"),
                              pool=pool,
                              # task #65: does THIS BUILD elaborate the rx ->
                              # talker LOOP bucket? Read by primary_segment,
                              # so a loopback cluster can never become the
                              # power-on source of a build without the lane.
                              lb_backed=rules.lb_backed))
        if not dyn:
            next_map += 1
        base += n
        dir_base += n
    return ports_out


def cluster_layout(
        listeners: list[dict[str, Any]],
        talkers: list[dict[str, Any]],
        rules: ClusterRules,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """USER decision: ONE STREAM_PORT per stream. Each listener stream gets a
    STREAM_PORT_INPUT, each talker stream a STREAM_PORT_OUTPUT; every port
    owns a contiguous AUDIO_CLUSTER block and exactly one AUDIO_MAP whose
    cluster offsets are RELATIVE to the port's base_cluster (1722.1-2021
    7.2.19). AUDIO_MAP descriptor indexes: input ports first (map i = port
    i), then output ports (map len(L)+j = port j).

    Cluster-count policy (USER decision, config-selectable):
      cluster-per-stream-channel - the stream's `clusters` field verbatim
        (default = channels).
      cap-at-interface - min(clusters, physical interface channels/direction):
        clusters model real endpoints, never more than the wire has.
      role-pools (D8) - the port's cluster count is NOT the stream's
        `clusters` at all: it is the sum of the declared ROLE POOLS
        (physical / pilot / loopback), each width derived from the
        platform declaration. `clusters` is then unused for that port and the
        config says so. An input port that the physical render channels do
        not reach owns one `unrouted` mono cluster instead (#584).

    Every port of every policy owns at least one cluster, or the layout is
    refused by name, STREAM_PORT_CLUSTER_MINIMUM (Milan v1.2 5.3.3.8).

    Every port comes back with a `pool` list of {role, offset, width}
    segments covering 0..clusters-1 exactly, which is what names the
    AUDIO_CLUSTERs (D10) and what the AUDIO_MAP is written against.
    Returns (ports_in, ports_out)."""
    if rules.policy not in CLUSTER_POLICIES:
        raise ConfigError(
            f"cluster policy '{rules.policy}' not in {CLUSTER_POLICIES}")
    # map_mode dynamic (gaps item 8): the port carries NO AUDIO_MAP
    # (7.2.13 number_of_maps=0, base_map ignored) - static maps are
    # renumbered contiguously so the descriptor set stays gapless.
    ports_in = _input_ports(listeners, rules)
    _settle_map_page(ports_in)
    ports_out = _output_ports(
        talkers, rules,
        base=sum(p["clusters"] for p in ports_in),
        next_map=sum(p["maps"] for p in ports_in))
    validate_cluster_minimum(ports_in, ports_out)
    return ports_in, ports_out


def validate_cluster_minimum(ports_in: list[dict[str, Any]],
                             ports_out: list[dict[str, Any]]) -> None:
    """STREAM_PORT_CLUSTER_MINIMUM over a RESOLVED layout, both directions and
    every policy (#584; Milan v1.2 5.3.3.8). The pool builders cannot emit an
    empty port today; this is the one check that says so whatever produced
    the layout, and the builder suite drives it with resolved layouts."""
    for direction, ports in (("input", ports_in), ("output", ports_out)):
        for port in ports:
            if int(port["clusters"]) < 1 or not port.get("pool", [None]):
                raise _cluster_minimum_error(
                    direction, port["index"],
                    f"Its resolved cluster block is {port['clusters']} wide.")


#: static-AUDIO_MAP source preference under role-pools: the segment the
#: stream channels are wired to at power-on. Physical first where it exists;
#: on a board with no audio pins a talker falls through to LOOPBACK, which is
#: the point of D8's loopback lane (USER 2026-07-28: "For the AX Loopback,
#: use the loopback cluster created").
#:
#: task #65: LOOPBACK is only a candidate when the build ELABORATES the lane
#: (cluster_mapping.fabric.loopback_lane -> milan_soc --loopback-lane ->
#: milan_datapath LOOPBACK_P). It used to be preferred unconditionally, and
#: on the AX - which routes no audio pins, so physical is 0 wide and the
#: fall-through always reached loopback - that put EVERY talker stream
#: channel on a cluster whose fabric source did not exist. The map read
#: perfectly in Hive and the wire carried digital silence. A power-on mapping
#: may only name a source this build can actually produce; Milan v1.2 5.3.9.1
#: makes the alternative explicit and legal ("each channel of each Stream
#: Output ... is either NOT MAPPED or mapped to a channel of an Audio
#: Cluster"), and 5.4.2.26 requires GET_AUDIO_MAP to answer with zero
#: mappings for a subset that has none - so declaring less is conformant,
#: while declaring a source that cannot exist is merely undetectable.
PRIMARY_ROLE_ORDER = {
    "input": ("physical", "input_loopback", "virtual"),
    "output": ("physical", "input_loopback", "loopback", "pilot", "virtual"),
}


def primary_segment(port: dict[str, Any],
                    direction: str) -> dict[str, Any] | None:
    """The pool segment this port's static AUDIO_MAP wires its stream
    channels to (1722.1 7.2.19 offsets are port-relative, so this is just an
    offset inside the port's own pool).

    A segment whose fabric source this build did not elaborate is not a
    candidate: `lb_backed` False drops the loopback pool from the preference
    walk (the clusters still EXIST and a controller may still map to them -
    they simply are not what the entity wakes up claiming). Absent key =
    backed, so every caller that predates task #65 is unchanged."""
    by_role = {g["role"]: g for g in port["pool"]}
    if not port.get("lb_backed", True):
        by_role.pop("loopback", None)
    for role in PRIMARY_ROLE_ORDER[direction]:
        if role in by_role:
            return by_role[role]
    return port["pool"][0] if port["pool"] else None


class _ClusterNaming:
    """Everything a cluster namer needs, resolved once per port.

    The namers below take this instead of reaching back into `cfg`, so each
    one is readable on its own and the dispatch table is a table rather than a
    branch chain that happens to close over local variables."""

    def __init__(self, cfg, direction):
        self.label = IFACE_LABEL.get(cfg["interface"]["kind"], "AUDIO")
        #: a cluster on a STREAM_PORT_INPUT is what the entity plays OUT
        self.way = "Out" if direction == "input" else "In"
        self._names = cfg["interface"].get("channel_names") or []
        #: the received stream channel space, in {stream, channel} order: what
        #: a loopback cluster actually offers a talker.
        self.rx = [(si, ch) for si, s in enumerate(cfg["listeners"])
                   for ch in range(s["channels"])]

    def chname(self, k: int, fallback: str) -> str:
        """Interface channel `k`'s configured name, or `fallback` when the
        config named fewer channels than this port has clusters."""
        return self._names[k] if k < len(self._names) else fallback

    def rx_index(self, stream: int) -> int:
        """Where `stream`'s channel space starts, or 0 if it has none."""
        return next((k for k, (si, ch) in enumerate(self.rx)
                     if si == stream and ch == 0), 0)


def _name_physical(ctx, first, n):
    return f"{ctx.label} {ctx.way} {ctx.chname(first + n, str(first + n))}"


def _name_virtual(ctx, first, n):
    return f"Virtual {ctx.way} {first + n}"


def _name_pilot(ctx, first, n):
    return "Pilot Tone"


def _name_unrouted(ctx, first, n):
    """#584: the one cluster of an input port the render channels do not
    reach, named for what it is - a destination of stream `first` that
    reaches no pin."""
    return f"Unrouted S{first}"


def _name_input_loopback(ctx, first, n):
    """A stable destination identity, unaffected by live input mappings."""
    return f"Input Loopback {first + n}"


def _name_loopback(ctx, first, n):
    """Walk the rx channel space from THIS talker's own stream index, so
    talker t defaults to rx stream t (per-channel-distinct audio, not eight
    copies of one). With no receive stream at all there is no channel space to
    walk and the cluster is named by its own offset."""
    if not ctx.rx:
        return f"Loopback ch {n}"
    si, ch = ctx.rx[(ctx.rx_index(first) + n) % len(ctx.rx)]
    return f"Loopback S{si} {ctx.chname(ch, f'ch {ch}')}"


#: one namer per pool role. The set is closed: `legacy_pool` emits physical
#: and virtual, `role_pool` emits physical, pilot, loopback and unrouted, and
#: nothing else constructs a pool entry. Naming them in a table rather than an
#: if/elif chain ending in a bare `else` means a role this builder does not
#: know is refused by name instead of silently named as a loopback channel.
CLUSTER_NAMERS = {
    "physical": _name_physical,
    "virtual":  _name_virtual,
    "pilot":    _name_pilot,
    "loopback": _name_loopback,
    "unrouted": _name_unrouted,
    "input_loopback": _name_input_loopback,
}


def cluster_names(cfg: dict[str, Any], port: dict[str, Any],
                  direction: str) -> list[str]:
    """D10: one object_name per cluster of this port, in offset order.

    1722.1-2021 6.2.2.8 lists `object_name` among the fields EXCLUDED from
    "the structure of the data model", so renaming clusters must NOT move
    entity_model_id - and it does not: model_shape() never sees a name."""
    ctx = _ClusterNaming(cfg, direction)
    out = []
    for group in port["pool"]:
        role = group["role"]
        namer = CLUSTER_NAMERS.get(role)
        if namer is None:
            raise ConfigError(
                f"cluster naming: pool role {role!r} on STREAM_PORT_"
                f"{direction.upper()} {port.get('index')} has no namer. "
                f"Known roles: {', '.join(sorted(CLUSTER_NAMERS))}")
        first = group.get("first", 0)
        out.extend(namer(ctx, first, n) for n in range(group["width"]))
    assert len(out) == port["clusters"]
    return out


# ------------------------------------------------------------ lwSRP table ---
def srp_frame_geometry(channels: int, rate_hz: int,
                       intervals_ps: int) -> dict[str, int]:
    """AAF-PCM32 frame geometry for ONE class-interval frame, from the
    KL_aaf_packetizer contract (its header states the identity: payload =
    SAMPLES_PER_FRAME x C x 4 octets, so the L2 frame is 42 + 24*C bytes at
    48 kHz - C=2 is the golden 90-byte shape the RTL byte-compare gate pins).

    MaxFrameSize for the MSRP TSpec is the AVTPDU (MSDU), never the L2
    frame: the 802.1Q idleSlope overhead of 42 already carries the Ethernet
    header + VLAN tag, so MaxFrameSize + 42 == the exact wire slot
    (preamble 8 + eth 14 + VLAN 4 + AVTPDU + FCS 4 + IPG 12)."""
    if rate_hz % intervals_ps:
        raise ConfigError(
            f"sampling_rate_hz {rate_hz} is not a whole number of samples "
            f"per class interval ({intervals_ps}/s) - no integer AAF frame")
    spf = rate_hz // intervals_ps
    payload = spf * channels * AAF_SAMPLE_OCTETS
    avtpdu = AVTP_AAF_HDR_BYTES + payload
    return dict(samples_per_frame=spf, payload_bytes=payload,
                avtpdu_bytes=avtpdu, l2_frame_bytes=L2_HDR_BYTES + avtpdu,
                #: what the TSpec DECLARES: Table 4.4's 24*N + 24 + 1. Kept
                #: apart from avtpdu_bytes on purpose - the headroom octet is
                #: not on the wire, so l2_frame_bytes must not carry it.
                max_frame_bytes=avtpdu + MILAN_TSPEC_HEADROOM_B)


def srp_idle_slope_bps(max_frame_bytes: int, interval_frames: int,
                       intervals_ps: int) -> int:
    """Class-A idleSlope, bits/s - MILAN v1.2 4.3.3.2's recipe run as FOUR
    STEPS, the form KL_lwsrp_bw_gate uses since 0x0020.

        F = MaxFrameSize + 22          eth hdr + VLAN tag + FCS
        if F < 68: F = 68              minimum TAGGED frame - a CLAMP
        W = F + 20                     preamble + IPG
        bits/s = W x MaxIntervalFrames x 8000 x 8

    The steps are kept separate rather than folded into (MaxFrameSize + 42)
    because that fold IS steps 1 and 3 added together and DROPS step 2. The
    result is right for every frame big enough not to need the clamp, so it
    looks correct until a short stream hits it: the CRF Media Clock at
    MaxFrameSize 29 reserves 5376 kb/s folded against the mandated 5632, and
    starving CRF destabilises the media clock of every listener downstream."""
    f = max_frame_bytes + SRP_L2_OVERHEAD_B
    if f < SRP_MIN_L2_BYTES_B:
        f = SRP_MIN_L2_BYTES_B
    return (f + SRP_WIRE_OVERHEAD_B) * interval_frames * intervals_ps * 8


@dataclass(frozen=True)
class SrpShape:
    """What a reservation is computed AGAINST: the streams that declare it,
    the clock they run on, and the port it has to fit in.

    `wire_channels` is the channels_per_frame the FRAMER emits
    (framer_wire_channels): 802.1Q 35.2.2.8.4 a) defines MaxFrameSize as
    "the maximum frame size that the Talker WILL PRODUCE, excluding any
    overhead for media-specific framing" - the wire, never the declaration.
    Deriving from the declared channel count is how the 2026-07-28 bench
    measured a TSpec of a frame nobody sent (declared-8ch MSDU announced
    while the wire carried the 2ch 72-byte one). None = fall back to the
    declaration (legacy callers/tests only; load_config always passes it).
    """
    listeners: list
    talkers: list
    clocking: dict
    cons: dict
    binfo: dict
    wire_channels: int = None


def _srp_section(raw):
    """SRP_DEFAULTS overlaid with the config's `srp:` section, nothing
    validated yet - the refusals are _srp_validate's, in one place."""
    raw = raw or {}
    if not isinstance(raw, dict):
        raise ConfigError("srp: must be a mapping")
    tm = raw.get("timers_ms") or {}
    ts = raw.get("tspec") or {}
    if not isinstance(tm, dict) or not isinstance(ts, dict):
        raise ConfigError("srp.timers_ms / srp.tspec must be mappings")
    s = dict(SRP_DEFAULTS)
    for k in ("sr_class", "vid", "stream_dmac_base", "accumulated_latency_ns",
              "class_queue", "enable_at_reset", "talker_declare_at_reset",
              "bandwidth_limit_pct", "rtl_table"):
        if k in raw:
            s[k] = raw[k]
    for k, key in (("join", "join_time_ms"), ("leave", "leave_time_ms"),
                   ("leaveall", "leaveall_time_ms")):
        if k in tm:
            s[key] = tm[k]
    if "policy" in ts:
        s["tspec_policy"] = ts["policy"]
    if "max_frame_bytes" in ts:
        s["max_frame_bytes"] = ts["max_frame_bytes"]
    if "interval_frames" in ts:
        s["interval_frames"] = ts["interval_frames"]
    return s


def _srp_validate(s, cons):
    """Every range/type refusal the normalized section is subject to, in the
    order a reader of the config would meet them. Returns the SR class
    record the section selected."""
    if s["sr_class"] not in SRP_SR_CLASSES:
        raise ConfigError(f"srp.sr_class '{s['sr_class']}' unknown - Milan "
                          f"v1.2 5.6 defines {sorted(SRP_SR_CLASSES)} for a "
                          "Milan end station")
    cls = SRP_SR_CLASSES[s["sr_class"]]
    if not (isinstance(s["vid"], int) and 1 <= s["vid"] <= 4094):
        raise ConfigError(f"srp.vid {s['vid']} outside 1..4094 (VID 0 is the "
                          "priority-tagged/no-VLAN encoding - an SR stream on "
                          "VID 0 floods UNSHAPED)")
    if s["vid"] != 2:
        raise ConfigError("srp.vid must be 2 at startup: Milan v1.2 "
                          "4.2.7.2.1; runtime Domain adoption is independent")
    for leaf, key, expected in (("join", "join_time_ms", 200),
                                ("leave", "leave_time_ms", 5000),
                                ("leaveall", "leaveall_time_ms", 10000)):
        if type(s[key]) is not int or s[key] != expected:
            raise ConfigError(
                f"srp.timers_ms.{leaf} must be {expected}: fixed Milan v1.2 "
                "4.2.7.1.1 Table 4.3 profile; leaveall names the 10000 ms "
                "lower bound of the randomized 10-15 s interval")
    if not (isinstance(s["class_queue"], int)
            and 0 <= s["class_queue"] < (1 << SRP_QUEUE_BITS)):
        raise ConfigError(f"srp.class_queue {s['class_queue']} does not fit "
                          f"LWSRP_CTRL[4:2] ({SRP_QUEUE_BITS} bits)")
    if s["class_queue"] >= cons["num_queues"]:
        raise ConfigError(f"srp.class_queue {s['class_queue']} >= the board's "
                          f"{cons['num_queues']} shaper queues")
    if s["tspec_policy"] != "derived":
        raise ConfigError("srp.tspec.policy must be derived: the processor "
                          "uses wire TSpec (Milan v1.2 4.3.3.2 Table 4.4); "
                          "pinned policy has no product consumer")
    if not (type(s["interval_frames"]) is int
            and 1 <= s["interval_frames"] <= 0xFFFF):
        raise ConfigError(f"srp.tspec.interval_frames {s['interval_frames']} "
                          "outside 1..65535 (TSpec MaxIntervalFrames is 16 bit)")
    if s["interval_frames"] != 1:
        raise ConfigError("srp.tspec.interval_frames must be 1: Milan v1.2 "
                          "4.3.3.2 Table 4.4 fixed wire TSpec")
    if not (type(s["max_frame_bytes"]) is int
            and 1 <= s["max_frame_bytes"] <= 0xFFFF):
        raise ConfigError(f"srp.tspec.max_frame_bytes {s['max_frame_bytes']} "
                          "outside 1..65535 (TSpec MaxFrameSize is 16 bit)")
    if not (type(s["bandwidth_limit_pct"]) is int
            and 1 <= s["bandwidth_limit_pct"] <= 75):
        raise ConfigError(f"srp.bandwidth_limit_pct {s['bandwidth_limit_pct']} "
                          "outside 1..75 (build-time budget, not the live "
                          "admission ceiling; IEEE 802.1Q 34.3.1)")
    return cls


def _srp_dmac(s):
    """Return the legacy table DMAC as an int, normalizing `maap` in `s`."""
    # The table needs a concrete base even though live destinations come
    # from MAAP. Numeric values remain scratch and never permit pruning it.
    if isinstance(s["stream_dmac_base"], str) and \
            s["stream_dmac_base"].strip().lower() == SRP_DMAC_DYNAMIC:
        s["stream_dmac_base"] = SRP_DEFAULTS["stream_dmac_base"]
    dmac = _hex_text(s["stream_dmac_base"], MAC48_MAX.bit_length(),
                     "srp.stream_dmac_base", "a hex MAC-48")
    if not (dmac >> 40) & 1:
        raise ConfigError(f"srp.stream_dmac_base {s['stream_dmac_base']} is "
                          "not a MULTICAST address (I/G bit clear) - an AAF "
                          "stream DMAC must come from the MAAP range")
    return dmac


def _srp_reset_bits(s):
    """The three booleans that are single BITS of a generated reset word."""
    # LWSRP_CTRL[0] / [1] are SINGLE BITS of the reset word milan_csr.sv now
    # compiles in from the generated header; a non-boolean shifts straight
    # into the neighbouring field (2 << 1 lands in class_queue[0]) and would
    # be emitted without complaint.
    for k in ("enable_at_reset", "talker_declare_at_reset"):
        if not isinstance(s[k], bool):
            raise ConfigError(
                f"srp.{k} must be a boolean (got {s[k]!r}) - it is ONE BIT of "
                f"the LWSRP_CTRL reset word hdl/common/csr/milan_csr.sv "
                f"compiles in; any other value shifts into class_queue")
    if not isinstance(s["rtl_table"], bool):
        raise ConfigError(
            f"srp.rtl_table must be a boolean (got {s['rtl_table']!r}) - it "
            f"decides whether this config OWNS the tracked generated RTL "
            f"headers ({CSR_DEFAULTS_REL})")


def _srp_rows(s, shape, cls, dmac, lat):
    """The lwSRP attribute rows - one reserving Talker row per talker stream,
    one declaring (reserving nothing) Listener row per listener. Returns
    (rows, total_idle_slope_bps of the talker rows)."""
    listeners, talkers = shape.listeners, shape.talkers
    wire_channels = shape.wire_channels
    # ---- per-talker TSpec ------------------------------------------------
    # Geometry from the WIRE width (see the docstring): with the
    # accountability gate holding declared == emitted the two derivations
    # agree numerically, but the tie must be structural - the constant that
    # drives KL_aaf_packetizer's chans field is the one the TSpec describes,
    # and the lwSRP engine's own talker rows already derive 24 + 24*C from
    # TCTX chans at runtime; this makes the provisioned rows agree with it
    # by construction.
    rate = shape.clocking["sampling_rate_hz"]
    rows, total_slope = [], 0
    for t, st in enumerate(talkers):
        geo = srp_frame_geometry(
            wire_channels if wire_channels is not None else st["channels"],
            rate, cls["intervals_ps"])
        mf = geo["max_frame_bytes"] if s["tspec_policy"] == "derived" \
            else s["max_frame_bytes"]
        if mf > 0xFFFF:
            raise ConfigError(f"streams.talkers[{t}]: derived MaxFrameSize "
                              f"{mf} exceeds the 16-bit TSpec field")
        slope = srp_idle_slope_bps(mf, s["interval_frames"],
                                   cls["intervals_ps"])
        total_slope += slope
        rows.append(dict(direction="talker", stream_index=t, name=st["name"],
                         channels=st["channels"], unique_id=t,
                         dest_mac=f"0x{dmac + t:012X}",
                         max_frame_bytes=mf,
                         interval_frames=s["interval_frames"],
                         latency_ns=lat, idle_slope_bps=slope,
                         l2_frame_bytes=geo["l2_frame_bytes"],
                         samples_per_frame=geo["samples_per_frame"]))
    # listener rows declare the Listener attribute; they reserve nothing
    for k, sl in enumerate(listeners):
        rows.append(dict(direction="listener", stream_index=k, name=sl["name"],
                         channels=sl["channels"], unique_id=None,
                         dest_mac=None, max_frame_bytes=0, interval_frames=0,
                         latency_ns=0, idle_slope_bps=0,
                         l2_frame_bytes=srp_frame_geometry(
                             sl["channels"], rate,
                             cls["intervals_ps"])["l2_frame_bytes"],
                         samples_per_frame=rate // cls["intervals_ps"]))
    return rows, total_slope


def _srp_budget(s, shape, cls, total_slope):
    """Fold the CRF media clock's own reservation into the class total and
    refuse a port that cannot carry the result. Returns
    (crf_tk_c, crf_slope_c, total_slope, limit_bps, link_bps)."""
    talkers, binfo = shape.talkers, shape.binfo
    link_bps = binfo["link_mbps"] * 1_000_000
    limit_bps = link_bps * s["bandwidth_limit_pct"] // 100
    #! the CRF Media Clock Output reserves too (Milan v1.2 7.3.3), and the
    #! bw-gate sums its slope into the SAME class A Sigma - so the ceiling
    #! check has to see it, or a shape that only fits WITHOUT its mandatory
    #! media clock would pass here and be refused on the wire.
    crf_tk_c = 1 if shape.clocking["crf_output"] else 0
    crf_slope_c = srp_idle_slope_bps(CRF_SRP_MAXFRAME_B, 1,
                                     cls["intervals_ps"]) if crf_tk_c else 0
    total_slope += crf_slope_c
    if total_slope > limit_bps:
        raise ConfigError(
            f"class-{s['sr_class']} reservation {total_slope} bps over "
            f"{len(talkers)} talker stream(s) + the CRF media clock "
            f"({crf_slope_c} bps) exceeds the "
            f"{s['bandwidth_limit_pct']}% ceiling of the "
            f"{binfo['link_mbps']} Mb/s port ({limit_bps} bps) - "
            "KL_lwsrp_bw_gate would refuse the excess streams (802.1Q "
            "34.3.1 / Milan v1.2 5.6). Reduce channels/streams or move the "
            "shape to a faster port.")
    return crf_tk_c, crf_slope_c, total_slope, limit_bps, link_bps


def load_srp(raw: dict[str, Any] | None,
             shape: SrpShape) -> dict[str, Any]:
    """Validate + normalize the optional `srp:` section and resolve every
    per-stream TSpec against `shape` (an SrpShape). Raises ConfigError on a
    contradictory reservation (unknown SR class, illegal VID/queue,
    over-subscribed class-A ceiling)."""
    listeners, talkers = shape.listeners, shape.talkers
    s = _srp_section(raw)
    cls = _srp_validate(s, shape.cons)
    dmac = _srp_dmac(s)
    lat = int(s["accumulated_latency_ns"])
    if not 0 <= lat <= 0xFFFFFFFF:
        raise ConfigError(f"srp.accumulated_latency_ns {lat} outside 32 bits")
    _srp_reset_bits(s)
    rows, total_slope = _srp_rows(s, shape, cls, dmac, lat)
    crf_tk_c, crf_slope_c, total_slope, limit_bps, link_bps = _srp_budget(
        s, shape, cls, total_slope)

    s.update(
        class_id=cls["class_id"], priority=cls["priority"],
        intervals_ps=cls["intervals_ps"], rank=SRP_RANK,
        prio_rank=(cls["priority"] << 5) | (SRP_RANK << 4),
        stream_dmac_base=f"0x{dmac:012X}", accumulated_latency_ns=lat,
        rows=rows, total_idle_slope_bps=total_slope,
        limit_bps=limit_bps, link_bps=link_bps,
        utilization_pct=round(100.0 * total_slope / link_bps, 2),
        # KL_lwsrp_top ctx row map (REGISTER_MAP 0x800 window): listener k ->
        # row k, talker t -> row (L-1)+t, row 0 = the legacy pair. Available
        # rows = N_CTX_P, which milan_datapath sizes at 2*N_STREAMS-1 since
        # 2026-07-26 (it was max(L, T), which refused every t>0 talker row).
        #
        # 2026-07-28: T also counts the CRF Media Clock Output, which is a
        # TALKER attribute row of its own at talker index max(L, T) - Milan
        # v1.2 7.3.3 carries the media clock stream under an SRP reservation
        # of class A, so it is a reservation like any other and not an
        # un-declared side channel.
        #
        # 2026-08-05 (VERSION 0x0023): +1 for the DEDICATED listener-0 row
        # (SRP_LSN0_ROW_C, the last row) - sink 0's Listener attribute no
        # longer aliases the software-owned legacy row 0, so every shape
        # needs L+T rows and the ctx index widened to 5 bits. An 8x8 shape
        # WITH a CRF output is 17 rows; the ConfigError below is the
        # builder-side twin of milan_datapath's srp_ctx_rows_guard.
        ctx_rows_required=len(listeners) + len(talkers) + crf_tk_c,
        ctx_rows_available=2 * max(len(listeners), len(talkers))
                           + crf_tk_c,
        # the CRF stream's own class A slope, already INSIDE
        # total_idle_slope_bps above; broken out so the media clock's share
        # of the class A budget is visible and never "optimised" away by
        # weakening the SR class (USER standing rule; Milan 7.3.3 fixes it
        # at class A).
        crf_idle_slope_bps=crf_slope_c,
    )
    if s["ctx_rows_required"] > (1 << SRP_CTX_IDX_BITS):
        raise ConfigError(
            f"{s['ctx_rows_required']} lwSRP attribute rows needed "
            f"(L+T incl the dedicated listener-0 row) but ctx_idx is "
            f"{SRP_CTX_IDX_BITS} bits = {1 << SRP_CTX_IDX_BITS} rows max")
    return s


def srp_reset_words(cfg: dict[str, Any]) -> dict[str, int]:
    """The 0x680 CSR group reset words this config implies. For a config with
    no `srp:` section these are EXACTLY the hand-written reset defaults in
    hdl/common/csr/milan_csr.sv (test gate 18a parses the RTL and compares)."""
    s = cfg["srp"]
    dmac = int(s["stream_dmac_base"], 16)
    return {
        "LWSRP_CTRL": (int(s["enable_at_reset"])
                       | (int(s["talker_declare_at_reset"]) << 1)
                       | (s["class_queue"] << 2)),
        "LWSRP_VID": s["vid"],
        "LWSRP_DMAC_LO": dmac & 0xFFFFFFFF,
        "LWSRP_DMAC_HI": (dmac >> 32) & 0xFFFF,
        "LWSRP_TSPEC": (s["interval_frames"] << 16) | s["max_frame_bytes"],
        "LWSRP_LATENCY": s["accumulated_latency_ns"],
    }


#: 0x680 group offsets, REGISTER_MAP.md "0x680 - lwSRP engine"
SRP_CSR_OFFSETS = {"LWSRP_CTRL": 0x680, "LWSRP_VID": 0x684,
                   "LWSRP_DMAC_LO": 0x688, "LWSRP_DMAC_HI": 0x68C,
                   "LWSRP_TSPEC": 0x690, "LWSRP_LATENCY": 0x6A0}

#: The values hdl/common/csr/milan_csr.sv carried as HAND-WRITTEN literals up
#: to and including 11944cd, before the include below made the config their
#: only source. Frozen here so the switch is provably a refactor: gate 20a
#: asserts emitted == frozen == the generated header == REGISTER_MAP, so a
#: config edit that would move a deployed reset word fails loudly instead of
#: silently re-elaborating the CSR block.
#: MOVED TWICE, DELIBERATELY, both times for the egress queue map:
#:   VERSION 0x0011 (6 queues): 0x0C -> 0x14. The class-A queue field widened
#:     from [3:2] to [4:2] and its reset moved from q3 to q5 - the queue the
#:     802.1Q-ordered map put SR class A on.
#:   VERSION 0x0014 (5 queues): 0x14 -> 0x10. The six-queue map missed
#:     placement on the xc7a100t by 282 slices, the spare queue was dropped and
#:     class A moved down to q4. The FIELD keeps its 3 bits (ceil(log2 5) = 3);
#:     only the reset value changed.
#: Both are REFLASH-VISIBLE changes; every other word is untouched.
SRP_FROZEN_RESETS = {"LWSRP_CTRL": 0x00000010, "LWSRP_VID": 0x00000002,
                     "LWSRP_DMAC_LO": 0xF000FE01, "LWSRP_DMAC_HI": 0x000091E0,
                     "LWSRP_TSPEC": 0x000100E0, "LWSRP_LATENCY": 0x00000000}
SRP_FROZEN_PRIO_RANK = 0x70          #: milan_csr's old SRP_PRIO_RANK_C literal

#: Where milan_csr.sv `include-s the emitted CSR defaults from. The path is
#: RELATIVE TO hdl/common/csr (Verilator resolves `include against -I/+incdir
#: and the CWD only, never against the including file), which every consumer
#: already carries as an include dir - exactly like gen/adp_shape_defaults.svh
#: next door.
#: The 0x680 REGISTERS THEMSELVES NO LONGER DRIVE ANYTHING (2026-08-12): the
#: applicant (hdl/ieee8021q/srp/**) is deleted. milan_csr.sv still `include-s
#: this header and still serves those words as an ABI software can read and
#: write, so the header stays generated and stays gated - a stale reset word
#: is still a wrong readback.
CSR_DEFAULTS_INCLUDE = "gen/lwsrp_csr_defaults.svh"
CSR_DEFAULTS_REL = "hdl/common/csr/" + CSR_DEFAULTS_INCLUDE

#: Same rule for the ADP shape, and this one is fully LOAD-BEARING. Both
#: milan_csr.sv (the RO 0x618/0x61C words) and milan_datapath.sv (which sizes
#: the protocol processor's source/sink arrays from ADP_TALKER_SRC_C /
#: ADP_LISTENER_SINK_C) `include this, so the config is the single definition
#: of how many streams the entity HAS.
ADP_SHAPE_INCLUDE = "gen/adp_shape_defaults.svh"
ADP_SHAPE_REL = "hdl/common/" + ADP_SHAPE_INCLUDE

#: THE AEM DESCRIPTOR ROM HAS NO RTL PATH ANY MORE. It used to be
#: `include-d by KL_aecp_aem_store.sv out of hdl/ieee17221/aecp/gen/; that
#: module and its whole directory are DELETED. The ROM is still generated
#: (the entity model is what the ADP shape counts and capability words are
#: DERIVED from, and the gates below read it) but it is written ONLY to
#: out/<cfg>/aecp_aem_rom.svh, never into hdl/ and never into
#: configs/generated/<cfg>/gen/ - a build artifact in an include dir is a
#: build artifact something will eventually compile.
AEM_ROM_OUT_NAME = "aecp_aem_rom.svh"

#: Per-config copies of the shape include, tracked so a harness or a build can
#: point its include path at ONE config's definition without regenerating
#: anything (tb/verilator/milan_dp elaborates the 4x4 and 8x8 shapes this way).
GEN_CONFIG_DIR = "configs/generated"

def _entity_model_image(cfg, overlay):
    """{filename: content} for the AEM image the descriptor store fetches.

    Delegates to avdecc/gen_aemi_image.py rather than restating the format:
    that module is itself only a join of gen_aem_store (the bytes) and the
    protocol processor's own packer (the layout), so this stays one hop from
    both authorities and cannot drift from either.

    The manifest carries the window from THIS config, which is also what
    generated the `ppmem` reservation above - the loader reads the base from
    here and never restates it.
    """
    for d in (ROOT / "avdecc",
              ROOT / "protocol-processor" / "hdl" / "aecp" / "desc"):
        if str(d) not in sys.path:
            sys.path.insert(0, str(d))
    import gen_aem_store as _aem
    import gen_desc_image as _img
    import gen_aemi_image as _join

    model = _aem.build_model(_aem.spec_from_overlay(overlay))
    # 576 = PP_DESC_LINE_BYTES_P. A descriptor longer than the store's line
    # buffer cannot be answered, and the packer is the only place that sees it.
    # build() also lints the model by default (processor 07 section 3.1, L6
    # and L10 among its rules) and refuses one the store cannot serve; gate
    # 36b holds this emitter to that.
    blob, report = _img.build(
        _join.model_to_document(model, _join.identity_from_overlay(overlay)),
        576)
    base = int(cfg["platform"]["pp_mem_phys"])
    manifest = {
        "desc_base": base,
        "resp_base": base + int(cfg["platform"]["pp_mem_bytes"]) - 0x1000,
        # the saved-state container's live window: the 64 KiB erase block
        # directly below the response buffer (milan_soc.py derives the same)
        "nvm_base": base + int(cfg["platform"]["pp_mem_bytes"]) - 0x1000 - 0x10000,
        # and the writer's private stage, one erase block below it
        "nvm_stage_base": base + int(cfg["platform"]["pp_mem_bytes"]) - 0x1000 - 0x20000,
        "window_bytes": int(cfg["platform"]["pp_mem_bytes"]),
        "image": "aem_desc.bin",
        "image_bytes": len(blob),
        # names the config this model IS, so a board and a bench can tell
        # whether the image on the board is the one they think it is
        "config": Path(str(cfg.get("source", ""))).name,
    }
    return {"aem_desc.bin": blob,
            "aem_desc.json": json.dumps(manifest, indent=1) + "\n",
            "aem_desc.map": report}


def emit_lwsrp_table(cfg: dict[str, Any]) -> dict[str, Any]:
    """The lwSRP reservation table this config defines: SR-class + timer +
    bandwidth constants (today hand-written in lwsrp_pkg.sv), the 0x680 CSR
    reset words (today hand-written in milan_csr.sv), the RTL elaboration
    parameters, and one provisioning record per stream."""
    s = cfg["srp"]
    return {
        "_schema": LWSRP_SCHEMA_ID,
        "_schema_version": LWSRP_SCHEMA_VERSION,
        "_generated_by": "sw/builder/endstation_builder.py",
        "_source_config": cfg["source"],
        "csr_base": 0x680,
        "sr_class": dict(name=s["sr_class"], class_id=s["class_id"],
                         priority=s["priority"], rank=s["rank"],
                         prio_rank=s["prio_rank"],
                         intervals_per_second=s["intervals_ps"]),
        "domain": dict(vid=s["vid"], class_id=s["class_id"],
                       priority=s["priority"]),
        "timers_ms": dict(join=s["join_time_ms"], leave=s["leave_time_ms"],
                          leaveall=s["leaveall_time_ms"]),
        "bandwidth": dict(limit_pct=s["bandwidth_limit_pct"],
                          link_bps=s["link_bps"], limit_bps=s["limit_bps"],
                          total_idle_slope_bps=s["total_idle_slope_bps"],
                          #! the media clock's share, already inside the total
                          crf_idle_slope_bps=s["crf_idle_slope_bps"],
                          utilization_pct=s["utilization_pct"],
                          frame_overhead_bytes=SRP_FRAME_OVERHEAD_B),
        "tspec_policy": s["tspec_policy"],
        "stream_dmac_base": s["stream_dmac_base"],
        "reset_words": {k: f"0x{v:08X}" for k, v in
                        srp_reset_words(cfg).items()},
        "csr_offsets": {k: f"0x{v:03X}" for k, v in SRP_CSR_OFFSETS.items()},
        "module_params": lwsrp_module_params(cfg),
        "ctx_rows": dict(required=s["ctx_rows_required"],
                         available=s["ctx_rows_available"],
                         index_bits=SRP_CTX_IDX_BITS,
                         row_map="listener k -> row k; talker t -> row "
                                 "(L-1)+t; row 0 = the legacy pair"),
        "rows": s["rows"],
    }


def lwsrp_module_params(cfg: dict[str, Any]) -> dict[str, int]:
    """Item-4 subtask 3: the config values that ARE module parameters today
    (milan_datapath -> KL_lwsrp_top / milan_csr), emitted as one table so a
    hand edit on either side is visible. Gate 18c parses the RTL."""
    L, T = len(cfg["listeners"]), len(cfg["talkers"])
    N = max(L, T)
    # 2026-07-28: the CRF Media Clock Output is a TALKER attribute row of its
    # own (Milan v1.2 7.3.3 - the media clock stream is carried under an SRP
    # reservation of class A). It sits at talker index N, hence ctx row
    # (N-1)+N, so a config that HAS one needs one more talker slot and one
    # more attribute row: N_CTX_P = L + T with T = N + 1 (the +1 over the
    # old L+T-1 is the DEDICATED listener-0 row, 2026-08-05 VERSION 0x0023).
    crf_tk = 1 if cfg["clocking"]["crf_output"] else 0
    return {
        "KL_lwsrp_top.CLK_FREQ_HZ_P": cfg["constraints"]["milan_clk_hz"],
        # N_CTX_P covers listener + talker attribute rows PLUS sink 0's own
        # row (L+T, and the datapath sizes it N_STREAMS + SRP_TALKERS_C);
        # the bw-gate stays TALKER-wide so aaf_stream_en_w still indexes by
        # talker index, and the CRF slope joins the SAME class A Sigma.
        "KL_lwsrp_top.N_CTX_P": N + (N + crf_tk),
        "KL_lwsrp_top.N_LISTENERS_P": N,
        "KL_lwsrp_top.N_TALKERS_P": N + crf_tk,
        "KL_lwsrp_bw_gate.N_STREAMS_P": N + crf_tk,
        "milan_datapath.N_STREAMS": max(L, T),
        "milan_datapath.MILAN_CLK_FREQ_HZ": cfg["constraints"]["milan_clk_hz"],
        "milan_csr.N_LISTENERS_P": L,
        "milan_csr.N_TALKERS_P": T,
        "milan_csr.NUM_QUEUES": cfg["constraints"]["num_queues"],
    }


def _lwsrp_svh_banner(cfg):
    """The generated file's header comment - what it is, where it came from
    and what still compiles it (nothing, since the engine was deleted)."""
    ln = []
    a = ln.append
    a("// SPDX-FileCopyrightText: 2026 Kebag Logic")
    a("// SPDX-License-Identifier: CERN-OHL-W-2.0")
    a("//--------------------------------------------------------------------"
      "-------//")
    a("//  File        : lwsrp_table.svh")
    a("//  Project     : Milan lwSRP  (IEEE 802.1Q MSRP/MVRP, Milan v1.2 "
      "5.6)")
    a("//")
    a("//  GENERATED by sw/builder/endstation_builder.py - DO NOT EDIT.")
    a(f"//  Source      : {cfg['source']}")
    a("//  Description : Deployment-variable half of the lwSRP contract - SR")
    a("//                class, MRP timers, bandwidth math and the 0x680 CSR")
    a("//                reset words - emitted from the declarative end-")
    a("//                station config so the config and the RTL can never")
    a("//                drift. REFERENCE ONLY: the lwSRP engine that")
    a("//                consumed this table (hdl/ieee8021q/srp/**) is")
    a("//                DELETED, so nothing compiles this file. The CSR-")
    a("//                facing subset that IS still compiled lives in")
    a("//                hdl/common/csr/gen/lwsrp_csr_defaults.svh and is")
    a("//                gated against milan_csr.sv by")
    a("//                sw/builder/test_builder.py (gates 18a/20a).")
    a("//                Include-only: no `default_nettype directive (it would")
    a("//                leak into the includer's scope) and no net decls.")
    a("//--------------------------------------------------------------------"
      "-------//")
    a("")
    return ln


def _lwsrp_svh_constants(cfg, table):
    """The scalar half of the contract: SR class, MRP timers, the class-A
    bandwidth math, the 0x680 reset words and the elaboration parameters."""
    s = cfg["srp"]
    ln = []
    a = ln.append
    a("  //! SR class (Milan v1.2 5.6: class A only for a Milan end station)")
    a(f"  localparam [7:0] LWSRP_CLASS_ID_C   = 8'd{s['class_id']};")
    a(f"  localparam [7:0] LWSRP_CLASS_PRIO_C = 8'd{s['priority']};")
    a(f"  localparam       LWSRP_RANK_C       = 1'b{s['rank']};")
    a("  //! PriorityAndRank byte: priority[7:5], rank[4], reserved[3:0]")
    a(f"  localparam [7:0] LWSRP_PRIO_RANK_C  = 8'h{s['prio_rank']:02X};")
    a("")
    a("  //! MRP timers (802.1Q Table 10-7)")
    a(f"  localparam int unsigned LWSRP_JOIN_TIME_MS_C     = "
      f"{s['join_time_ms']};")
    a(f"  localparam int unsigned LWSRP_LEAVE_TIME_MS_C    = "
      f"{s['leave_time_ms']};")
    a(f"  localparam int unsigned LWSRP_LEAVEALL_TIME_MS_C = "
      f"{s['leaveall_time_ms']:_};")
    a("")
    a("  //! Class-A bandwidth math: idleSlope[bps] = MaxIntervalFrames x")
    a("  //! (MaxFrameSize + 42) x 8 x 8000")
    a(f"  localparam int unsigned LWSRP_FRAME_OVERHEAD_C = "
      f"{SRP_FRAME_OVERHEAD_B};")
    a(f"  localparam int unsigned LWSRP_INTERVALS_PS_C   = "
      f"{s['intervals_ps']};")
    a(f"  localparam int unsigned LWSRP_BW_LIMIT_PCT_C   = "
      f"{s['bandwidth_limit_pct']};")
    a(f"  //! {s['bandwidth_limit_pct']} % of the {s['link_bps'] // 1_000_000}"
      f" Mb/s port")
    a(f"  localparam int unsigned LWSRP_BW_LIMIT_BPS_C   = {s['limit_bps']};")
    a("")
    a("  //! 0x680 CSR group reset words (REGISTER_MAP.md '0x680 - lwSRP')")
    for k, v in srp_reset_words(cfg).items():
        a(f"  localparam [31:0] {k + '_RST_C':<21} = "
          f"32'h{v >> 16:04X}_{v & 0xFFFF:04X};"
          f"  //! 0x{SRP_CSR_OFFSETS[k]:03X}")
    a("")
    a("  //! Elaboration parameters milan_datapath passes to the engine")
    a(f"  localparam int unsigned LWSRP_N_CTX_C      = "
      f"{table['module_params']['KL_lwsrp_top.N_CTX_P']};")
    a(f"  localparam int unsigned LWSRP_CLK_FREQ_C   = "
      f"{table['module_params']['KL_lwsrp_top.CLK_FREQ_HZ_P']};")
    a("")
    a("  //! Reservation table: one entry per stream, TALKERS FIRST then")
    a("  //! listeners. The 0x800 window row map is listener k -> ctx row k,")
    a("  //! talker t -> ctx row (L-1)+t, ctx row 0 = the legacy pair, so a")
    a("  //! shape needs L+T-1 ctx rows against the N_CTX_P available.")
    a(f"  localparam int unsigned LWSRP_STREAMS_C    = {len(s['rows'])};")
    a(f"  localparam int unsigned LWSRP_ROWS_REQ_C   = "
      f"{s['ctx_rows_required']};")
    a(f"  localparam int unsigned LWSRP_ROWS_AVAIL_C = "
      f"{s['ctx_rows_available']};")
    return ln


def _lwsrp_svh_rows(s):
    """The reservation table itself - one packed KL_lwsrp_ctx record per
    stream, talkers first."""
    ln = []
    a = ln.append
    a("  //! {dmac[119:72], prio_rank[71:64], max_frame[63:48],")
    a("  //! interval[47:32], latency[31:0]} - the KL_lwsrp_ctx record layout")
    a("  //! verbatim; listener entries carry zeros (their sid + DMAC arrive")
    a("  //! from the ACMP bind at run time).")
    a(f"  localparam [119:0] LWSRP_ROW_C [0:{len(s['rows']) - 1}] = '{{")
    for k, r in enumerate(s["rows"]):
        dm = int(r["dest_mac"], 16) if r["dest_mac"] else 0
        word = (dm << 72) | (s["prio_rank"] << 64) \
            | (r["max_frame_bytes"] << 48) | (r["interval_frames"] << 32) \
            | r["latency_ns"]
        tail = "," if k < len(s["rows"]) - 1 else ""
        a(f"    120'h{word:030X}{tail}  //! {r['direction']} "
          f"{r['stream_index']}: {r['channels']}ch, "
          f"slope {r['idle_slope_bps']} bps")
    a("  };")
    return ln


def emit_lwsrp_svh(cfg: dict[str, Any], table: dict[str, Any]) -> str:
    """SystemVerilog include with the lwSRP table constants. Include-only: it
    deliberately carries NO `default_nettype directive (that would leak into
    the including file's scope) and declares no nets."""
    ln = _lwsrp_svh_banner(cfg)
    ln.append("`ifndef LWSRP_TABLE_SVH")
    ln.append("`define LWSRP_TABLE_SVH")
    ln.append("")
    ln.extend(_lwsrp_svh_constants(cfg, table))
    ln.extend(_lwsrp_svh_rows(cfg["srp"]))
    ln.append("")
    ln.append("`endif  // LWSRP_TABLE_SVH")
    ln.append("")
    return "\n".join(ln)


def emit_csr_defaults_svh(cfg: dict[str, Any]) -> str:
    """The CSR-facing SUBSET of the lwSRP table, as the SystemVerilog include
    hdl/common/csr/milan_csr.sv actually compiles (`include
    "gen/lwsrp_csr_defaults.svh"). Everything here was a hand-written literal
    in that file up to 11944cd; the config is the only source now.

    Deliberately a SUBSET, not emit_lwsrp_svh(): milan_csr consumes seven
    constants, and dragging the full table (SR class, MRP timers, the 120-bit
    per-stream row array) into the CSR block would put ~20 unused localparams
    and an unpacked array into every milan_csr elaboration. Both files are
    written from ONE config in ONE pass, and gate 20a compares them word for
    word, so the subset can never disagree with the table.

    Include-only, exactly like gen/adp_shape_defaults.svh next door: no
    `default_nettype (it would leak into the includer's scope), no include
    guard (these are MODULE-scope localparams - a second including module in
    the same compilation unit must get its own copy) and no net decls."""
    s = cfg["srp"]
    ln = []
    a = ln.append
    a("// SPDX-FileCopyrightText: 2026 Kebag Logic")
    a("// SPDX-License-Identifier: CERN-OHL-W-2.0")
    a("//--------------------------------------------------------------------"
      "-------//")
    a("//  File        : lwsrp_csr_defaults.svh")
    a("//  Project     : Milan FPGA Platform  (milan_csr 0x680 lwSRP group)")
    a("//")
    a("//  GENERATED by sw/builder/endstation_builder.py - DO NOT EDIT.")
    a(f"//  Source      : {cfg['source']}")
    a("//  Description : The 0x680 lwSRP CSR group's reset words and the")
    a("//                PriorityAndRank byte milan_csr.sv drives onto")
    a("//                o_srp_ctx_prio_rank. `include-d BY")
    a("//                hdl/common/csr/milan_csr.sv, so the declarative end-")
    a("//                station config IS these values rather than being")
    a("//                compared against a second hand-written copy.")
    a("//                Same values as the full reference table")
    a("//                out/<cfg>/lwsrp_table.svh (one config, one pass;")
    a("//                test_builder gate 20a compares them).")
    a("//                LWSRP_CTRL[1:0] and accumulated latency remain live.")
    a("//                VID is diagnostic; its processor parameter is separate.")
    a("//                The remaining numeric fields are legacy scratch.")
    a("//                Include-only: no `default_nettype directive (it would")
    a("//                leak into the includer's scope), no include guard")
    a("//                (module-scope localparams - each including module")
    a("//                needs its own copy) and no net decls.")
    a("//--------------------------------------------------------------------"
      "-------//")
    a("")
    a("  //! PriorityAndRank for CSR-provisioned SRP rows (= lwsrp_pkg::")
    a("  //! SR_PRIO_RANK_C): priority[7:5], rank[4], reserved[3:0]")
    a(f"  localparam [7:0] LWSRP_PRIO_RANK_C = 8'h{s['prio_rank']:02X};")
    a("")
    a("  //! 0x680 group reset words (REGISTER_MAP.md '0x680 - lwSRP engine')")
    for k, v in srp_reset_words(cfg).items():
        a(f"  localparam [31:0] {k + '_RST_C':<21} = "
          f"32'h{v >> 16:04X}_{v & 0xFFFF:04X};"
          f"  //! 0x{SRP_CSR_OFFSETS[k]:03X}")
    a("")
    return "\n".join(ln)


def adp_shape(cfg: dict[str, Any]) -> dict[str, int]:
    """The entity's ADVERTISED SHAPE, computed from the declarative config.

    IEEE 1722.1-2021 6.2.1.9 / 6.2.1.11: talker_stream_sources and
    listener_stream_sinks are the STREAM_OUTPUT / STREAM_INPUT descriptor
    counts of the current configuration - so they are the SAME numbers
    emit_aem_overlay() already puts in descriptor_counts, and the ACMP
    unique_id ranges the gateware has to answer over. One function, so the
    three cannot disagree.

    Capabilities are build facts too, not policy: MEDIA_CLOCK_SOURCE is set
    only when this config actually has a CRF Media Clock Output to bind."""
    n_src = len(cfg["talkers"]) + (1 if cfg["clocking"]["crf_output"] else 0)
    n_sink = len(cfg["listeners"]) + (1 if cfg["clocking"]["crf_sink"] else 0)
    # 1722.1-2021 Table 6.4 / 6.5
    IMPLEMENTED, MEDIA_CLOCK, AUDIO = 0x0001, 0x0800, 0x4000
    tcaps = IMPLEMENTED | AUDIO | (MEDIA_CLOCK if cfg["clocking"]["crf_output"]
                                   else 0)
    lcaps = IMPLEMENTED | AUDIO | (MEDIA_CLOCK if cfg["clocking"]["crf_sink"]
                                   else 0)
    return dict(talker_stream_sources=n_src, listener_stream_sinks=n_sink,
                talker_capabilities=tcaps, listener_capabilities=lcaps)


def overlay_adp_block(cfg: dict[str, Any]) -> dict[str, Any]:
    """The ADP-advertised identity, for the consumers that must REPEAT it.

    1722.1-2021 Table 7-2 makes the ENTITY descriptor's identity fields the
    ADPDU's fields ("is the same as the ... field in ATDECC Discovery
    Protocol"), so the AEM descriptor image has to carry the numbers ADP
    advertises rather than pick its own.  It is the same adp_shape() the
    gateware include is generated from and the same derive_entity_id() the
    board's milan-entity.conf carries, so there is no third derivation to go
    stale: one function, three artifacts.

    entity_capabilities is deliberately absent: the builder does not compute
    it.  It is a fixed RTL constant (pp_adp_pkg::ADP_ENTITY_CAPS_C) and
    gen_aemi_image reads it from there, which is the only place it exists.
    A config's optional `entity.entity_capabilities` (schema 1.2) does not
    change that: _verify_entity_capabilities refuses any other value, so the
    declaration is checked and never forwarded.
    """
    sh = adp_shape(cfg)
    return {
        "entity_id": f"0x{derive_entity_id(cfg):016X}",
        "mac_address": cfg["platform"]["mac_address"],
        "talker_stream_sources": sh["talker_stream_sources"],
        "listener_stream_sinks": sh["listener_stream_sinks"],
        "talker_capabilities": f"0x{sh['talker_capabilities']:04X}",
        "listener_capabilities": f"0x{sh['listener_capabilities']:04X}",
    }


#: The saved-state backend. Each writable name is one record in its NAME block
#: (docs/design/SAVED_STATE_FASTCONNECT.md section 4.2), and the block's
#: capacity is that file's N_NAME_MAX_C: read by nvm_name_capacity(), never
#: restated here (#652).
NVM_BACKEND_SV = ROOT / "hdl" / "milan" / "KL_nvm_backend.sv"
_NAME_CAPACITY_RE = re.compile(
    r"\s*localparam\s+int\s+unsigned\s+N_NAME_MAX_C\s*=\s*(\d+)\s*;\s*")


def nvm_name_capacity() -> tuple[int, str]:
    """The saved-state backend's NAME capacity, and where it is declared as
    `path:line`: the N_NAME_MAX_C its g_refuse_names guard bounds N_NAME_P
    by. Exactly one live declaration with a decimal value; none or two
    refuse, because a capacity this cannot read is not one it may assume."""
    src = NVM_BACKEND_SV
    shown = src.relative_to(ROOT) if src.is_relative_to(ROOT) else src
    hits = [(n, m) for n, line in enumerate(
        src.read_text(encoding="utf-8").splitlines(), 1)
        for m in [_NAME_CAPACITY_RE.fullmatch(line.split("//", 1)[0])] if m]
    if len(hits) != 1:
        raise ConfigError(
            f"{shown}: {len(hits)} live `localparam int unsigned "
            f"N_NAME_MAX_C = <decimal>;` declarations, need exactly 1; the "
            f"saved-state NAME capacity cannot be read, refusing rather than "
            f"assuming one (#652)")
    line, m = hits[0]
    return int(m.group(1)), f"{shown}:{line}"


def aem_name_count(overlay: dict[str, Any]) -> int:
    """SET_NAME/GET_NAME entries this exact AEM model needs: one per named
    descriptor, two for ENTITY."""
    # The semantic name table covers the descriptor types named by
    # gen_aem_store.build_model(). ENTITY contributes two entries while each
    # other instance contributes one. Derive the capacity from the overlay's
    # own descriptor counts instead of serializing the whole AEM model here:
    # builder-only fixtures may deliberately omit media features that the
    # shipping image serializer requires, but they still need an honest shape
    # header and must not fail for an unrelated serializer constraint.
    named_types = (
        "ENTITY", "CONFIGURATION", "AUDIO_UNIT", "STREAM_INPUT",
        "STREAM_OUTPUT", "AVB_INTERFACE", "CLOCK_SOURCE", "CLOCK_DOMAIN",
        "CONTROL", "AUDIO_CLUSTER",
    )
    descriptor_counts = overlay["descriptor_counts"]
    missing_name_counts = [name for name in named_types
                           if name not in descriptor_counts]
    if missing_name_counts:
        raise ConfigError("AEM overlay lacks descriptor counts for named "
                          f"types: {', '.join(missing_name_counts)}")
    return 1 + sum(int(descriptor_counts[name]) for name in named_types)


def _adp_name_entries(overlay, placement="all-fabric"):
    """SET_NAME/GET_NAME entries this exact AEM model needs, refused above
    the saved-state backend's NAME capacity (nvm_name_capacity)."""
    aem_name_entries = aem_name_count(overlay)
    # The shape header binds this count to KL_nvm_backend's N_NAME_P, which
    # refuses it above the NAME block only at elaboration (#652).
    if placement == "split":
        emit_nvm_split(overlay)
        return aem_name_count(overlay)
    capacity, where = nvm_name_capacity()
    if aem_name_entries > capacity:
        raise ConfigError(
            f"this AEM model has {aem_name_entries} writable names and the "
            f"saved-state backend holds {capacity} NAME records "
            f"(N_NAME_MAX_C, {where}): each writable name is one saved "
            f"record, so KL_nvm_backend would refuse this shape at "
            f"elaboration. The model is {aem_name_entries - capacity} over: "
            f"remove named descriptors (streams, clusters or clock sources)")
    return aem_name_entries


#: The split placement's record space, layout 3 (#823 decision 1). Its one
#: declaration is the header of the split placement's saved-state store, which
#: its codec compiles; the builder reads every block's capacity from it through
#: scripts/nvm_layout3.py and restates none. The all-fabric checks above keep
#: reading KL_nvm_backend.sv: the two placements refuse at their own bounds.
NVM_LAYOUT3_H = ROOT / "sw" / "firmware" / "ctrl_nvm" / "nvm_layout3.h"
_LAYOUT3_SPEC = importlib.util.spec_from_file_location(
    "nvm_layout3", ROOT / "scripts" / "nvm_layout3.py")
_layout3 = sys.modules.get("nvm_layout3")
if _layout3 is None:
    _layout3 = importlib.util.module_from_spec(_LAYOUT3_SPEC)
    sys.modules["nvm_layout3"] = _layout3
    _LAYOUT3_SPEC.loader.exec_module(_layout3)
#: block -> the descriptor type it holds one record per; a block absent here
#: holds one record (CFG_IDX, SUID) or the model's writable names (NAME).
_SPLIT_COUNTED = {
    "RATE": "AUDIO_UNIT", "CLKSRC": "CLOCK_DOMAIN", "MCR": "CLOCK_DOMAIN",
    "BINDING": "STREAM_INPUT", "FMT_IN": "STREAM_INPUT",
    "FMT_OUT": "STREAM_OUTPUT", "PT_OFS": "STREAM_OUTPUT",
    "MAPS_IN": "STREAM_PORT_INPUT", "MAPS_OUT": "STREAM_PORT_OUTPUT",
}


def nvm_split_capacity() -> Any:
    """The layout 3 record space as NVM_LAYOUT3_H declares it: every block's
    first id, capacity and `path:line`. A declaration the reader cannot read
    refuses, because a capacity this cannot read is not one it may assume."""
    try:
        return _layout3.read(NVM_LAYOUT3_H)
    except (_layout3.LayoutError, OSError) as exc:
        raise ConfigError(f"the split placement's record space: {exc}") from exc


def emit_nvm_split(overlay: dict[str, Any]) -> dict[str, Any]:
    """The builder's split output: this model's saved-state record space under
    layout 3, written as nvm_split.json beside the overlay. Every block holds
    the model's count of its group, and a count over its block refuses the
    model, naming the count, the capacity and the declaration line. The split
    placement's saved-state store is built from this file (its host bench,
    nvm_bench.py, and sw/litex/milan_soc.py --ctrl-mailbox) and its codec
    refuses the same counts at compile time from the same declaration."""
    space = nvm_split_capacity()
    dc = overlay["descriptor_counts"]
    blocks = []
    for b in space.blocks:
        if b.group == "NAME":
            count = aem_name_count(overlay)
        elif b.group in _SPLIT_COUNTED:
            count = int(dc[_SPLIT_COUNTED[b.group]])
        else:
            count = 1
        if count > b.cap:
            raise ConfigError(
                f"this AEM model has {count} {b.group} records and the split "
                f"placement's layout 3 holds {b.cap} (ids {b.base} to {b.last}, "
                f"{b.where}): the F1 store would refuse this shape at compile "
                f"time. The model is {count - b.cap} over")
        blocks.append({"group": b.group, "first_id": b.base, "capacity": b.cap,
                       "count": count, "declared_at": b.where})
    return {"layout": space.layout, "id_space": space.id_space,
            "declaration": space.header, "blocks": blocks}


def _adp_dyn_in_geometry(cfg, overlay):
    """The dynamic-AUDIO_MAP input geometry, or {"EMIT": False} when no
    listener declares one."""
    din_any = any(s.get("map_mode", "static") == "dynamic"
                  for s in cfg["listeners"])
    dm = {"EMIT": din_any}
    if din_any:
        dyn_in = [p for p in cfg["ports_in"]
                  if p.get("map_mode", "static") == "dynamic"]
        in_page = dyn_in[0]["map_page"]
        in_streams = overlay["stream_inputs"]
        dm.update(
            KEYS=max(p["base_cluster"] + p["clusters"] for p in dyn_in),
            PAGE=in_page,
            PBASE=[p["base_cluster"] for p in cfg["ports_in"]],
            PCLS=[p["clusters"] for p in cfg["ports_in"]],
            PNMAPS=[(-(-p["clusters"] // in_page)
                     if p.get("map_mode", "static") == "dynamic"
                     else p["maps"]) for p in cfg["ports_in"]],
            SAAF=[s.get("kind", "aaf") == "aaf" for s in in_streams],
            SCH=[(((int(s["formats"][0], 16) >> 22) & 0x3FF)
                  if s.get("kind", "aaf") == "aaf" else 0)
                 for s in in_streams],
        )
    return dm


def _adp_dyn_out_geometry(cfg, overlay, aem_store):
    """The dynamic-AUDIO_MAP output geometry and its capture-source
    words, or {"EMIT": False} when no talker declares one."""
    dout_any = any(s.get("map_mode", "static") == "dynamic"
                   for s in cfg["talkers"])
    od = {"EMIT": dout_any}
    if dout_any:
        out_streams = overlay["stream_outputs"]
        so_ch = [((int(s["formats"][0], 16) >> 22) & 0x3FF)
                 for s in out_streams]
        slotb, acc = [], 0
        for channels in so_ch:
            slotb.append(acc)
            acc += (channels + 1) // 2
        pcls, pcbase, sch, csrc = [], [], [], []
        for j, p in enumerate(overlay["stream_ports"]["output"]):
            pcls.append(p["clusters"])
            pcbase.append(len(csrc))
            stream = p.get("stream_index", j)
            sch.append(so_ch[stream])
            try:
                srcs = aem_store._out_cluster_sources(overlay, j, p)
            except ValueError as e:
                raise ConfigError(f"AEM output source topology: {e}") from e
            if srcs is None:
                if p.get("map_mode", "static") == "dynamic":
                    raise ConfigError(
                        f"stream_ports.output[{j}]: dynamic output lacks "
                        "explicit source topology; regenerate the AEM "
                        "overlay")
                srcs = [dict(src=0, idxh=0, idx=0, half=0, valid=False)
                        for _ in range(p["clusters"])]
            csrc.extend(srcs)
        od.update(PCLS=pcls, PCBASE=pcbase, SCH=sch, CSRC=csrc)
    return od


def _adp_banner(cfg):
    """The generated header comment, naming the shape it encodes."""
    L, T = len(cfg["listeners"]), len(cfg["talkers"])
    crf_o = "yes" if cfg["clocking"]["crf_output"] else "no"
    crf_s = "yes" if cfg["clocking"]["crf_sink"] else "no"
    ln = []
    a = ln.append
    a("// SPDX-FileCopyrightText: 2026 Kebag Logic")
    a("// SPDX-License-Identifier: CERN-OHL-W-2.0")
    a("//--------------------------------------------------------------------"
      "-------//")
    a("//  File        : adp_shape_defaults.svh")
    a("//  Project     : Milan FPGA Platform  (ADP shape, milan_csr 0x618/0x61C)")
    a("//")
    a("//  GENERATED by sw/builder/endstation_builder.py - DO NOT EDIT.")
    a(f"//  Source      : {cfg['source']}")
    a(f"//  Shape       : {L} AAF listener(s) + {T} AAF talker(s); "
      f"CRF sink {crf_s}, CRF output {crf_o}")
    a("//  Description : The entity's ADVERTISED SHAPE - the 1722.1-2021")
    a("//                6.2.1.9/6.2.1.11 ADPDU counts served READ-ONLY at")
    a("//                0x618/0x61C, and the source/sink context counts")
    a("//                milan_datapath elaborates. Same numbers as this")
    a("//                config's AEM STREAM_OUTPUT / STREAM_INPUT descriptor")
    a("//                counts (one config, one pass; check_entity_shape.py")
    a("//                compares them).")
    a("//                Include-only: no `default_nettype directive, no")
    a("//                include guard, no net decls.")
    a("//--------------------------------------------------------------------"
      "-------//")
    a("")
    return ln


def _adp_shape_params(sh, aem_name_entries, overlay, aem_store):
    """The advertised counts, the ADP capability words and the
    CLOCK_SOURCE shape the media plane compares against."""
    ln = []
    a = ln.append
    a("  //! talker_stream_sources = STREAM_OUTPUT descriptors = the ACMP")
    a("  //! talker_unique_id range (AAF talkers, then the CRF Media Clock")
    a("  //! Output at uid = the AAF talker count when this config has one)")
    a(f"  localparam int ADP_TALKER_SRC_C    = {sh['talker_stream_sources']};")
    a("  //! listener_stream_sinks = STREAM_INPUT descriptors = the ACMP")
    a("  //! listener_unique_id range (AAF sinks, then the CRF sink)")
    a(f"  localparam int ADP_LISTENER_SINK_C = {sh['listener_stream_sinks']};")
    a("  //! Writable SET_NAME/GET_NAME entries in this exact AEM model.")
    a("  //! This sizes the processor overlay from the generated descriptor")
    a("  //! shape, so a larger model cannot compile with a smaller cache.")
    a(f"  localparam int AEM_NAME_ENTRIES_C = {aem_name_entries};")
    # Saved-state allocation and processor dynamic-state rows share this
    # census. _overlay_document always constructs one AUDIO_UNIT, CLOCK_DOMAIN
    # and IDENTIFY CONTROL (Milan v1.2 section 5.3.3); no config can omit them.
    # Read the counts from the descriptor pass, never the processor defaults.
    dc = overlay["descriptor_counts"]
    a("  //! AUDIO_UNIT and CLOCK_DOMAIN descriptors of this exact AEM model:")
    a("  //! the saved-state record allocation (KL_nvm_backend) is sized by")
    a("  //! them, one sampling-rate record per unit and one clock-source and")
    a("  //! one media-clock-reference record per domain.")
    a(f"  localparam int AEM_N_AUDIO_UNIT_C = {int(dc.get('AUDIO_UNIT', 0))};")
    a(f"  localparam int AEM_N_CLKDOM_C     = {int(dc.get('CLOCK_DOMAIN', 0))};")
    a(f"  localparam int AEM_N_CONTROL_C    = {int(dc['CONTROL'])};")
    a("  //! talker_capabilities (1722.1-2021 Table 6.4): IMPLEMENTED |")
    a("  //! AUDIO_SOURCE, + MEDIA_CLOCK_SOURCE only when a CRF STREAM_OUTPUT")
    a("  //! exists to back it")
    a(f"  localparam logic [15:0] ADP_TALKER_CAPS_C    = "
      f"16'h{sh['talker_capabilities']:04X};")
    a("  //! listener_capabilities (Table 6.5): IMPLEMENTED | AUDIO_SINK,")
    a("  //! + MEDIA_CLOCK_SINK only when a CRF STREAM_INPUT exists")
    a(f"  localparam logic [15:0] ADP_LISTENER_CAPS_C  = "
      f"16'h{sh['listener_capabilities']:04X};")
    # The CLOCK_SOURCE shape, by the same rule the AEM ROM svh derives it
    # (gen_aem_store.clock_source_shape - one function, both emitters). The
    # ROM svh left every RTL include path with the AECP plane, and the media
    # plane's selection compare (#74) needs the CRF index from a header
    # milan_datapath still compiles: this one.
    n_cs, crf_ix = aem_store.clock_source_shape(overlay["clock_sources"])
    a("  //! CLOCK_SOURCE set of this shape's CLOCK_DOMAIN: the count, and")
    a("  //! the index the live SET_CLOCK_SOURCE selection compares against")
    a("  //! to mean CRF. 16'hFFFF when the shape declares no CRF source, so")
    a("  //! the compare is structurally false rather than accidentally true")
    a("  //! (the 0 == 0 trap the milan_datapath banner records). Derived")
    a("  //! from the config's media_clock_sources in #629's class order -")
    a("  //! INTERNAL, the CRF sink's source, then one source per AAF")
    a("  //! listener - never a hand literal.")
    a(f"  localparam int unsigned AEM_N_CLKSRC_C = {n_cs};")
    a(f"  localparam logic [15:0] AEM_CRF_CLKSRC_C = 16'd{crf_ix};"
      if crf_ix is not None else
      "  localparam logic [15:0] AEM_CRF_CLKSRC_C = 16'hFFFF;")
    # #629: the per-index table the selection decode reads, from the same
    # overlay rows and the same rule module (aem_descriptors) as the count
    table = aem_store.clock_source_table(overlay["clock_sources"])
    kind = aem_store.CLKSRC_KIND
    a("  //! CLOCK_SOURCE kind codes, one per class (#629): what the decode")
    a("  //! below compares AEM_CLKSRC_KIND_C against")
    for nm, key in (("INTERNAL", "internal"), ("CRF", "crf"),
                    ("AAF", "input_stream")):
        a(f"  localparam logic [1:0] AEM_CLKSRC_{nm}_C = 2'd{kind[key]};")
    a("  //! per CLOCK_SOURCE index: its kind, and the STREAM_INPUT it is")
    a("  //! located on (16'hFFFF for INTERNAL). For an AAF source that")
    a("  //! STREAM_INPUT is the followed listener's index; milan_datapath's")
    a("  //! media_clk_resolve decodes the live selection through both.")
    _sv_array(ln, "AEM_CLKSRC_KIND_C", "[1:0]", [k for k, _ in table],
              render=lambda v: f"2'd{v}")
    _sv_array(ln, "AEM_CLKSRC_SI_C", "[15:0]", [s for _, s in table],
              render=lambda v: "16'hFFFF" if v is None else f"16'd{v}")
    n_aaf = sum(1 for k, _ in table if k == kind["input_stream"])
    a("  //! AAF Stream Inputs that carry a CLOCK_SOURCE: 0 elaborates no AAF")
    a("  //! clock meter (the shape offers no AAF source to follow)")
    a(f"  localparam int unsigned AEM_N_AAF_CLKSRC_C = {n_aaf};")
    return ln


def _sv_array(ln, name, kind, values, render=str):
    """One SystemVerilog unpacked-array localparam appended to `ln`. An empty
    list becomes a one-element array: SystemVerilog has no zero-length one."""
    vals = list(values) or [0]
    body = ", ".join(render(v) for v in vals)
    ln.append(f"  localparam logic {kind} {name} [0:{len(vals)-1}] = "
              f"'{{{body}}};")


def _adp_dmap_in(cfg, dm):
    """Dynamic input geometry: the page partition, its global
    cluster-key projection and the render-crossbar keys."""
    ln = []
    a = ln.append
    a("  //! Dynamic AUDIO_MAP ownership, one bit per AAF Stream Port. A set")
    a("  //! bit means the descriptor carries no static AUDIO_MAP and the")
    a("  //! ADD/REMOVE/GET_AUDIO_MAP command family owns its live routing.")
    din_mask = sum((1 << i) for i, s in enumerate(cfg["listeners"])
                   if s.get("map_mode", "static") == "dynamic")
    dout_mask = sum((1 << i) for i, s in enumerate(cfg["talkers"])
                    if s.get("map_mode", "static") == "dynamic")
    a(f"  localparam logic [63:0] ADP_DMAP_IN_MASK_C  = "
      f"64'h{din_mask:016X};")
    a(f"  localparam logic [63:0] ADP_DMAP_OUT_MASK_C = "
      f"64'h{dout_mask:016X};")
    a("  //! Dynamic input geometry is the AEM model's port-relative page")
    a("  //! partition plus its global cluster-key projection. RPHYS entries")
    a("  //! are {valid, render_crossbar_key[5:0]}; non-physical clusters")
    a("  //! remain protocol-visible mappings without aliasing a physical pin.")
    if dm["EMIT"]:
        in_keys = dm["KEYS"]
        in_page = dm["PAGE"]
        in_pbase = dm["PBASE"]
        in_pcls = dm["PCLS"]
        in_pnmaps = dm["PNMAPS"]
        in_saaf = dm["SAAF"]
        in_sch = dm["SCH"]
    else:
        in_ports = cfg["ports_in"]
        in_keys = max((p["base_cluster"] + p["clusters"]
                       for p in in_ports), default=1)
        in_page = min(max((p["clusters"] for p in in_ports), default=1), 8)
        in_pbase = [p["base_cluster"] for p in in_ports] or [0]
        in_pcls = [p["clusters"] for p in in_ports] or [1]
        in_pnmaps = [max(1, -(-p["clusters"] // in_page))
                     for p in in_ports] or [1]
        in_saaf = [True for _ in cfg["listeners"]] or [False]
        in_sch = [((int(str(s["formats"][0]), 16) >> 22) & 0x3FF)
                  for s in cfg["listeners"]] or [0]
    in_rphys = [0] * max(1, in_keys)
    # THE PHYSICAL RENDER KEY IS TWO TERMS, NOT ONE (issue #447). `pool["first"]`
    # is the audio-interface CHANNEL index and is also what the cluster NAMER
    # reads, so it stays exactly what it was; the LANE BASE is the separately
    # derived term that says which crossbar key window this board's render
    # endpoint occupies. Without it a solo-TDM shape would project cluster keys
    # 0..7 onto render keys 0..7 - two of them onto the DAC lane the shape
    # prunes, and TDM slots 6 and 7 unreachable.
    lane_base = render_lane_base(cfg)
    lane_width = render_lane_width(cfg)
    for p in cfg["ports_in"]:
        for pool in p.get("pool", []):
            if pool["role"] != "physical":
                continue
            for n in range(pool["width"]):
                key = p["base_cluster"] + pool["offset"] + n
                chan = pool.get("first", 0) + n
                phys = lane_base + chan
                if key < len(in_rphys) and chan < lane_width and phys < 64:
                    in_rphys[key] = 0x40 | phys

    a(f"  localparam int ADP_DMAP_IN_KEYS_C    = {max(1, in_keys)};")
    a(f"  localparam int ADP_DMAP_IN_PAGE_C    = {in_page};")
    a(f"  localparam int ADP_DMAP_IN_NPORTS_C  = {len(in_pbase)};")
    a(f"  localparam int ADP_DMAP_IN_NSTRIN_C  = {len(in_sch)};")
    _sv_array(ln, "ADP_DMAP_IN_PBASE_C", "[6:0]", in_pbase,
             lambda v: f"7'd{v}")
    _sv_array(ln, "ADP_DMAP_IN_PCLS_C", "[6:0]", in_pcls,
             lambda v: f"7'd{v}")
    _sv_array(ln, "ADP_DMAP_IN_PNMAPS_C", "[6:0]", in_pnmaps,
             lambda v: f"7'd{v}")
    _sv_array(ln, "ADP_DMAP_IN_RPHYS_C", "[6:0]", in_rphys,
             lambda v: f"7'h{v:02X}")
    _sv_array(ln, "ADP_DMAP_IN_SAAF_C", "", in_saaf,
             lambda v: "1'b1" if v else "1'b0")
    _sv_array(ln, "ADP_DMAP_IN_SCH_C", "[9:0]", in_sch,
             lambda v: f"10'd{v}")

    return ln


def _adp_dmap_out(cfg, od):
    """Dynamic output geometry and the fabric capture-source words."""
    ln = []
    a = ln.append
    a("  //! Dynamic output geometry and capture-source words are copied")
    a("  //! from the AEM generator's ODMAP table. CSRC uses the fabric word")
    a("  //! {valid, half, src[2:0], idxh[3:0], idx[3:0]}.")
    if od["EMIT"]:
        out_pcls = od["PCLS"]
        out_pcbase = od["PCBASE"]
        out_sch = od["SCH"]
        out_csrc = [((1 if s.get("valid", True) else 0) << 12)
                    | ((s.get("half", 0) & 1) << 11)
                    | ((s["src"] & 7) << 8)
                    | ((s.get("idxh", 0) & 0xF) << 4)
                    | (s.get("idx", 0) & 0xF)
                    for s in od["CSRC"]]
    else:
        out_pcls = [p["clusters"] for p in cfg["ports_out"]] or [1]
        out_pcbase, total = [], 0
        for clusters in out_pcls:
            out_pcbase.append(total)
            total += clusters
        out_sch = [s["channels"] for s in cfg["talkers"]] or [0]
        out_csrc = [0] * max(1, total)
    a(f"  localparam int ADP_DMAP_OUT_NPORTS_C = {len(out_pcls)};")
    a(f"  localparam int ADP_DMAP_OUT_NSRC_C    = {len(out_csrc)};")
    _sv_array(ln, "ADP_DMAP_OUT_PCLS_C", "[6:0]", out_pcls,
             lambda v: f"7'd{v}")
    _sv_array(ln, "ADP_DMAP_OUT_PCBASE_C", "[7:0]", out_pcbase,
             lambda v: f"8'd{v}")
    _sv_array(ln, "ADP_DMAP_OUT_SCH_C", "[9:0]", out_sch,
             lambda v: f"10'd{v}")
    _sv_array(ln, "ADP_DMAP_OUT_CSRC_C", "[12:0]", out_csrc,
             lambda v: f"13'h{v:04X}")
    return ln


def _adp_formats(cfg):
    """The wire channel constant and every declared stream format the
    fabric admits frames against."""
    ln = []
    a = ln.append
    a("  //! Supported startup VID; runtime Domain adoption stays live.")
    a(f"  localparam logic [15:0] ADP_SRP_DOM_DEF_VID_C = 16'd{cfg['srp']['vid']};")
    offsets = [s.get("presentation_time_offset_ns", PRESENTATION_TIME_OFFSET_NS)
               for s in cfg["talkers"]]
    if cfg["clocking"]["crf_output"]:
        offsets.append(cfg["clocking"].get(
            "crf_output_presentation_time_offset_ns", PRESENTATION_TIME_OFFSET_NS))
    a("  //! Factory offsets in STREAM_OUTPUT index order, including CRF.")
    a("  //! A valid per-output AECP offset overrides only its own row.")
    _sv_array(ln, "ADP_STROUT_PRES_NS_C", "[31:0]", offsets,
             lambda v: f"32'd{v}")
    a("  //! THE WIRE CHANNEL CONSTANT (roadmap item 00): channels_per_frame")
    a("  //! the FRAMER emits, derived from the capture front-end this config")
    a("  //! elaborates - NOT from any declared format and NOT from `clusters`")
    a("  //! (the AEM AUDIO_CLUSTER count, which is not the wire width). It")
    a("  //! sits here so that 'what we advertise' and 'what we emit' are one")
    a("  //! generated pass apart and can be compared:")
    a("  //! scripts/check_wire_accountability.py does exactly that.")
    a(f"  localparam int TALKER_WIRE_CHANS_C = {framer_wire_channels(cfg)};")
    #! STREAM_INPUT[0]'s declared stream_format, as a 64-bit constant.
    #!
    #! WHY IT MOVED HERE.  It used to reach the fabric as the RESET VALUE of
    #! the repository-local AECP response builder's fmt_in0_r, taken from the
    #! generated AEM ROM (AEM_STRIN_FMT_C[0]).  That local engine and ROM are
    #! deleted. The constant is not the processor's dynamic store to own:
    #! KL_avtp_rx_monitor_ctx compares every
    #! arriving AVTPDU's subtype/format against it (fmt0_i), so it decides
    #! whether stream 0 can accept a frame AT ALL. It is the DEFAULT the
    #! fabric folds a stored SET_STREAM_FORMAT setting over (issue #67), so
    #! the fixed entity-model fact still belongs here.
    #! Tying it to zero (the first cut of the plane deletion) made the compare
    #! fail for every conformant AAF PDU: stream 0 accepted nothing, on every
    #! build.  Same class as the presentation-time default, same fix.
    #!
    #! The FIRST declared format is the one the descriptor reports as current,
    #! which is exactly what the deleted register file reset to.
    fmts0 = ((cfg.get("listeners") or [{}])[0].get("formats") or ["0x0"])
    f0 = int(str(fmts0[0]), 16)
    a("  //! STREAM_INPUT[0]'s declared DEFAULT stream_format - the value")
    a("  //! KL_avtp_rx_monitor_ctx accepts frames against until a controller")
    a("  //! SET_STREAM_FORMATs the stream, and the base whose 48 kHz family")
    a("  //! the format verdict admits. Was the AEM ROM's AEM_STRIN_FMT_C[0];")
    a("  //! the ROM is gone and this is the same number from the same config.")
    a(f"  localparam logic [63:0] ADP_STRIN0_FMT_C = 64'h{f0:016X};")
    #! ...and EVERY row's declared first format, per direction, because the
    #! config accepts independent listeners[].formats / talkers[].formats:
    #! row k's verdict base and the current format its GET serves at reset
    #! are row k's OWN declaration, never row 0's. A row without a declared
    #! format inherits row 0's input fact, the one AAF family the fabric
    #! elaborates either way.
    in_f0 = [int(str((s.get("formats") or [None])[0] or f"0x{f0:016X}"), 16)
             for s in (cfg.get("listeners") or [{}])]
    out_f0 = [int(str((t.get("formats") or [None])[0] or f"0x{f0:016X}"), 16)
              for t in (cfg.get("talkers") or [{}])]
    a("  //! per-row DECLARED first formats, both directions: row k's format")
    a("  //! verdict base, and the current format its GET serves until a")
    a("  //! controller sets one. Input row 0 restates ADP_STRIN0_FMT_C; the")
    a("  //! scalar stays for its acceptance-filter consumer.")
    a(f"  localparam int ADP_STRIN_NFMT_C  = {len(in_f0)};")
    a(f"  localparam int ADP_STROUT_NFMT_C = {len(out_f0)};")
    _sv_array(ln, "ADP_STRIN_FMT_C", "[63:0]", in_f0,
             lambda v: f"64'h{v:016X}")
    _sv_array(ln, "ADP_STROUT_FMT_C", "[63:0]", out_f0,
             lambda v: f"64'h{v:016X}")
    #! the CRF Media Clock stream formats, for the same reason: the format
    #! verdict must admit exactly what the CRF descriptors advertise, and
    #! clocking.crf_format / clocking.crf_output.format are the same config
    #! facts the descriptor path reads - PER DIRECTION, because a config may
    #! declare the sink and output differently. The shared default is
    #! CRF_FORMAT_DEFAULT, referenced rather than restated (derive, never
    #! mirror).
    clk_c = cfg.get("clocking") or {}
    cf0 = int(str(clk_c.get("crf_format", CRF_FORMAT_DEFAULT)), 16)
    #! this emitter receives load_config's NORMALIZED clocking, where
    #! crf_output is a boolean and the format rides crf_output_format; the
    #! raw-YAML mapping form is taken second so the emitter also works on an
    #! unnormalized dict, and the shared default closes the chain
    co_raw = clk_c.get("crf_output")
    co0 = int(str(
        clk_c.get("crf_output_format")
        or (co_raw.get("format") if isinstance(co_raw, dict) else None)
        or CRF_FORMAT_DEFAULT), 16)
    a("  //! the CRF Media Clock stream formats the entity advertises, per")
    a("  //! direction: the ONE format SET_STREAM_FORMAT may name for each")
    a("  //! CRF row, and the current format its GET serves. Same config")
    a("  //! facts as the image's CRF format entries.")
    a(f"  localparam logic [63:0] ADP_CRF_FMT_C     = 64'h{cf0:016X};")
    a(f"  localparam logic [63:0] ADP_CRF_OUT_FMT_C = 64'h{co0:016X};")
    a("")
    return ln


def emit_adp_shape_svh(cfg: dict[str, Any],
                       overlay: dict[str, Any] | None = None) -> str:
    """The ADP shape as the SystemVerilog include milan_csr.sv and
    milan_datapath.sv compile (`include "gen/adp_shape_defaults.svh").

    WHY THIS FILE EXISTS.  Until 2026-07-27 the ADPDU stream counts came from
    two hand-typed lines in a boot script, and the 8x8 board therefore
    advertised the 1x1 shape those lines were written for (1 talker source /
    2 listener sinks) - see docs/ENDSTATION_BUILDER.md.  Making
    the registers read-only removed the runtime lie; putting the VALUES here
    is the other half, and the one the standing directive asks for: the
    declarative end-station config is the single definition, and it drives
    the gateware, the AEM model and lwSRP alike (docs/ENDSTATION_BUILDER.md).

    These are not merely the CSR's reset words.  milan_datapath sizes its
    talker/listener CONTEXT ARRAYS from the same two constants - the ACMP
    contexts once, the protocol processor's source/sink arrays since that
    plane replaced them - so the advertised range and the addressable range
    are the same number by construction: there is no edit that moves one
    without the other, and a gateware built for one shape cannot be handed
    another shape's entity definition without failing to elaborate.

    This is now the ONLY generated entity artifact any RTL compiles: the AEM
    descriptor ROM's `include-r (KL_aecp_aem_store) is deleted with the rest
    of the AECP plane, so scripts/check_entity_shape.py guards this file
    alone - and it guards it harder, because it is still a tracked
    last-writer-wins artifact.

    Include-only, exactly like gen/lwsrp_csr_defaults.svh: no
    `default_nettype (it would leak into the includer's scope), no include
    guard (module-scope localparams - each including module needs its own
    copy) and no net decls."""
    sh = adp_shape(cfg)
    if overlay is None:
        overlay = emit_aem_overlay(cfg)
    sys.path.insert(0, str(ROOT / "avdecc"))
    import gen_aem_store as aem_store
    aem_name_entries = _adp_name_entries(overlay, cfg["control"]["placement"])
    dm = _adp_dyn_in_geometry(cfg, overlay)
    od = _adp_dyn_out_geometry(cfg, overlay, aem_store)
    ln = _adp_banner(cfg)
    ln.extend(_adp_shape_params(sh, aem_name_entries, overlay, aem_store))
    ln.extend(_adp_dmap_in(cfg, dm))
    ln.extend(_adp_dmap_out(cfg, od))
    ln.extend(_adp_formats(cfg))
    return "\n".join(ln)


def rtl_firmware_version(rev: int = 0, placement: str = "all-fabric") -> str:
    """This gateware's version string for the ENTITY descriptor of an image
    at `placement`: a split image's major is milan_csr.sv's
    VERSION_SPLIT_MAJOR, the one its VERSION register reads (#665).

    Delegates to avdecc/gen_aem_store.py, which parses `parameter logic
    [31:0] VERSION` out of hdl/common/csr/milan_csr.sv - the one place the
    gateware's version exists - and is also where the string gets stamped
    into the descriptor bytes.  ONE parser, so the builtin model, every
    config-derived ROM and the TB golden cannot disagree about the version
    the way the configs and the fabric did until 2026-07-28.

    Yes, the builder reads RTL here.  It already does (rtl_capability_marks,
    and test gate 21a parses module parameters): a build parameter whose
    truth lives in the RTL is read from the RTL, not copied beside it."""
    sys.path.insert(0, str(ROOT / "avdecc"))
    import gen_aem_store as g
    return g.firmware_version_string(rev, placement=placement)


def rtl_version(placement: str = "all-fabric") -> tuple[int, int]:
    """`(major, minor)` behind the read-only VERSION register of an image at
    `placement` - the raw pair rtl_firmware_version() renders, for artifacts
    that want to show both."""
    sys.path.insert(0, str(ROOT / "avdecc"))
    import gen_aem_store as g
    return g.rtl_version(placement=placement)


def emit_aem_rom_svh(cfg: dict[str, Any],
                     overlay: dict[str, Any]) -> str:
    """This config's legacy AEM SVH rendering.

    Nothing compiles this result. Its former include consumer,
    KL_aecp_aem_store.sv, was deleted with hdl/ieee17221/aecp. The current
    processor serves READ_DESCRIPTOR from the flat DRAM image emitted by
    _entity_model_image(). This compatibility rendering is still generated
    for two reasons that are not decorative: (1) the descriptor set is the
    declarative entity definition from which adp_shape() derives
    talker_stream_sources, listener_stream_sinks, and the capability words
    that reach silicon through gen/adp_shape_defaults.svh; (2) building it is
    the check that the declared model is expressible at all. A shape whose
    descriptor set cannot be generated has a shape count nobody should trust,
    which is why --write-rtl refuses on that failure.

    Written to out/<cfg>/aecp_aem_rom.svh only. See the module banner."""
    sys.path.insert(0, str(ROOT / "avdecc"))
    import gen_aem_store as g
    return g.emit_svh_text(g.build_model(g.spec_from_overlay(overlay)))


def emit_interface_params(cfg: dict[str, Any]) -> dict[str, Any] | None:
    """The SV parameters `audio_interface` selects on the physical front-end.

    For the AES3/S-PDIF family this IS the config switch: one core
    (KL_aes3_rx / KL_aes3_tx) serves both transports, and the config decides
    CONSUMER_P (the channel-status dialect), WORD_BITS_P (what the link
    truncates to) and the serial clock the media clock implies. Returns None
    for the kinds whose front-end takes no config-driven parameters today.
    test_builder gate 21a parses the RTL and asserts these names and defaults
    are the ones the modules actually carry."""
    i = cfg["interface"]
    if i["rtl"] != "serdes":
        return None
    return {
        "family": "aes3",
        "kind": i["kind"],
        "rx_module": AES3_RX_MODULE,
        "tx_module": AES3_TX_MODULE,
        "params": {
            "CONSUMER_P": INTERFACES[i["kind"]]["consumer"],
            "WORD_BITS_P": i["word_length_bits"],
            "OVERSAMPLE_P": AES3_OVERSAMPLE,
            "LOCK_BLOCKS_P": AES3_LOCK_BLOCKS,
        },
        "serial_clk_hz": i["serial_clk_hz"],
        "serial_clk_div": i["serial_clk_div"],
        "block_frames": AES3_BLOCK_FRAMES,
        "testbench": "tb/verilator/aes3",
    }


# ---------------------------------------------------------- platform -------
def _mac48(v: Any, ctx: str) -> int:
    """A station MAC-48, unicast and nonzero.

    Six two-digit octets with one ':' or '-' separator (MAC_OCTETS), or
    exactly twelve digits of quoted hex text (HEX_TEXT). Non-strings must be
    quoted before YAML can reinterpret their digits.
    """
    if not isinstance(v, str):
        raise ConfigError(f"{ctx}: quote the hexadecimal value as a YAML string")
    octets = MAC_OCTETS.fullmatch(v)
    text = HEX_TEXT.fullmatch(v)
    if octets:
        digits = v.replace(octets[1], "")
    elif text:
        digits = text[1].replace("_", "")
    else:
        digits = ""
    if len(digits) != MAC48_MAX.bit_length() // 4:
        raise ConfigError(
            f"{ctx}: {v!r} is not a MAC-48 (six two-digit hex octets with one ':' or '-' "
            "separator, or twelve hex digits with an optional 0x and single underscores "
            "between digits)")
    n = int(digits, 16)
    if not n:
        raise ConfigError(f"{ctx}: {v!r} is the all-zero MAC-48")
    if (n >> 40) & 1:
        raise ConfigError(f"{ctx}: '{v}' has the I/G bit set - a station MAC "
                          "must be UNICAST (it becomes the AVTP stream_id "
                          "prefix and the ATDECC entity_id)")
    return n


def load_features(raw: dict[str, Any] | None) -> dict[str, bool]:
    """Normalize `board.features`.

    Datapath tier-1 blocks retain their PRESENT default. The fabric gPTP plane
    is mandatory; option-off is a verification-only elaboration.
    """
    raw = raw or {}
    if not isinstance(raw, dict):
        raise ConfigError("board.features: must be a mapping of "
                          f"{sorted((*OPTIONAL_BLOCKS, 'fabric_gptp'))} "
                          "-> bool")
    policy_keys = {"fabric_gptp"}
    unknown = sorted(set(raw) - set(OPTIONAL_BLOCKS) - policy_keys)
    if unknown:
        raise ConfigError(f"board.features: unknown block(s) {unknown} "
                          f"(known: {sorted((*OPTIONAL_BLOCKS, *policy_keys))})")
    out = {}
    for k in OPTIONAL_BLOCKS:
        v = raw.get(k, True)
        if not isinstance(v, bool):
            raise ConfigError(f"board.features.{k} must be a boolean (got "
                              f"{v!r}); true = PRESENT (the default)")
        out[k] = v
    v = raw.get("fabric_gptp", True)
    if not isinstance(v, bool):
        raise ConfigError("board.features.fabric_gptp must be a boolean; "
                          "true = fabric time-sync plane (the default and "
                          "the only product value, #259)")
    out["fabric_gptp"] = v
    return out


def validate_features(
        feat: dict[str, bool],
        clocking: dict[str, Any],
        interface: dict[str, Any],
        srp: dict[str, Any],
        platform: dict[str, Any],
) -> dict[str, bool]:
    """THE GATE (docs/design/AREA_BUDGET.md rule 5): refuse a config that asks
    for a feature one of the prune parameters removed. A silently absent
    feature is the decorative-ABI defect in reverse - the register window
    still answers, the block behind it is gone - and this project has been
    bitten by exactly that (dead RMON, a parameter-name typo that pruned
    nothing, the 0x8F8 dead read). Each rule below names the config
    element that makes the block load-bearing, so the contradiction is
    reported against something the author actually wrote."""
    # 1. media-clock servo: it is the ACTUATOR for a media clock the fabric
    #    recovers. Internal-only clocking never engages it (the servo idles
    #    unless clock_source != 0), so that is the one shape it may go.
    if not feat["media_clock_servo"]:
        ext = sorted(set(clocking["media_clock_sources"]) - {"internal"})
        if ext:
            raise ConfigError(
                f"board.features.media_clock_servo: false prunes "
                "KL_mmcm_drp_servo, but clocking.media_clock_sources offers "
                f"{ext} - those sources are RECOVERED clocks and the servo is "
                "what disciplines the audio MMCM to them. Restrict "
                "media_clock_sources to [internal] (and clocking.crf_sink to "
                "false) or keep the servo.")
    # Every supported configuration declares AAF talkers. Numeric legacy
    # table addresses never replace their live MAAP allocation.
    if not feat["maap"]:
        raise ConfigError(
            "board.features.maap: false removes the allocator required by "
            "every declared talker (Milan v1.2 4.3.3.1 and 4.3.5.1). "
            "Numeric srp.stream_dmac_base is legacy scratch; keep MAAP.")
    # 3. I2S playback: the i2s_philips interface's RENDER half IS
    #    KL_i2s_playback (INTERFACES rtl note), so pruning it guts the
    #    declared physical interface.
    if not feat["i2s_playback"] and interface["kind"] == "i2s_philips":
        raise ConfigError(
            "board.features.i2s_playback: false prunes KL_i2s_playback, "
            "which is the RENDER half of audio_interface.kind 'i2s_philips' "
            "- the config declares a DAC this build would not be able to "
            "drive. Declare an interface without a local DAC render path, or "
            "keep playback.")
    # Hardware presence is independent of the supported promiscuous policy.
    # 5. render LPF: its ONLY consumer in milan_datapath is KL_i2s_playback
    #    (pcm_lpf_tdata/tvalid -> i2s_player.lpf_*; pcm_lpf_active ->
    #    KL_i2s_feed_mux, which exists to feed the same player). Keeping the
    #    filter in a build with no player therefore synthesises a filter
    #    nothing can hear - the mirror image of a silently absent feature,
    #    and just as much a lie about what the gateware does.
    if feat["render_lpf"] and not feat["i2s_playback"]:
        raise ConfigError(
            "board.features: render_lpf is true but i2s_playback is false. "
            "KL_pcm_lpf's only consumer is KL_i2s_playback, so this build "
            "would synthesise a render filter with nothing behind it. Set "
            "render_lpf: false as well, or keep i2s_playback.")
    return feat


def load_platform(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Validate identity, filtering posture and processor-memory placement."""
    raw = raw or {}
    if not isinstance(raw, dict):
        raise ConfigError("platform: must be a mapping")
    unknown = sorted(set(raw) - set(PLATFORM_DEFAULTS))
    if unknown:
        raise ConfigError(f"platform: unknown key(s) {unknown}")
    p = dict(PLATFORM_DEFAULTS)
    p.update(raw)
    for key in ("pp_mem_phys",):
        p[key] = int(p[key])
    if "mac_address" not in raw:
        raise ConfigError("platform.mac_address is required")
    mac = _mac48(p["mac_address"], "platform.mac_address")
    p["mac_address"] = ":".join(
        f"{(mac >> shift) & 0xFF:02x}" for shift in range(40, -8, -8))
    p["pp_mem_bytes"] = PP_MEM_BYTES
    if p["pp_mem_phys"] <= 0 or p["pp_mem_phys"] % 0x1000:
        raise ConfigError(
            "platform.pp_mem_phys must be a positive 4 KiB-aligned address")
    if p["rx_address_filter"] != "promiscuous":
        raise ConfigError(
            f"platform.rx_address_filter {p['rx_address_filter']!r} is "
            "unsupported. Migrate hardware to promiscuous: the existing "
            "TCAM reset/boot bypass accepts all destinations. Hardware "
            "presence remains board.features.rx_mac_filter.")
    return p


def emit_platform_shape(cfg: dict[str, Any]) -> dict[str, Any]:
    """Return the processor-memory reservation consumed by gateware.

    This artifact intentionally contains no generic hardware inventory. Its
    sole reader, milan_soc.py, needs only these two values to derive the fixed
    descriptor and response-buffer bases. Other SoC facts remain in the SoC's
    own generated headers rather than being mirrored here.
    """
    p = cfg["platform"]
    return {
        "_schema": PLATFORM_SCHEMA_ID,
        "_schema_version": PLATFORM_SCHEMA_VERSION,
        "_generated_by": "sw/builder/endstation_builder.py",
        "_source_config": cfg["source"],
        "pp_mem": {
            "phys": f"0x{p['pp_mem_phys']:08X}",
            "bytes": f"0x{p['pp_mem_bytes']:X}",
        },
    }


# ------------------------------------------------------- model-id hashing ---
def model_shape(cfg: dict[str, Any]) -> dict[str, Any]:
    """The model-shaping fields ONLY (no board flags / names / serials): the
    input to the hash-derived entity_model_id. Any key added here changes
    every hash-derived id - extend deliberately."""
    i, clk = cfg["interface"], cfg["clocking"]
    shape = {
        # 1722.1-2021 6.2.2.8: the model is "changed" if ANY descriptor field
        # differs, excluding a short list this is not on - and a changed model
        # "shall use a new unique entity_model_id". Controllers cache the model
        # BY this id, so shipping moved fields under an unchanged id serves
        # every controller that has ever met this device a stale layout from
        # its own cache: an entity that enumerates wrongly and cannot be
        # cleared from the device side.
        #
        # UNCONDITIONAL, unlike the shape keys below it. Those are conditional
        # precisely so existing ids do NOT move; this one exists to move them,
        # and it must move every id at once because the layout change was not
        # optional per config. Bump it whenever the descriptor BYTE LAYOUT
        # changes - not when a field's value changes, which the rest of the
        # shape already covers.
        "aem_layout": AEM_LAYOUT_REV,
        "cluster_policy": i["cluster_policy"],
        "interface": {"kind": i["kind"], "channels": i["channels"],
                      "word_length_bits": i["word_length_bits"]},
        "rates_hz": clk["audio_unit_rates_hz"],
        "current_rate_hz": clk["sampling_rate_hz"],
        "crf_sink": clk["crf_sink"],
        # #389: the CLOCK_SOURCE set is descriptor STRUCTURE (one descriptor
        # per source, and the CLOCK_DOMAIN list), so it is model shape.
        # UNCONDITIONAL, because dropping the per-listener INPUT_STREAM
        # sources changed every tracked config's descriptor set at once and
        # 6.2.2.8 requires every one of those ids to move with it.
        "clock_sources": clk["media_clock_sources"],
        "crf_format": clk["crf_format"],
        "crf_output": clk["crf_output"],
        "crf_output_format": clk["crf_output_format"],
        "listeners": [{"channels": s["channels"], "formats": s["formats"],
                       "clusters": s["clusters"],
                       "buffer_length_ns": s["buffer_length_ns"]}
                      for s in cfg["listeners"]],
        "talkers": [{"channels": s["channels"], "formats": s["formats"],
                     "clusters": s["clusters"]} for s in cfg["talkers"]],
        "ports_in": [[p["base_cluster"], p["clusters"], p["base_map"]]
                     for p in cfg["ports_in"]],
        "ports_out": [[p["base_cluster"], p["clusters"], p["base_map"]]
                      for p in cfg["ports_out"]],
    }
    # dynamic-map ports change the model (descriptor set + capabilities):
    # the key is CONDITIONAL so every existing static config's hash - and
    # therefore its derived entity_model_id - stays exactly what it was
    if any(p.get("map_mode", "static") == "dynamic" for p in cfg["ports_in"]):
        shape["dyn_maps_in"] = [
            [p.get("map_mode", "static"), p.get("map_page") or 0]
            for p in cfg["ports_in"]]
    # D8 role pools change the descriptor set (cluster counts AND which pool
    # the static map is written against), so they are model shape. CONDITIONAL
    # on the policy so every config that predates D8 hashes to exactly what it
    # hashed before. Cluster object_names are DELIBERATELY absent: 1722.1
    # 6.2.2.8 excludes object_name from "the structure of the data model", so
    # the D10 rename must not - and does not - move any entity_model_id.
    # gPTP clock attributes are DESCRIPTOR CONTENT (AVB_INTERFACE 7.2.8),
    # and controllers cache descriptor content by entity_model_id - so a
    # config that states them must rotate its hash when they change.
    # CONDITIONAL: configs without the section hash exactly as before.
    #
    # THE TWO LATENCY CORRECTIONS ARE NOT (issue #358). They change what the
    # fabric does to a TIMESTAMP, not one field of one descriptor: the AEM
    # is byte-identical with them at 0 and at 656/219. 1722.1 6.2.2.8 ties
    # the id to "the structure of the data model", and a controller that
    # cached this entity's descriptors has nothing to re-read when a board
    # is recalibrated - so rotating the id here would invalidate every
    # cached model to publish a number that is not in any of them. They are
    # excluded BY NAME rather than by an allow-list, so a future gptp key
    # that IS descriptor content joins the hash by default, which is the
    # safe direction for this particular mistake.
    if cfg.get("gptp") is not None:
        shape["gptp"] = {k: v for k, v in cfg["gptp"].items()
                         if k not in GPTP_LATENCY_KEYS}
    if i["cluster_policy"] == "role-pools":
        shape["cluster_pools"] = {
            "physical": [i["physical_channels"]["capture"],
                         i["physical_channels"]["render"]],
            "pilot": bool(i["cluster_pools"].get("pilot", False)),
            "loopback": int(i["cluster_pools"].get("loopback", 0)),
        }
        # #584: which input ports own the physical render clusters is model
        # shape (#495: what the generator decides about the descriptors is
        # hashed). CONDITIONAL, so a config that declares no binding hashes
        # exactly as before.
        if "cluster_render_ports" in i:
            shape["cluster_pools"]["render_ports"] = i["cluster_render_ports"]
    if i.get("cluster_fabric", {}).get("input_loopback_lane"):
        shape["input_loopback_lane"] = True
    return shape


def derive_model_id(shape: dict[str, Any], oui: int = MODEL_ID_OUI,
                    oui_bits: int = 24) -> int:
    """Deterministic EUI-64 from the model shape, under the vendor prefix
    `oui` of `oui_bits` bits, 24 (an OUI) or 36 (an OUI-36)
    (`entity.vendor_oui`, default MODEL_ID_OUI; recipe in
    sw/builder/README-parameters.md). The prefix is not a hash input, so a
    declared one moves the top `oui_bits` bits; the hash's low 64 - oui_bits
    bits fill the rest, so a 24-bit OUI gives the ids it always gave."""
    if oui_bits not in MODEL_ID_PREFIX_BITS or not 0 <= oui < 1 << oui_bits:
        raise ValueError(f"vendor prefix 0x{oui:X} of {oui_bits} bits: a "
                         f"24-bit OUI or a 36-bit OUI-36 only")
    canon = json.dumps(shape, sort_keys=True, separators=(",", ":")).encode()
    top8 = int.from_bytes(hashlib.sha256(canon).digest()[:8], "big")
    hash_bits = 64 - oui_bits
    mask = (1 << hash_bits) - 1
    return (oui << hash_bits) | (top8 & mask)


# ---------------------------------------------- gPTP engine pinned dataset --
GPTP_UCODE_GENERATOR = (
    ROOT / "gptp-processor" / "hdl" / "ucode" / "gen_gptp_ucode.py")

#! The gptp: fields the engine generator CONSUMES: priority1 (--p1) and,
#! since FPGA-gPTP #100, clock_accuracy (--clock-accuracy, 802.1AS-2011
#! 8.6.2.3), which is per board (#843). Everything else in the section it
#! hardcodes ([R-parallel] on #228). MAC and the clock frequency are
#! consumed too, from platform/constraints, not gptp:. gptp.domain is
#! pinned to 0 by its own Milan rule and the engine emits 0.
GPTP_ENGINE_CONSUMED = ("priority1", "clock_accuracy")

#: clockAccuracy for a board whose LocalClock and ClockSource accuracy is
#: not specified or unknown: 802.1AS-2011 8.6.2.3 b) sets 254 (0xFE). A
#: config that omits gptp.clock_accuracy states nothing, so it gets this.
GPTP_CLOCK_ACCURACY_UNKNOWN = 0xFE
#: The values a config may state. IEEE 1588-2008 7.6.2.5 takes the value
#: from Table 6: 0x20..0x31 name an accuracy and 0xFE is "Unknown". The
#: rest are reserved or kept for other PTP profiles, which 802.1AS-2011
#: 8.6.2.3 does not use, so the builder refuses them (#843).
GPTP_CLOCK_ACCURACY_VALUES = frozenset(range(0x20, 0x32)) | {0xFE}

#: The parse below is of a pinned generator that cannot change under a running
#: process, so it is done once and kept here. A CONTAINER that is mutated, not
#: a name that is rebound - the same idiom as _TDM_WIRED_CACHE above, and the
#: reason no function in this module needs a `global`.
_GPTP_ENGINE_PINS_CACHE = {}


def _engine_const(lines, pattern, what):
    """Exactly one live match in the comment-stripped generator source.
    Zero means the authority moved and this derivation is blind; two means
    it is ambiguous. Refuse both (derive, never mirror a constant)."""
    hits = [m.group(1) for ln in lines for m in [re.match(pattern, ln)] if m]
    if len(hits) != 1:
        raise ConfigError(
            f"gen_gptp_ucode.py: {len(hits)} live matches for {what}, "
            f"need exactly 1; the engine's Announce dataset cannot be "
            f"derived, refusing rather than defaulting ([R-parallel] on "
            f"#228)")
    return int(hits[0], 0)


def _engine_generator_text() -> str:
    """The pinned engine generator's source, or the refusal that says why
    nothing downstream may guess in its absence. One copy of that message:
    two derivations read this file now, and a second wording of "the
    submodule is the authority" is a second thing to keep true."""
    if not GPTP_UCODE_GENERATOR.is_file():
        raise ConfigError(
            "the gptp-processor submodule is not checked out, and its "
            "generator is the authority the gPTP descriptor dataset "
            "derives from ([R-parallel] on #228): run `git submodule "
            "update --init gptp-processor` before loading a config")
    return GPTP_UCODE_GENERATOR.read_text(encoding="utf-8")


def gptp_engine_port_number(source: str | None = None) -> int:
    """thisPort's portNumber, PARSED from the pinned engine generator.

    The engine holds ONE definition of it (`OUR_PORTNUM_C`): `e_hdr` writes
    it into the sourcePortIdentity of every message the plane transmits,
    and the Pdelay receive guards qualify a received
    requestingPortIdentity.portNumber against the same word. So it is the
    port number a controller reads off the wire.

    AVB_INTERFACE's `port_number` (1722.1-2021 7.2.8) names that same port,
    and the descriptor said 0 while the engine announced 1 until issue
    #462: a controller correlating the descriptor with the gPTP port
    identity - which is what the GET_AVB_INFO and GET_AS_PATH consumers do
    - read two different numbers for the one port. The descriptor follows
    the engine, and it is DERIVED here rather than restated, for the
    reason gptp_engine_pins() gives: a mirrored literal diverges in
    silence on a submodule bump. `source` is for the test suite's
    synthetic fixtures only."""
    from_file = source is None
    if from_file:
        if "portnum" in _GPTP_ENGINE_PINS_CACHE:
            return _GPTP_ENGINE_PINS_CACHE["portnum"]
        source = _engine_generator_text()
    lines = [ln.split("#", 1)[0].rstrip() for ln in source.splitlines()]
    pn = _engine_const(lines,
                       r"OUR_PORTNUM_C\s*=\s*(0[xX][0-9A-Fa-f]+|\d+)$",
                       "OUR_PORTNUM_C")
    if not 1 <= pn <= 0xFFFF:
        # 802.1AS-2011 8.5.2 / IEEE 1588 portNumber is 1..65535; 0 is the
        # "no port" encoding, so an engine announcing it would be the
        # defect this derivation exists to surface, not a value to copy.
        raise ConfigError(
            f"gen_gptp_ucode.py: OUR_PORTNUM_C {pn} is not a portNumber "
            f"(802.1AS-2011 8.5.2 numbers ports from 1), so the "
            f"AVB_INTERFACE port_number cannot be derived from it")
    if from_file:
        _GPTP_ENGINE_PINS_CACHE["portnum"] = pn
    return pn


def gptp_engine_pins(source: str | None = None) -> dict[str, int]:
    """The Announce fields the fabric engine transmits from constants,
    PARSED from the pinned generator (never restated here: a mirrored 248
    or 0x436A would diverge in silence on a submodule bump). The generator
    consumes --mac, --p1, --clk-hz and, since FPGA-gPTP #100,
    --clock-accuracy; priority2, clockClass, offsetScaledLogVariance and
    the per message logMessageInterval octets are constants in its source,
    so the AVB_INTERFACE descriptor must be derived FROM them
    ([R-parallel] on #228). clockAccuracy is not among them: it is the
    config's gptp.clock_accuracy, passed per image by gptp_ucode_args()
    (#843). `source` is for the test suite's synthetic fixtures only."""
    from_file = source is None
    if from_file:
        if "pins" in _GPTP_ENGINE_PINS_CACHE:
            return dict(_GPTP_ENGINE_PINS_CACHE["pins"])
        source = _engine_generator_text()
    num = r"(0[xX][0-9A-Fa-f]+|\d+)"          # captured value
    anum = r"(?:0[xX][0-9A-Fa-f]+|\d+)"       # matched, not captured
    lines = [ln.split("#", 1)[0].rstrip() for ln in source.splitlines()]
    p2 = _engine_const(
        lines, rf"P1_C\s*,\s*P2_C\s*=\s*\d+\s*,\s*{num}$", "P2_C")
    cq = _engine_const(lines, rf"CQ_C\s*=\s*{num}$", "CQ_C")
    if not 0 <= cq <= 0xFFFFFFFF:
        raise ConfigError(f"gen_gptp_ucode.py: CQ_C 0x{cq:X} is not a "
                          f"32-bit clockQuality word")

    def logint(mtype: str, name: str) -> int:
        """e_hdr's logint argument for one TX message type: the wire
        logMessageInterval octet, sign-extended."""
        v = _engine_const(
            lines,
            rf"\s*e_hdr\(p,\s*{mtype},\s*\w+,\s*{num},\s*{anum}\)$",
            f"e_hdr {name} TX")
        if not 0 <= v <= 0xFF:
            raise ConfigError(f"gen_gptp_ucode.py: {name} logMessageInterval "
                              f"0x{v:X} is not an octet")
        return v - 256 if v >= 128 else v

    pins = dict(
        priority2=p2,
        clock_class=(cq >> 24) & 0xFF,
        offset_scaled_log_variance=cq & 0xFFFF,
        log_sync_interval=logint("0x0", "Sync"),
        log_announce_interval=logint("0xB", "Announce"),
        log_pdelay_interval=logint("0x2", "Pdelay_Req"),
    )
    if from_file:
        _GPTP_ENGINE_PINS_CACHE["pins"] = dict(pins)
    return pins


def gptp_ucode_args(cfg: dict[str, Any]) -> list[str]:
    """The engine generator options for one loaded config: station MAC,
    priority1, fabric clock and clockAccuracy (802.1AS-2011 8.6.2.3).
    One list, used by the build and by the milan_dp gPTP legs (#843), so
    the image a leg runs carries the clockAccuracy that config ships."""
    mac = _mac48(cfg["platform"]["mac_address"], "platform.mac_address")
    return ["--mac", f"0x{mac:012x}",
            "--p1", str(cfg["gptp"]["priority1"]),
            "--clk-hz", str(cfg["constraints"]["milan_clk_hz"]),
            "--clock-accuracy", f"0x{cfg['gptp']['clock_accuracy']:02X}"]


def _gptp_clock_accuracy_key(gp_raw: dict[str, Any]) -> int:
    """gptp.clock_accuracy, the clockAccuracy this board announces and its
    AVB_INTERFACE descriptor states (802.1AS-2011 8.6.2.3, #843).

    The engine generator takes it per image (--clock-accuracy, FPGA-gPTP
    #100), so it is the board's claim, not an engine constant. A board
    whose oscillator is characterised states the Table 6 value; one that
    is not states 0xFE or omits the key, which 8.6.2.3 b) makes 0xFE."""
    v = int(gp_raw.get("clock_accuracy", GPTP_CLOCK_ACCURACY_UNKNOWN))
    if v not in GPTP_CLOCK_ACCURACY_VALUES:
        raise ConfigError(
            f"gptp.clock_accuracy 0x{v:X} is not a clockAccuracy this "
            f"profile announces: IEEE 1588-2008 7.6.2.5 takes the value "
            f"from Table 6, 0x20..0x31 or 0xFE (unknown, 802.1AS-2011 "
            f"8.6.2.3 b)); the others are reserved or for other PTP "
            f"profiles (#843)")
    return v


def _load_document(path):
    """The YAML file, checked for being this schema at this major."""
    with open(path) as f:
        cfg = yaml.safe_load(f)
    if not isinstance(cfg, dict):
        raise ConfigError(f"{path}: not a YAML mapping")

    if cfg.get("schema") != SCHEMA_ID:
        raise ConfigError(f"{path}: schema must be '{SCHEMA_ID}'")
    ver = str(cfg.get("schema_version", ""))
    if not ver.startswith(SCHEMA_MAJOR + "."):
        raise ConfigError(f"{path}: schema_version {ver} (need {SCHEMA_MAJOR}.x)")
    return cfg


def _load_entity(cfg, path, placement):
    """The ENTITY descriptor facts the config owns. The firmware
    version is NOT among them - it is derived from the gateware, at the
    config's control placement (a split image reads major 0x0003, #665)."""
    # entity (entity_model_id resolved AFTER streams/interface: hash needs
    # the derived layout)
    ent = _req(cfg, "entity", path)
    # THE FIRMWARE VERSION IS NOT A CONFIG DECLARATION.  It is a fact about
    # the gateware, it lives in hdl/common/csr/milan_csr.sv's VERSION
    # parameter, and it is DERIVED here.  A config copy - even one that
    # happens to agree today - is a second answer to "what version is this",
    # and the second answer is the one controllers get: all three configs
    # said "0.1.0" while the fabric was at 0x0001_0016, so every board we
    # ship told Hive it ran firmware 0.1.0.  Refuse the key outright rather
    # than compare-and-prefer: an agreeing copy still has to be edited in two
    # places on every ABI bump, which is how it stops agreeing.
    if "firmware_version" in ent:
        raise ConfigError(
            f"entity.firmware_version: remove it. The firmware version is "
            f"derived from the gateware's VERSION parameter "
            f"(hdl/common/csr/milan_csr.sv), which is where it lives; this "
            f"build derives {rtl_firmware_version(0, placement)!r}. For a firmware "
            f"respin with no CSR-ABI change use entity.firmware_rev.")
    rev = ent.get("firmware_rev", 0)
    if isinstance(rev, bool) or not isinstance(rev, int) or rev < 0:
        raise ConfigError(
            f"entity.firmware_rev: {rev!r} is not a non-negative integer")
    n = dict(
        name=_req(ent, "name", "entity"),
        vendor_name=ent.get("vendor_name", "Kebag Logic"),
        firmware_version=rtl_firmware_version(rev, placement),
        firmware_rev=rev,
        serial_number=_req(ent, "serial_number", "entity"),
        group_name=ent.get("group_name", ""),
    )
    eid = ent.get("entity_id", "mac-derived")
    n["entity_id"] = eid if eid == "mac-derived" else _fmt64(eid, "entity.entity_id")
    for k in ("name", "serial_number", "group_name", "firmware_version"):
        if len(str(n[k]).encode()) > 63:
            raise ConfigError(f"entity.{k}: exceeds 63 bytes (AEM cstr64)")
    # schema 1.2: the LOCALE identifier. Carried ONLY when declared, so a
    # config that states none keeps a byte-identical overlay and the
    # descriptor layer's own literal (aem_descriptors.LOCALE_IDENTIFIER).
    locale = ent.get("locale")
    if locale is not None:
        n["locale"] = _aem_string(locale, "entity.locale")
    _verify_entity_capabilities(ent)
    return n


def _aem_string(v, ctx):
    """One declared AEM string (schema 1.2): non-empty UTF-8 that fills at
    most the 64-octet field, with no NUL. Longer text would be served cut by
    cstr(), possibly through a character, and a NUL would end the name early
    in READ_DESCRIPTOR while the image's name table refuses the bytes after
    it (avdecc/gen_aemi_image.py _text_from_name)."""
    if not isinstance(v, str) or not v:
        raise ConfigError(f"{ctx}: must be a non-empty string")
    try:
        raw = v.encode("utf-8")
    except UnicodeEncodeError as e:
        raise ConfigError(f"{ctx}: not encodable as UTF-8 ({e.reason})") from e
    if b"\0" in raw:
        raise ConfigError(f"{ctx}: contains a NUL, which ends an AEM string")
    if len(raw) > AEM_STRING_BYTES:
        raise ConfigError(f"{ctx}: exceeds {AEM_STRING_BYTES} bytes (AEM cstr64)")
    return v


def _declared_uint(v: Any, bits: int, ctx: str) -> int:
    """An unsigned quoted hex field, refused outside `bits` bits."""
    return _hex_text(v, bits, ctx, "a hex integer")


def _vendor_oui(ent):
    """entity.vendor_oui (schema 1.2): the vendor prefix a hash-derived
    entity_model_id is folded under and its width, (MODEL_ID_OUI, 24) by
    default. Its digit count, leading zeros included, is its width: up to 6
    digits are a 24-bit OUI (IEEE RA MA-L), as every earlier image read them,
    9 a 36-bit OUI-36 (MA-S); 7, 8 or more than 9 are refused. The I/G bit
    of the first octet is refused: an OUI never carries it, and D4
    (docs/ENDSTATION_BUILDER.md) records that 6.2.2.8 uses that bit of the
    EUI-64 for dynamically assigned ids, which this builder never emits."""
    if "vendor_oui" not in ent:
        return MODEL_ID_OUI, 24
    v = ent["vendor_oui"]
    oui = _declared_uint(v, max(MODEL_ID_PREFIX_BITS), "entity.vendor_oui")
    digits = len(HEX_TEXT.fullmatch(v)[1].replace("_", ""))
    if 6 < digits < 9:
        raise ConfigError(
            f"entity.vendor_oui: {v!r} is outside 24 bits ({digits} hex digits, "
            f"at most 6; a 36-bit OUI-36 holds exactly 9)")
    bits = 24 if digits <= 6 else 36
    if (oui >> (bits - 8)) & 1:
        raise ConfigError(
            f"entity.vendor_oui 0x{oui:0{bits // 4}X} sets the I/G bit of its first "
            f"octet: that is a group address, not an OUI, and it would mark "
            f"every hash-derived entity_model_id as dynamically assigned")
    return oui, bits


def _verify_entity_capabilities(ent):
    """entity.entity_capabilities (schema 1.2): DECLARED AND VERIFIED, never
    chosen. The ADP engine sends pp_adp_pkg::ADP_ENTITY_CAPS_C with no CSR in
    the path and avdecc/gen_aemi_image.py bakes the same constant into the
    ENTITY descriptor (1722.1-2021 Table 7-2: the field 'is the same as' the
    ADPDU's), so a config may state that value and nothing else - the
    gptp_engine_pins rule for the Announce dataset. Absent, nothing changes:
    the image derives it as before. One parser: gen_aemi_image's."""
    if "entity_capabilities" not in ent:
        return
    declared = _declared_uint(ent["entity_capabilities"], 32, "entity.entity_capabilities")
    desc = ROOT / "protocol-processor" / "hdl" / "aecp" / "desc"
    if not (desc / "gen_desc_image.py").is_file():
        raise ConfigError(
            "entity.entity_capabilities is checked against the protocol "
            "processor's ADP_ENTITY_CAPS_C, and that submodule is not checked "
            "out: run `git submodule update --init protocol-processor`")
    for d in (ROOT / "avdecc", desc):
        if str(d) not in sys.path:
            sys.path.insert(0, str(d))
    import gen_aemi_image as _join
    try:
        caps, where = _join.adp_entity_capabilities_declaration()
    except _join.image.ImageError as e:
        raise ConfigError(
            f"entity.entity_capabilities cannot be verified: {e}") from e
    if declared != caps:
        raise ConfigError(
            f"entity.entity_capabilities 0x{declared:08X} diverges from "
            f"ADP_ENTITY_CAPS_C = 0x{caps:08X} at {where}: the ADP engine "
            f"advertises that constant and the image's ENTITY descriptor "
            f"repeats it (1722.1-2021 Table 7-2), so a config cannot choose "
            f"another value. State 0x{caps:08X} or omit the key")


def _load_names(cfg, clocking):
    """The schema 1.2 `names:` block. Returns {"objects": {key: name},
    "clock_sources": {source type: name}} holding what the config DECLARES,
    nothing else: the defaults stay with their owners (OBJECT_NAMES in the
    descriptor layer, CLOCK_SOURCE_NAMES here). Accepted by TABLE, those two
    being the whole key set, and a name for a CLOCK_SOURCE this config does
    not emit is refused: a name that lands nowhere is a declaration the
    image contradicts. 1722.1-2021 6.2.2.8 keeps object_name out of model
    structure, so none of these reaches model_shape()."""
    raw = cfg.get("names")
    if raw is None:
        return {"objects": {}, "clock_sources": {}}
    known = sorted(OBJECT_NAMES) + ["clock_sources"]
    if not isinstance(raw, dict) or set(raw) - set(known):
        raise ConfigError(
            f"names: must be a mapping with keys among {known}"
            + (f" (unknown {sorted(set(raw) - set(known))})"
               if isinstance(raw, dict) else ""))
    objects = {k: _aem_string(raw[k], f"names.{k}")
               for k in OBJECT_NAMES if k in raw}
    cs = raw.get("clock_sources")
    if cs is None:
        return {"objects": objects, "clock_sources": {}}
    if not isinstance(cs, dict) or set(cs) - set(CLOCK_SOURCE_NAMES):
        raise ConfigError(
            f"names.clock_sources: must be a mapping with keys among "
            f"{sorted(CLOCK_SOURCE_NAMES)}")
    sources = {}
    for k in CLOCK_SOURCE_NAMES:
        if k not in cs:
            continue
        src = CLOCK_SOURCE_NAME_KEY_SOURCE[k]
        if src not in clocking["media_clock_sources"]:
            raise ConfigError(
                f"names.clock_sources.{k}: this config emits no {src} "
                f"CLOCK_SOURCE (clocking.media_clock_sources "
                f"{clocking['media_clock_sources']}), so the name would land "
                f"nowhere")
        sources[k] = _aem_string(cs[k], f"names.clock_sources.{k}")
    # A shape with several AAF listeners numbers each stream source's name
    # (" <k>"), and the numbered name must still fit the 64-octet field: a
    # name the overlay would have to cut is refused here, by its key.
    if "stream" in sources:
        n_l = len(_req(cfg, "streams", "config").get("listeners") or [])
        if n_l > 1:
            longest = f"{sources['stream']} {n_l - 1}"
            if len(longest.encode("utf-8")) > AEM_STRING_BYTES:
                raise ConfigError(
                    f"names.clock_sources.stream: '{longest}' is the name "
                    f"of AAF listener {n_l - 1}'s source and exceeds the "
                    f"{AEM_STRING_BYTES}-octet object_name field (IEEE "
                    "1722.1-2021 7.2.9)")
    return {"objects": objects, "clock_sources": sources}



def _load_board(cfg, path):
    """The board target and its pin/clock constraints. Returns
    (target, constraints)."""
    brd = _req(cfg, "board", path)
    target = _req(brd, "target", "board")
    if target not in BOARDS:
        raise ConfigError(f"board.target '{target}' not in {sorted(BOARDS)}")
    # An FPGA product's one gPTP owner is its fabric plane (#259), so naming
    # another one here is refused, never ignored: an ignored key would build
    # the fabric owner under a config that says it has none (#983).
    if "gptp_owner" in brd:
        raise ConfigError(
            f"board.gptp_owner: {target} is an FPGA target, whose gPTP owner "
            f"is its fabric plane (board.features.fabric_gptp, #259); a "
            f"gptp_owner names a host-profile board's own (board.target "
            f"'{HOST_TARGET}', #983). Remove the key")
    binfo = BOARDS[target]
    c = _req(brd, "constraints", "board")
    if not isinstance(c, dict):
        raise ConfigError("board.constraints: must be a mapping")
    constraint_keys = {
        "sys_clk_hz", "milan_clk_hz", "l2_bytes", "phy",
        "gtx_tx_invert", "floorplan", "flashboot", "uart_baudrate",
        "num_queues", "eth_port",
    }
    unknown = sorted(set(c) - constraint_keys)
    if unknown:
        raise ConfigError(f"board.constraints: unknown key(s) {unknown}")
    cons = dict(
        sys_clk_hz=int(c.get("sys_clk_hz", binfo["sys_clk_hz_default"])),
        milan_clk_hz=int(_req(c, "milan_clk_hz", "board.constraints")),
        l2_bytes=_pow2_or_zero(_req(c, "l2_bytes", "board.constraints"),
                               "board.constraints.l2_bytes"),
        phy=_req(c, "phy", "board.constraints"),
        gtx_tx_invert=bool(c.get("gtx_tx_invert", False)),
        floorplan=bool(c.get("floorplan", False)),
        flashboot=c.get("flashboot", "baremetal"),
        uart_baudrate=int(c.get("uart_baudrate", 115200)),
        num_queues=int(c.get("num_queues", 5)),   # = NUMBER_OF_QUEUES; gate 18c
                                                  # pins this against the package,
                                                  # so a stale 4 here would make
                                                  # every config that omits the
                                                  # key fail rather than build
        eth_port=c.get("eth_port"),
    )
    if cons["phy"] != binfo["phy"]:
        raise ConfigError(f"board.constraints.phy '{cons['phy']}' contradicts "
                          f"{target} ({binfo['phy']})")
    if cons["gtx_tx_invert"] and not binfo["gmii_knobs"]:
        raise ConfigError(f"gtx_tx_invert is a GMII knob; {target} is {binfo['phy']}")
    if cons["flashboot"] not in ("none", "baremetal"):
        raise ConfigError(
            f"flashboot '{cons['flashboot']}' not none|baremetal")
    # shaper queue count = ethernet_packet_pkg::NUMBER_OF_QUEUES; the CBS
    # tables (IDLE_SLOPE_*/HI_CREDIT/LO_CREDIT) are sized by it and the CSR
    # CAP[3:0] advertises it - a config that disagrees with the RTL package
    # would silently mis-size CLS_PRIO_REGEN and the class-A queue select.
    # NOT a power of two: the USER's egress map is FIVE queues
    # (q4 class A .. q0 best effort, docs/reference/EGRESS_QUEUE_MAP.md) -
    # the six-queue map missed placement on the xc7a100t by 282 slices and
    # the spare queue was dropped. The ceiling is what ceil(log2 N) can index
    # inside one 32-bit CLS_TC_QUEUE_MAP word (8 traffic classes x 4 bits),
    # i.e. 16; the RTL tables are written out to 5, so hold the gate at 8.
    if not (isinstance(cons["num_queues"], int) and 1 <= cons["num_queues"] <= 8):
        raise ConfigError(f"num_queues {cons['num_queues']} outside 1..8")
    if not cons["milan_clk_hz"] <= cons["sys_clk_hz"]:
        raise ConfigError("milan_clk_hz must not exceed sys_clk_hz")
    if cons["eth_port"] is not None and cons["eth_port"] not in binfo["eth_ports"]:
        raise ConfigError(f"board.constraints.eth_port '{cons['eth_port']}' "
                          f"invalid for {target} (choices {binfo['eth_ports'] or '(none)'})")
    return target, cons


def _load_host_board(cfg, path, control):
    """The host profile's board section (#983): its gPTP owner and the two
    port facts SRP's checks read. Returns (HOST_TARGET, constraints).

    Descriptor-only, so every FPGA declaration is refused by name rather
    than accepted and ignored: the fabric blocks (board.features), the pin
    and clock constraints, the SoC. The host program is the split
    placement's control firmware (sw/firmware/ctrl/host/mbx_model.c), so
    control.placement must say split."""
    brd = _req(cfg, "board", path)
    unknown = sorted(set(brd) - {"target", "gptp_owner", "constraints"})
    if unknown:
        raise ConfigError(
            f"board: {unknown} on board.target '{HOST_TARGET}': the host "
            f"profile is descriptor-only and elaborates no fabric, so it takes "
            f"gptp_owner and constraints {list(HOST_CONSTRAINTS)} alone (#983)")
    owner = _req(brd, "gptp_owner", "board")
    if owner not in HOST_GPTP_OWNERS:
        raise ConfigError(
            f"board.gptp_owner {owner!r} is not one of {list(HOST_GPTP_OWNERS)}: "
            f"a host-profile board's gPTP owner is its own PHC (#983)")
    if control["placement"] != "split":
        raise ConfigError(
            f"control.placement {control['placement']!r} on board.target "
            f"'{HOST_TARGET}': the host program is the split placement's "
            f"control firmware on the mailbox model; all-fabric names the "
            f"protocol processor, which a host board does not have (#983)")
    if "soc" in cfg:
        raise ConfigError(
            f"soc: board.target '{HOST_TARGET}' builds no SoC; remove the "
            f"section (#983)")
    c = _req(brd, "constraints", "board")
    if not isinstance(c, dict) or set(c) - set(HOST_CONSTRAINTS):
        raise ConfigError(
            f"board.constraints: board.target '{HOST_TARGET}' takes "
            f"{list(HOST_CONSTRAINTS)} alone (#983)")
    link = _req(c, "link_mbps", "board.constraints")
    if type(link) is not int or link not in HOST_LINK_MBPS:
        raise ConfigError(
            f"board.constraints.link_mbps {link!r} not in {list(HOST_LINK_MBPS)}"
            f": the port's rate, which SRP's class A ceiling is computed "
            f"against (Milan v1.2 5.6)")
    queues = c.get("num_queues", 5)
    if not (type(queues) is int and 1 <= queues <= 8):
        raise ConfigError(f"num_queues {queues} outside 1..8")
    return HOST_TARGET, dict(link_mbps=link, num_queues=queues,
                             gptp_owner=owner)


def _load_clocking(cfg, path):
    """The media clock: its rate, the sources that may drive it and
    the two CRF stream formats."""
    clk = _req(cfg, "clocking", path)
    rate = int(_req(clk, "sampling_rate_hz", "clocking"))
    if rate not in BASE_RATE_HZ:
        raise ConfigError(f"sampling_rate_hz {rate} not an AAF base rate "
                          f"(Milan v1.2 6.2: {sorted(BASE_RATE_HZ)})")
    srcs = clk.get("media_clock_sources", ["internal", "crf"])
    if not srcs:
        raise ConfigError(
            "clocking.media_clock_sources: L6 requires at least one source "
            "(Milan v1.2 5.3.3.6)")
    # #629 (owner decision 2026-10-01, reversing #389 option (a) for AAF
    # Stream Inputs): `input_stream` asks for one INPUT_STREAM CLOCK_SOURCE
    # per AAF listener, located on that listener's STREAM_INPUT, and the
    # fabric follows it through the AAF clock meter
    # (docs/design/MEDIA_CLOCK_FOLLOWING.md). Each source class takes its
    # index by the builder's class order (D1), never by its position here.
    bad = set(srcs) - set(CLOCK_SOURCE_CLASS_ORDER)
    if bad:
        raise ConfigError(f"media_clock_sources: unknown {sorted(bad)}")
    if len(set(srcs)) != len(srcs):
        raise ConfigError(f"media_clock_sources: {srcs} repeats a source")
    dflt = clk.get("default_source", srcs[0])
    if dflt not in srcs:
        raise ConfigError(f"default_source '{dflt}' not in media_clock_sources")
    co = clk.get("crf_output") or {}
    if not isinstance(co, dict):
        raise ConfigError("clocking.crf_output must be a mapping "
                          "(enabled + format)")
    clocking = dict(
        sampling_rate_hz=rate,
        audio_unit_rates_hz=[int(r) for r in
                             clk.get("audio_unit_rates_hz", [rate])],
        media_clock_sources=list(srcs),
        default_source=dflt,
        crf_sink=bool(clk.get("crf_sink", True)),
        crf_format=_crf_format(clk.get("crf_format", CRF_FORMAT_DEFAULT),
                          "clocking.crf_format"),
        crf_output=bool(co.get("enabled", False)),
        crf_output_format=_crf_format(co.get("format", CRF_FORMAT_DEFAULT),
                                 "clocking.crf_output.format"),
        crf_output_presentation_time_offset_ns=_factory_offset(
            co, "clocking.crf_output"),
        audio_pll_hz=int(clk.get("audio_pll_hz", soc_audio_const(
            "AUDIO_CLK_HZ", 24_576_000))),
    )
    rates = clocking["audio_unit_rates_hz"]
    if len(rates) > MAX_AUDIO_UNIT_RATES:
        raise ConfigError(
            f"clocking.audio_unit_rates_hz has {len(rates)} entries; "
            f"processor walk bound is {MAX_AUDIO_UNIT_RATES} (L10, "
            "protocol-processor/docs/architecture/07_memory_maps.md section 3.1)")
    if len(set(rates)) != len(rates):
        raise ConfigError("clocking.audio_unit_rates_hz contains duplicate entries")
    if rate not in rates:
        raise ConfigError("sampling_rate_hz must appear in audio_unit_rates_hz")
    # #399: the audio MMCM plan is FIXED. _CRG derives the audio clock from a
    # two-stage integer chain whose error is the achievable optimum from a
    # 100 MHz reference, and that clock is 24.576 MHz BY CONTRACT - KL_crf_tx
    # divides it /512 for the 48 kHz CRF event, KL_i2s_playback /2 /8 /512 for
    # the DAC, KL_mmcm_drp_servo measures it. Re-rating it is roadmap item 6,
    # so this key cannot DRIVE the plan; what it must not do is be accepted
    # while disagreeing with it, because then the AES3 serial clock below is
    # divided out of a reference the gateware does not have. Refuse by name,
    # against the rate read out of the SoC glue rather than a second copy.
    soc_pll = soc_audio_const("AUDIO_CLK_HZ", 24_576_000)
    if clocking["audio_pll_hz"] != soc_pll:
        raise ConfigError(
            f"clocking.audio_pll_hz {clocking['audio_pll_hz']} is not the "
            f"audio clock this fabric produces ({soc_pll} Hz, "
            f"sw/litex/milan_soc.py AUDIO_CLK_HZ): the audio MMCM is a fixed "
            f"two-stage integer plan and re-rating it is the MMCM-DRP "
            f"media-clock servo (roadmap item 6), so a build would elaborate "
            f"{soc_pll} Hz whatever this says and the AES3 serial clock would "
            f"be divided out of a reference that does not exist")
    if clocking["crf_sink"] and "crf" not in srcs:
        raise ConfigError("crf_sink needs 'crf' in media_clock_sources")
    # #389, the converse: the CRF CLOCK_SOURCE's location IS the CRF sink's
    # STREAM_INPUT, so without that sink there is no stream for it to name
    # and _overlay_clock_sources emits no descriptor for it.
    # Accepted-and-dropped is a lie one layer up: the key still entered
    # model_shape, so two configs whose descriptors are byte-identical
    # carried different entity_model_ids, and 6.2.2.8 asks a CHANGED model
    # for a new id, not an unchanged one for a second. `input_stream` cannot
    # meet the same case: _streams requires an AAF listener to locate it on.
    if "crf" in srcs and not clocking["crf_sink"]:
        raise ConfigError(
            "media_clock_sources offers 'crf' but clocking.crf_sink is "
            "false - the CRF CLOCK_SOURCE is located on that sink's "
            "STREAM_INPUT, so no descriptor can be emitted for it (#389). "
            "Declare the sink, or drop 'crf' from media_clock_sources")
    return clocking


def _gptp_domain_key(gp_raw):
    """gptp.domain, and the ONLY legal value is 0 (USER 2026-08-11).

    Milan v1.2 section 2 pins [802.1AS] to IEEE Std 802.1AS-2011 plus
    Cor1-2013 and Cor2-2015 - explicitly NOT 802.1AS-2020 - and
    802.1AS-2011 8.1 states: "The domain number of a gPTP domain shall
    be 0."  Multiple gPTP domains are an 802.1AS-2020 feature that
    Milan v1.2 does not adopt, so on a Milan network the number is a
    constant the entity REPORTS, never a parameter it chooses.

    This is not pedantry about an unused field.  Milan defines "the
    same gPTP domain" OPERATIONALLY, by grandmaster identity - 5.5.2:
    the source and sink "are located in the same gPTP domain (gPTP
    grandmaster IDs are the same)".  So the discriminator in ACMP
    binding is the GM id at CSR 0x624/0x628, and a non-zero
    domainNumber here would not select a second domain - it would
    simply make our ADPDU byte 48 disagree with every conformant peer
    on the wire while changing nothing about who we bind to.

    DO NOT confuse this with a CLOCK_DOMAIN.  Milan uses the word
    "domain" for five different things and the media-clock sense
    outnumbers this one 56 to 5: `clock domain` is the AEM
    CLOCK_DOMAIN descriptor and the `clock_domain_index` every STREAM
    descriptor carries, and it has nothing to do with 802.1AS.
    Redundancy is NOT a domain either - Milan 8.2.3 calls those the
    "Primary network and secondary network", paired by
    `redundant_streams` (8.2.5), and this build does not implement
    Section 8 at all."""
    v = int(gp_raw.get("domain", 0))
    if v != 0:
        raise ConfigError(
            f"gptp.domain {v} is not 0: Milan v1.2 section 2 pins "
            f"802.1AS-2011, whose 8.1 says 'The domain number of a "
            f"gPTP domain shall be 0'. Multi-domain is an 802.1AS-2020 "
            f"feature Milan does not adopt. If you meant a media clock "
            f"domain, that is the CLOCK_DOMAIN descriptor, not this.")
    return v


#: THE 100 Mb/s PAIR (#1032): the latency corrections the gPTP plane applies while the MAC runs MII, on a board
#: whose MAC can run at 100 Mb/s as well as 1000 (milan_soc.py's gmii_mii PHY model, GPTP_MII_SWITCH_P). That model
#: is the deferred live switch (#1058): a pair binds only in a build with --experimental-mii-live-switch.
GPTP_LATENCY_100M_KEYS = ("ingress_latency_100m_ns", "egress_latency_100m_ns")
#: Every latency key. None is descriptor content (#358), so none joins the model hash or the descriptor overlay.
GPTP_LATENCY_KEYS = ("ingress_latency_ns", "egress_latency_ns", *GPTP_LATENCY_100M_KEYS)


def _gptp_latency_key(gp_raw, k):
    """One per-board timestamp latency correction, nanoseconds
    (issue #358).

    IT HAS NO DEFAULT, and that is the point. The fabric gPTP plane
    is the only consumer of these two numbers and it applies them to
    every timestamp, so a generated zero would not mean "no
    correction is needed here" - it would mean "nobody measured this
    board", written in a way no reader can tell from the first. A
    board that really needs none states 0 and says why, which is a
    claim somebody made; an absent key is refused instead.

    The sixteen-bit ceiling is the publication width: `milan_csr`
    serves the applied pair as one read-only word at 0x7F0, so a
    larger value would be applied to every timestamp and read back
    truncated. `KL_gptp_shadow` refuses the same range at
    elaboration; this is the same rule at the layer that can name
    the config key."""
    if k not in gp_raw:
        raise ConfigError(
            f"gptp.{k} is required: the fabric gPTP plane is this "
            f"board's time owner (board.features.fabric_gptp) and it "
            f"applies both latency corrections to every timestamp. "
            f"State the measured value in nanoseconds, or 0 with a "
            f"comment saying the board is unmeasured - a generated "
            f"default would hide an unmeasured board (#358). The "
            f"measurement method is section 6 of the AX7101 board "
            f"porting guide, under docs/integration")
    v = int(gp_raw[k])
    if not 0 <= v <= 0xFFFF:
        raise ConfigError(
            f"gptp.{k} {v} outside 0..65535 ns: the applied pair is "
            f"published as one read-only CSR word with sixteen bits "
            f"per direction, so a wider value would be applied and "
            f"read back truncated (#358)")
    return v


def _load_gptp(cfg):
    """The gPTP clock attributes, or None when the config has no
    `gptp:` section. Every field the fabric engine hardcodes is taken
    FROM the engine and a config that states otherwise is refused."""
    # ONE source for the AVB_INTERFACE descriptor's static clock fields and
    # the fabric uCPU image. Fabric ownership (every product configuration,
    # #259) requires this section. Present => the section joins model_shape,
    # so a changed clock posture rotates a hash-derived entity_model_id
    # (controllers cache descriptor content by model id - measured
    # 2026-08-05: a stale cached model offered ports the flashed entity did
    # not have).
    gp_raw = cfg.get("gptp")
    gptp = None
    if gp_raw is not None:
        _known_gp = {"priority1", "priority2", "clock_class",
                     "clock_accuracy", "offset_scaled_log_variance",
                     "domain", "log_sync_interval", "log_announce_interval",
                     "log_pdelay_interval", *GPTP_LATENCY_KEYS}
        if not isinstance(gp_raw, dict) or set(gp_raw) - _known_gp:
            raise ConfigError(f"gptp: unknown keys "
                              f"{sorted(set(gp_raw) - _known_gp)} "
                              f"(known: {sorted(_known_gp)})")
        def _gp_u8(k, dflt):
            v = int(gp_raw.get(k, dflt))
            if not 0 <= v <= 255:
                raise ConfigError(f"gptp.{k} {v} outside 0..255")
            return v
        #! Engine-pinned fields ([R-parallel] on #228): the fabric engine
        #! consumes MAC, priority1, the clock frequency and clockAccuracy
        #! (--clock-accuracy, FPGA-gPTP #100, passed per config since
        #! #843); priority2, clockClass, offsetScaledLogVariance and the log
        #! intervals are constants in
        #! gptp-processor/hdl/ucode/gen_gptp_ucode.py and go out in every
        #! Announce. The descriptor takes the ENGINE's values, and a config
        #! stating anything else is refused, so the AEM dataset cannot
        #! disagree with the wire.
        pins = gptp_engine_pins()

        def _gp_pinned(k):
            if k in gp_raw and int(gp_raw[k]) != pins[k]:
                raise ConfigError(
                    f"gptp.{k} {int(gp_raw[k])} diverges from the fabric "
                    f"engine's {pins[k]}: the engine generator consumes "
                    f"{', '.join(GPTP_ENGINE_CONSUMED)} (plus MAC and clock "
                    f"frequency), and no option of it sets gptp.{k}, which "
                    f"is a constant in "
                    f"gptp-processor/hdl/ucode/gen_gptp_ucode.py. State "
                    f"{pins[k]} or omit the key ([R-parallel] on #228)")
            return pins[k]
        #! The port the whole section is about (#462). Not a config key and
        #! not a literal: `port_number` is the engine's OUR_PORTNUM_C, so
        #! the AVB_INTERFACE descriptor names the port the gPTP plane puts
        #! in its sourcePortIdentity. A config stating it is already
        #! refused by _known_gp above - there is nothing here to choose.
        gptp = dict(
            port_number=gptp_engine_port_number(),
            ingress_latency_ns=_gptp_latency_key(gp_raw,
                                                 "ingress_latency_ns"),
            egress_latency_ns=_gptp_latency_key(gp_raw,
                                                "egress_latency_ns"),
            priority1=_gp_u8("priority1", 248),
            priority2=_gp_pinned("priority2"),
            clock_class=_gp_pinned("clock_class"),
            clock_accuracy=_gptp_clock_accuracy_key(gp_raw),
            offset_scaled_log_variance=_gp_pinned(
                "offset_scaled_log_variance"),
            domain=_gptp_domain_key(gp_raw),
            log_sync_interval=_gp_pinned("log_sync_interval"),
            log_announce_interval=_gp_pinned("log_announce_interval"),
            log_pdelay_interval=_gp_pinned("log_pdelay_interval"),
            # THE 100 Mb/s PAIR (#1032), where the config states it: whether it must is the board's PHY
            # model's question (mii_latency_pair), which this section cannot see
            **{k: _gptp_latency_key(gp_raw, k) for k in GPTP_LATENCY_100M_KEYS if k in gp_raw},
        )
    return gptp


def _host_gptp_int(gp_raw, k, low, high):
    """One stated gptp: integer of a host profile, refused outside low..high."""
    v = gp_raw[k]
    if type(v) is not int or not low <= v <= high:
        raise ConfigError(f"gptp.{k} {v!r} outside {low}..{high}")
    return v


def _load_host_gptp(cfg):
    """The host profile's gPTP dataset (#983): what the AVB_INTERFACE
    descriptor states (IEEE 1722.1-2021 7.2.8), as the board's own gPTP
    program announces it from its PHC. Every field is stated
    (HOST_GPTP_STATED): there is no fabric engine to take a pin from. The
    Milan domain rule and the clockAccuracy table are the FPGA profiles'
    own functions, unchanged. The two latency corrections are refused: they
    are the fabric plane's timestamp corrections (#358), and a PHC owner
    timestamps for itself."""
    gp_raw = _req(cfg, "gptp", "config")
    known = {*HOST_GPTP_STATED, "domain"}
    if not isinstance(gp_raw, dict) or set(gp_raw) - known:
        raise ConfigError(
            f"gptp: board.target '{HOST_TARGET}' takes {sorted(known)} "
            f"(unknown {sorted(set(gp_raw) - known) if isinstance(gp_raw, dict) else gp_raw!r}); "
            f"ingress_latency_ns and egress_latency_ns are the fabric "
            f"plane's corrections (#358), which a PHC owner does not take")
    missing = [k for k in HOST_GPTP_STATED if k not in gp_raw]
    if missing:
        raise ConfigError(
            f"gptp.{missing[0]} is required on board.target '{HOST_TARGET}' "
            f"(missing {missing}): the AVB_INTERFACE descriptor repeats the "
            f"dataset the board's own gPTP program announces (IEEE "
            f"1722.1-2021 7.2.8) and no engine here supplies it (#983)")
    return dict(
        port_number=_host_gptp_int(gp_raw, "port_number", 1, 0xFFFE),
        priority1=_host_gptp_int(gp_raw, "priority1", 0, 255),
        priority2=_host_gptp_int(gp_raw, "priority2", 0, 255),
        clock_class=_host_gptp_int(gp_raw, "clock_class", 0, 255),
        clock_accuracy=_gptp_clock_accuracy_key(gp_raw),
        offset_scaled_log_variance=_host_gptp_int(
            gp_raw, "offset_scaled_log_variance", 0, 0xFFFF),
        domain=_gptp_domain_key(gp_raw),
        log_sync_interval=_host_gptp_int(gp_raw, "log_sync_interval", -128, 127),
        log_announce_interval=_host_gptp_int(gp_raw, "log_announce_interval", -128, 127),
        log_pdelay_interval=_host_gptp_int(gp_raw, "log_pdelay_interval", -128, 127),
    )


def _load_cluster_pools(aif, iinfo, kind, policy):
    """What the BOARD routes and what the D8 role pools declare.
    Returns (physical channels per direction, pools, loopback lane)."""
    cm = aif.get("cluster_mapping") or {}
    pc = aif.get("physical_channels")
    if pc is None:
        phys = dict(capture=iinfo["channels"], render=iinfo["channels"])
    else:
        if not isinstance(pc, dict) or set(pc) - {"capture", "render"}:
            raise ConfigError("audio_interface.physical_channels must be a "
                              "mapping with keys capture/render (channels the "
                              "BOARD actually routes, per direction)")
        phys = dict(capture=int(pc.get("capture", iinfo["channels"])),
                    render=int(pc.get("render", iinfo["channels"])))
    for d, v in phys.items():
        if not 0 <= v <= iinfo["channels"]:
            raise ConfigError(
                f"audio_interface.physical_channels.{d} {v} outside "
                f"0..{iinfo['channels']} (the {kind} interface width) - a "
                "board cannot route more channels than the selected "
                "interface family carries")
    # D8 role pools. Only role-pools consumes them; declaring pools under
    # another policy is a config that means two different things at once.
    pools = cm.get("pools") or {}
    if not isinstance(pools, dict) or set(pools) - {"pilot", "loopback"}:
        raise ConfigError("audio_interface.cluster_mapping.pools must be a "
                          "mapping with keys pilot/loopback (the "
                          "physical pool width comes from "
                          "audio_interface.physical_channels)")
    if pools and policy != "role-pools":
        raise ConfigError(
            f"audio_interface.cluster_mapping.pools is only read by the "
            f"role-pools policy; this config selects '{policy}', so the pools "
            "would be silently ignored (D8)")
    # task #65: WHICH POOL SOURCES THIS BUILD ACTUALLY ELABORATES. A pool is a
    # MODEL fact (the clusters exist and are named); whether the fabric can
    # feed it is a BUILD fact, and the two were allowed to disagree - the AX
    # declared 8 loopback clusters per talker port and woke with every talker
    # channel mapped to one, while milan_datapath left KL_chan_map_capture's
    # LOOP feed unconnected. Result: a conformant-looking GET_AUDIO_MAP over a
    # stream of digital silence. This block is the single declaration that
    # drives BOTH the milan_soc argv and the power-on map, so they cannot
    # drift apart again. Omitted entirely => today's answers exactly.
    fab = cm.get("fabric") or {}
    if not isinstance(fab, dict) or set(fab) - {"loopback_lane", "input_loopback_lane"}:
        raise ConfigError(
            "audio_interface.cluster_mapping.fabric must be a mapping with "
            "keys loopback_lane/input_loopback_lane (bool: legacy or mapped "
            "talker LOOP bucket)")
    if "input_loopback_lane" in fab and type(fab["input_loopback_lane"]) is not bool:
        raise ConfigError("input_loopback_lane must be bool")
    if fab and policy != "role-pools":
        raise ConfigError(
            "audio_interface.cluster_mapping.fabric is only read by the "
            f"role-pools policy; this config selects '{policy}'")
    lb_lane = bool(fab.get("loopback_lane", False))
    # #584: WHICH STREAM_PORT_INPUTs OWN THE PHYSICAL RENDER CHANNELS. `every`
    # (D8, the default) gives each port its own copy of them, so a render key
    # is the projection of one cluster per port and the last edit drives it;
    # `first` binds every one of them to STREAM_PORT_INPUT 0's clusters, in
    # order (D2's wire-truth rule), so each render key is the projection of ONE
    # cluster.
    render_ports = cm.get("render_ports")
    if render_ports is not None:
        if render_ports not in RENDER_PORTS:
            raise ConfigError(
                f"audio_interface.cluster_mapping.render_ports "
                f"{render_ports!r} not in {RENDER_PORTS}")
        if policy != "role-pools":
            raise ConfigError(
                "audio_interface.cluster_mapping.render_ports is only read by "
                f"the role-pools policy; this config selects '{policy}'")
    if lb_lane and not int(pools.get("loopback", 0)):
        raise ConfigError(
            "cluster_mapping.fabric.loopback_lane is set but pools.loopback "
            "is 0: the build would carry the rx -> talker LOOP bucket "
            "(+2303 LUT / +1542 FF at 8x8) with no cluster naming it")
    # USER 2026-08-05: the port channel space can be NAMED from the config
    # ("prepare it to be software defined"): channel_names[k] names channel k
    # of every stream port; loopback/physical names are role-prefixed.
    # 1722.1-2021 6.2.2.8 excludes object_name from the model
    # shape, so names never move a hash-derived entity_model_id.
    return phys, pools, lb_lane, render_ports


def _load_channel_names(aif, phys):
    """The optional per-port-channel names, or None."""
    names = aif.get("channel_names")
    if names is not None:
        if (not isinstance(names, list) or not names
                or not all(isinstance(n, str) and 0 < len(n) <= 48
                           for n in names)):
            raise ConfigError(
                "audio_interface.channel_names must be a non-empty list of "
                "strings (each 1..48 chars), one per port channel")
        need = max(phys["capture"], phys["render"])
        if len(names) < need:
            raise ConfigError(
                f"audio_interface.channel_names has {len(names)} names but "
                f"this shape's widest named pool needs {need}")
    return names


def _host_interface(aif, kind):
    """A host profile's audio interface family (HOST_INTERFACES, #983), its
    channel width the declared audio_interface.channels. The FPGA families
    are not among them, nor is this one among INTERFACES."""
    if kind not in HOST_INTERFACES:
        raise ConfigError(
            f"audio_interface.kind '{kind}' not in {sorted(HOST_INTERFACES)} "
            f"(board.target '{HOST_TARGET}': the FPGA front-ends are not this "
            f"board's)")
    channels = _req(aif, "channels", "audio_interface")
    if type(channels) is not int or not 1 <= channels <= 32:
        raise ConfigError(f"audio_interface.channels {channels!r} outside 1..32")
    return dict(HOST_INTERFACES[kind], channels=channels)


def _load_interface(cfg, path, clocking, host=False):
    """The audio interface: its family, word length, cluster policy
    and - for the AES3 family - the serial clock the media clock
    forces. A host profile's family is a HOST_INTERFACES one, and it takes
    no role pools: their pilot and loopback sources are fabric blocks."""
    rate = clocking["sampling_rate_hz"]
    aif = _req(cfg, "audio_interface", path)
    kind = _req(aif, "kind", "audio_interface")
    if host:
        iinfo = _host_interface(aif, kind)
    elif kind not in INTERFACES:
        raise ConfigError(f"audio_interface.kind '{kind}' not in {sorted(INTERFACES)}")
    else:
        iinfo = INTERFACES[kind]
    wl = int(aif.get("word_length_bits", 24))
    if wl not in iinfo["word_bits"]:
        raise ConfigError(f"word_length_bits {wl} invalid for {kind} "
                          f"(allowed {iinfo['word_bits']})")
    cm = aif.get("cluster_mapping") or {}
    if "rule" in cm:
        raise ConfigError("cluster_mapping.rule was replaced by "
                          "cluster_mapping.policy in schema 1.1 "
                          f"(choices {CLUSTER_POLICIES})")
    policy = cm.get("policy", "cluster-per-stream-channel")
    if policy not in CLUSTER_POLICIES:
        raise ConfigError(f"cluster_mapping.policy '{policy}' not in "
                          f"{CLUSTER_POLICIES}")
    if host and policy == "role-pools":
        raise ConfigError(
            f"cluster_mapping.policy role-pools on board.target '{HOST_TARGET}'"
            f": its pilot and loopback pools are fabric sources (KL_tone_gen, "
            f"the rx -> talker LOOP bucket) a host board does not have")
    # PHYSICAL truth, per direction. Defaults to the declared interface width
    # (every existing config keeps exactly the roles it had), but a platform
    # that routes no audio pins says so HERE rather than letting the model
    # advertise a pool the fabric cannot back - see CLUSTER_ROLES.
    phys, pools, lb_lane, render_ports = _load_cluster_pools(
        aif, iinfo, kind, policy)
    names = _load_channel_names(aif, phys)
    interface = dict(
        kind=kind, channels=iinfo["channels"], word_length_bits=wl,
        cluster_policy=policy, rtl=iinfo["rtl"],
        physical_channels=phys, cluster_pools=pools,
        channel_names=names,
        cluster_fabric=dict(loopback_lane=lb_lane,
            **({"input_loopback_lane": True} if
               (aif.get("cluster_mapping", {}).get("fabric") or {}).get("input_loopback_lane")
               else {})),
    )
    # #584: carried only when declared, so a config that states no binding
    # derives exactly what it derived before
    if render_ports is not None:
        interface["cluster_render_ports"] = render_ports
    # AES3/S-PDIF: the serial clock is a HARD consequence of the media clock
    # (sampling_rate_hz x 128 UI/frame x OVERSAMPLE_P). A config whose audio
    # PLL cannot produce it would emit a KL_aes3_tx that transmits at the
    # wrong rate - refuse it here rather than on the bench.
    if iinfo["rtl"] == "serdes":
        need = rate * AES3_UI_PER_FRAME * AES3_OVERSAMPLE
        if clocking["audio_pll_hz"] % need:
            raise ConfigError(
                f"audio_interface.kind '{kind}' at {rate} Hz needs a serial "
                f"clock of {need} Hz (rate x {AES3_UI_PER_FRAME} UI/frame x "
                f"{AES3_OVERSAMPLE} oversample), which is not an integer "
                f"divide of clocking.audio_pll_hz {clocking['audio_pll_hz']}")
        interface["serial_clk_hz"] = need
        interface["serial_clk_div"] = clocking["audio_pll_hz"] // need
    return interface


def _validate_output_clock_sources(talkers: Sequence[Any], clocking: dict[str, Any]) -> None:
    """The single shipping clock domain must offer INTERNAL to every output."""
    if (talkers or clocking["crf_output"]) and "internal" not in clocking["media_clock_sources"]:
        raise ConfigError(
            "clocking.media_clock_sources: every Stream Output requires INTERNAL "
            "among its clock sources (Milan v1.2 5.3.3.6)")


def _load_streams(cfg, path, clocking):
    """The declared listener and talker streams, and the two shape
    rules that constrain the set as a whole."""
    st = _req(cfg, "streams", path)
    _validate_output_clock_sources(st.get("talkers", []), clocking)
    # the AUDIO_UNIT's current rate is the one a stream's default Base format
    # is stated at: Milan 5.3.3.3 makes the AUDIO_UNIT list the Audio Unit's
    # truth, and 5.3.3.4 makes the formats list the Stream's - a stream
    # defaulting to a rate the unit does not report would put the two at odds.
    listeners = _streams(_req(st, "listeners", "streams"), "streams.listeners",
                         "listener", clocking["sampling_rate_hz"])
    talkers = _streams(_req(st, "talkers", "streams"), "streams.talkers",
                       "talker", clocking["sampling_rate_hz"])

    # The capture crossbar currently has one image-wide static/dynamic
    # selector. A mixed set of Stream Port Outputs would therefore switch a
    # static port to the empty dynamic RAM whenever any sibling was dynamic.
    # Milan permits either mode per output, but this implementation only
    # supports a uniform output mode and must refuse an unsafe image.
    output_map_modes = {s["map_mode"] for s in talkers}
    if len(output_map_modes) > 1:
        raise ConfigError(
            "streams.talkers: mixed static/dynamic map_mode is unsupported; "
            "the capture mapping fabric selects one mode for all Stream "
            "Port Outputs, so declare every talker static or every talker "
            "dynamic")

    # Milan 7.2.3 RULE (PDF-verified): "an AAF Media Listener with two or
    # more AAF Media Inputs shall implement a CRF Media Clock Output" (per
    # supported clock domain; we model one). The builder ENFORCES it: shapes
    # with >=2 AAF listener streams must enable clocking.crf_output.
    if len(listeners) >= 2 and not clocking["crf_output"]:
        raise ConfigError(
            f"{len(listeners)} AAF listener streams require a CRF Media "
            "Clock Output (Milan v1.2 7.2.3) - set clocking.crf_output: "
            "{enabled: true} (format defaults to the Milan 7.3.2 word "
            f"{CRF_FORMAT_DEFAULT})")
    return listeners, talkers


def _load_soc(cfg, cons):
    """The SoC policy overrides, checked against the board's own
    constraints (a bare-metal profile forbids an L2)."""
    soc_raw = cfg.get("soc") or {}
    if not isinstance(soc_raw, dict):
        raise ConfigError("soc: must be a mapping")
    unknown = sorted(set(soc_raw) - set(SOC_DEFAULTS))
    if unknown:
        raise ConfigError(f"soc: unknown key(s) {unknown}")
    soc = dict(SOC_DEFAULTS, **soc_raw)
    if soc["cpu"] not in ("vexiiriscv", "naxriscv"):
        raise ConfigError(f"soc.cpu '{soc['cpu']}' unknown")
    if soc["software_profile"] != "baremetal":
        raise ConfigError(
            f"soc.software_profile '{soc['software_profile']}' is retired "
            "(#259): the product and repository are bare-metal only")
    if soc["full"] is not True:
        raise ConfigError("soc.full must be true for the product SoC")
    if int(soc["xlen"]) not in (32, 64):
        raise ConfigError("soc.xlen must be 32 or 64")
    soc["xlen"] = int(soc["xlen"])
    if soc["software_profile"] == "baremetal":
        if cons["milan_clk_hz"] != BAREMETAL_CLK_HZ:
            raise ConfigError(
                f"baremetal clock: milan_clk_hz must be {BAREMETAL_CLK_HZ} Hz "
                "(docs/integration/BAREMETAL_FIRMWARE.md build contract)")
        # bool is an int and 1.0 == 1, so either would pass the one-hart
        # check and then break the control-host inventory's hart list
        if type(soc["cpu_count"]) is not int:
            raise ConfigError(f"soc.cpu_count must be an integer, not {soc['cpu_count']!r}")
        if soc["cpu"] != "vexiiriscv" or soc["xlen"] != 32 or soc["cpu_count"] != 1:
            raise ConfigError("baremetal SoC requires VexiiRiscv RV32 and one hart")
        if cons["l2_bytes"] != 0 or soc["scala_args"]:
            raise ConfigError("baremetal SoC requires l2_bytes: 0 and no scala_args overrides")
        if cons["flashboot"] not in ("baremetal", "none"):
            raise ConfigError("baremetal SoC requires flashboot: baremetal (or none)")
    return soc


def hard_host(target: str) -> str | None:
    """The hard application processor of the board's part, None on a PL-only
    part. A part outside FPGA_PARTS is refused, never guessed."""
    part = BOARDS[target]["part"]
    if part not in FPGA_PARTS:
        raise ConfigError(
            f"board.target '{target}': part '{part}' is not in FPGA_PARTS, "
            f"so the builder cannot tell whether it is an SoC FPGA "
            f"(NFR-SCOUT-02); add the part with its hard processor or None")
    return FPGA_PARTS[part]


def soft_cores(soc: dict[str, Any]) -> list[str]:
    """Each soft-core hart the SoC elaborates."""
    return [f"{soc['cpu']} hart {n}" for n in range(soc["cpu_count"])]


def control_hosts(target: str, soc: dict[str, Any]) -> list[str]:
    """The control hosts an FPGA image carries: the hard application
    processor of an SoC FPGA part, then each soft-core hart."""
    hard = hard_host(target)
    return ([f"{hard} ({BOARDS[target]['part']})"] if hard else []) + soft_cores(soc)


def check_control_hosts(target: str, soc: dict[str, Any]) -> list[str]:
    """NFR-SCOUT-02's host inventory, returned when it holds. On an SoC FPGA
    the hard processor is the image's one control host and the image
    instantiates no soft-core CPU. Every FPGA image this builder makes
    elaborates one soft core (_load_soc), so it builds no SoC FPGA image yet:
    this check makes that a refusal rather than an image with two hosts."""
    hard, soft = hard_host(target), soft_cores(soc)
    if hard and soft:
        raise ConfigError(
            f"board.target '{target}' is an SoC FPGA whose hard {hard} is the "
            f"image's one control host; this config also elaborates {soft}, "
            f"and the image instantiates no soft-core CPU (NFR-SCOUT-02)")
    return control_hosts(target, soc)


#: control.placement (#665): who runs ADP, ACMP, AECP, MAAP and SRP.
#: all-fabric, the default when a config states none: the protocol processor
#: and KL_maap in the datapath. split, which the AX7101 configs state since the
#: flip (#665): the bare-metal control firmware through the
#: mailbox (milan_soc.py --ctrl-mailbox), the datapath built with
#: CTRL_SPLIT_P = 1. The two placements build from one tree, one recipe and one
#: config file, differing in this key alone.
CONTROL_PLACEMENTS = ("all-fabric", "split")
#: Where a split build reads its control firmware: the linked platform image,
#: under this config's builder output, repository-relative as milan_soc.py
#: resolves --ctrl-firmware.
CTRL_FIRMWARE_ELF = "ctrl_app.elf"


def _load_control(cfg):
    """The control placement: a mapping with one key, `placement`, all-fabric when absent."""
    raw = cfg.get("control") or {}
    if not isinstance(raw, dict):
        raise ConfigError("control: must be a mapping")
    unknown = sorted(set(raw) - {"placement"})
    if unknown:
        raise ConfigError(f"control: unknown key(s) {unknown}")
    placement = raw.get("placement", CONTROL_PLACEMENTS[0])
    if placement not in CONTROL_PLACEMENTS:
        raise ConfigError(f"control.placement '{placement}' is not one of {', '.join(CONTROL_PLACEMENTS)}")
    return {"placement": placement}


def ctrl_firmware_path(cfg: dict[str, Any]) -> str:
    """The repository-relative control firmware a split build of cfg reads (--ctrl-firmware)."""
    return f"sw/builder/out/{cfg['name']}/{CTRL_FIRMWARE_ELF}"


def with_placement(cfg: dict[str, Any], placement: str) -> dict[str, Any]:
    """The placement recipe (#665 S9): a loaded config at `placement`, every other key unchanged.

    A split image is built from a shipped config file as it stands: the
    recipe sets control.placement and nothing else, so the result is what
    the same file stating `control: {placement: split}` loads to (gate 23o).
    The shape, the identity and the argv's other flags are the config's.
    The ENTITY's firmware_version follows the placement, as load_config
    derives it, because VERSION's major does (#665)."""
    if placement not in CONTROL_PLACEMENTS:
        raise ConfigError(f"placement recipe '{placement}' is not one of {', '.join(CONTROL_PLACEMENTS)}")
    entity = cfg["entity"]
    entity = {**entity, "firmware_version": rtl_firmware_version(entity["firmware_rev"], placement)}
    return {**cfg, "entity": entity, "control": {"placement": placement}}


def _validate_input_loopback(interface: dict, listeners: list, talkers: list, phys: dict) -> None:
    """Refuse geometries outside the two approved independent-key topologies."""
    if interface["cluster_fabric"].get("input_loopback_lane"):
        shape_ok = ((len(listeners), len(talkers), phys["render"]) in
                    ((1, 1, 8), (8, 8, 1)))
        independent = len(listeners) == 1 or interface.get("cluster_render_ports") == "first"
        if not shape_ok or not independent or any(
                s.get("map_mode") != "dynamic" for s in listeners + talkers):
            raise ConfigError("input_loopback_lane requires the approved dynamic 1x1/8-physical "
                              "or 8x8/first-port/1-physical topology")


def _configured_cluster_layout(interface: dict, listeners: list, talkers: list,
                               phys: dict, pools: dict, policy: str) -> tuple:
    """Validate and construct both directions from the same fabric declaration."""
    _validate_input_loopback(interface, listeners, talkers, phys)

    # per-stream port layout (needed by the model-id hash and the overlay)
    return cluster_layout(
        listeners, talkers,
        ClusterRules(
            policy, interface["channels"], phys=phys, pools=pools,
            lb_backed=interface["cluster_fabric"]["loopback_lane"],
            render_ports=interface.get("cluster_render_ports", "every"),
            input_loopback=interface["cluster_fabric"].get("input_loopback_lane", False)))


def _load_fabric_features(brd, clocking, interface, srp, platform, gptp):
    """An FPGA target's board.features, and its one gPTP owner, the fabric
    plane (#259)."""
    # optional-block prunes (docs/design/AREA_BUDGET.md tier 1). Loaded last
    # because the gate cross-checks against clocking / interface / srp /
    # platform - a prune is only wrong RELATIVE to what the rest asked for.
    features = validate_features(load_features(brd.get("features")),
                                 clocking, interface, srp, platform)
    # The product's one gPTP owner is the fabric plane. A product
    # configuration cannot opt out; option-off exists only for verification,
    # driven directly through milan_soc.py by the test gates, never through
    # a tracked end-station configuration.
    if not features["fabric_gptp"]:
        raise ConfigError(
            "board.features.fabric_gptp: false is retired (#259): the "
            "product has NO PHC owner without the fabric plane, and option-off is a "
            "verification-only elaboration, not a product configuration. "
            "Select fabric_gptp: true.")
    if features["fabric_gptp"] and gptp is None:
        raise ConfigError(
            "board.features.fabric_gptp requires a gptp: section so the "
            "microcode station identity and priority cannot fall back to "
            "generator defaults")
    return features


def load_config(path: str, mii_live_switch: bool = False) -> dict[str, Any]:
    """Load + validate + normalize a YAML end-station config. Returns the
    normalized config dict; raises ConfigError on any violation. A
    board.target of HOST_TARGET loads the descriptor-only host profile
    (#983), whose config build() refuses. `mii_live_switch`: --experimental-mii-live-switch,
    the deferred GMII/MII live switch (#1058); no config key sets it, so no tracked config can arm it."""
    cfg = _load_document(path)
    ent = _req(cfg, "entity", path)
    brd = _req(cfg, "board", path)
    control = _load_control(cfg)
    entity = _load_entity(cfg, path, control["placement"])
    # The descriptor-only host profile (#983) takes its own board, gPTP and
    # interface loaders, and has no SoC, fabric blocks or render crossbar.
    # Every entity, clocking, names, stream, format, SRP, platform, layout and
    # model-id check below is the FPGA profiles' own, run unchanged. _req
    # reads the target as _load_board does: a list or string board refuses.
    host = _req(brd, "target", "board") == HOST_TARGET
    target, cons = _load_host_board(cfg, path, control) if host else _load_board(cfg, path)
    clocking = _load_clocking(cfg, path)
    gptp = _load_host_gptp(cfg) if host else _load_gptp(cfg)
    names = _load_names(cfg, clocking)
    interface = _load_interface(cfg, path, clocking, host)
    policy = interface["cluster_policy"]
    phys, pools = interface["physical_channels"], interface["cluster_pools"]
    listeners, talkers = _load_streams(cfg, path, clocking)
    soc = None if host else _load_soc(cfg, cons)
    if not host:
        check_control_hosts(target, soc)

    # the framer's emitted width, for the TSpec derivation (802.1Q
    # 35.2.2.8.4 a): the frame the talker WILL PRODUCE). Computed on a shim
    # carrying exactly the keys framer_wire_channels consumes. No fabric
    # supply caps a host board's framer: every talker row takes the widest
    # format any talker advertises, not its current one, since one fixed
    # TSpec per source covers each format SET_STREAM_FORMAT can move an idle
    # output to (802.1Q-2018 35.2.2.8; ENDSTATION_BUILDER.md section 6).
    if host:
        wire_ch = framer_declared_channels(dict(talkers=talkers))
    else:
        wire_ch = framer_wire_channels(dict(talkers=talkers, interface=interface,
                                            board_target=target))
    srp = load_srp(cfg.get("srp"),
                   SrpShape(listeners, talkers, clocking, cons,
                            dict(link_mbps=cons["link_mbps"]) if host else BOARDS[target],
                            wire_channels=wire_ch))
    platform = load_platform(cfg.get("platform"))
    features = {} if host else _load_fabric_features(brd, clocking, interface, srp, platform, gptp)

    out = dict(
        source=_repo_relative(Path(path)),
        name=Path(path).stem,
        entity=entity, board_target=target, constraints=cons,
        clocking=clocking, interface=interface,
        listeners=listeners, talkers=talkers, soc=soc, srp=srp,
        platform=platform, features=features, gptp=gptp, names=names,
        control=control,
        # protocol-processor model lint waivers, passed through to the packed
        # document unread; the packer validates and reports them
        model_lint_waivers=list(cfg.get("model_lint_waivers") or []),
        mii_live_switch=bool(mii_live_switch),
    )
    if not host:
        validate_render_lane(out)
        if gptp is not None:
            mii_latency_pair(out)   # #1032: a switching MAC states its 100 Mb/s pair, another none

    # Per-stream layout is shared by model identity and descriptor generation.
    out["ports_in"], out["ports_out"] = _configured_cluster_layout(
        interface, listeners, talkers, phys, pools, policy)

    # entity_model_id resolution: pin > hash-derived > literal. The vendor OUI
    # or OUI-36 (schema 1.2) prefixes the hash; a pin or a literal is a whole
    # EUI-64 and wins, so a DECLARED prefix it contradicts is refused, not
    # ignored.
    shape = model_shape(out)
    oui, oui_bits = _vendor_oui(ent)
    hashed = derive_model_id(shape, oui, oui_bits)
    raw = _req(ent, "entity_model_id", "entity")
    pin = ent.get("model_id_pin")
    # A pin chooses the emitted identity, but cannot hide an invalid literal.
    literal = None if raw == "hash-derived" else _model_id(raw, "entity.entity_model_id")
    if "model_id_pin" in ent:
        mid, src = _model_id(pin, "entity.model_id_pin"), "pin"
    elif raw == "hash-derived":
        mid, src = _model_id(f"0x{hashed:016X}", "entity.entity_model_id"), "hash"
    else:
        mid, src = literal, "literal"
    if src != "hash" and "vendor_oui" in ent \
            and (mid >> (64 - oui_bits)) != oui:
        width = oui_bits // 4
        raise ConfigError(
            f"entity.vendor_oui 0x{oui:0{width}X} contradicts the {src} "
            f"entity_model_id 0x{mid:016X} (prefix "
            f"0x{mid >> (64 - oui_bits):0{width}X}): that id wins, so the "
            f"declared OUI would reach no descriptor")
    entity["entity_model_id"] = f"0x{mid:016X}"
    out["model_id"] = dict(value=f"0x{mid:016X}", source=src,
                           hash=f"0x{hashed:016X}")
    return out


# ----------------------------------------------------- RTL capability marks --
def _marks_streams(cfg):
    """How many AAF streams each direction declares, and the CRF pair."""
    marks = []
    n_l, n_t = len(cfg["listeners"]), len(cfg["talkers"])
    if n_l > RTL_TODAY["max_aaf_listeners"]:
        marks.append((f"{n_l} AAF listener streams",
                      "planned (item 5 - NxN AAF streams)",
                      f"RTL today: {RTL_TODAY['max_aaf_listeners']} AAF listener "
                      f"+ CRF sink; needs per-stream ACMP/MAAP/monitor contexts"))
    else:
        marks.append((f"{n_l} AAF listener stream(s)", "supported", ""))
    if n_t > RTL_TODAY["max_talkers"]:
        marks.append((f"{n_t} AAF talker streams",
                      "planned (item 5 - NxN AAF streams)",
                      f"RTL today: {RTL_TODAY['max_talkers']} talker"))
    else:
        marks.append((f"{n_t} AAF talker stream(s)", "supported", ""))
    if cfg["clocking"]["crf_sink"]:
        marks.append(("CRF media-clock sink", "supported", "KL_crf_rx"))
    if cfg["clocking"]["crf_output"]:
        marks.append(("CRF media-clock output (Milan 7.2.3)",
                      "planned (item 5 - NxN AAF streams)",
                      "model half DONE (CRF STREAM_OUTPUT advertised); the "
                      "fabric talker KL_crf_tx exists (CSR 0x750-0x764, "
                      "silicon-proven 500 PDU/s) - missing = S50 provisioning "
                      "+ ACMP talker context for the CRF stream (rides with "
                      "the item-5 NxN integration)"))
    return marks


def _marks_interface(cfg):
    """The audio interface: is its ser/des real, driven, and integrated."""
    marks = []
    kind = cfg["interface"]["kind"]
    if interface_is_placeholder(cfg):
        marks.append((f"audio interface {kind}",
                      "planned (item 4 subtask - TDM header + SoC wiring)",
                      "PLACEHOLDER: the ser/des RTL (KL_tdm_capture) exists and "
                      "is TB-proven, but NOTHING DRIVES IT - sw/litex/milan_soc.py "
                      "ties i_tdm_bclk_i / i_tdm_fsync_i / i_tdm_data_i to 0 on "
                      "every SoC and no platform provides TDM pads, so fsync "
                      "never toggles and the front-end yields no pairs. The "
                      "declaration is KEPT (it states what the product will be) "
                      "but --audio-interface is NOT emitted, so the build "
                      "elaborates the I2S front-end the board actually has "
                      "instead of a TDM front-end on a dead bus whose talkers "
                      "would emit no frame at all. Wire the header and this "
                      "becomes 'supported' with no config change."))
    elif kind in RTL_TODAY["interfaces"]:
        marks.append((f"audio interface {kind}", "supported",
                      "KL_i2s_playback / aaf_talker_i2s" if kind == "i2s_philips"
                      else ("KL_tdm_capture_master (the fabric MASTERS the bus: "
                            "it generates bclk/fsync off its own MMCM output at "
                            "2 x SLOTS x 32 x 48 kHz, so nothing external has to "
                            "drive it) -> KL_aaf_packetizer multi-channel "
                            "payload (milan_soc.py --audio-interface "
                            "--audio-interface-master)"
                            if tdm_bus_master() else
                            "KL_tdm_capture -> KL_aaf_packetizer multi-channel "
                            "payload (milan_soc.py --audio-interface)")))
    else:
        ip = emit_interface_params(cfg)
        marks.append((f"audio interface {kind} biphase-mark ser/des",
                      "supported",
                      f"{AES3_RX_MODULE} + {AES3_TX_MODULE}: recovered symbol "
                      f"clock, X/Y/Z subframe+block framing, P-parity and "
                      f"channel status, honest lock/error census "
                      f"(CONSUMER_P={ip['params']['CONSUMER_P']}, "
                      f"WORD_BITS_P={ip['params']['WORD_BITS_P']}, serial "
                      f"clock {ip['serial_clk_hz']} Hz); suite "
                      f"{ip['testbench']}"))
        marks.append((f"audio interface {kind} datapath integration",
                      "planned (item 4 subtask - AES3/S-PDIF SoC plumbing)",
                      "the ser/des RTL is landed and TB-proven; MISSING = the "
                      "milan_datapath front-end generate for the AES3 family "
                      "and the milan_soc.py --audio-interface value that "
                      "selects it (the tdm kinds' path, reused)"))
    marks += _marks_word_length(cfg)
    return marks


def _marks_word_length(cfg):
    """Where audio_interface.word_length_bits is elaborated, per family (#399).

    The AES3 family's mark above already names its `WORD_BITS_P`. For the TDM
    and I2S families the key declares VALID bits, the slot is
    `tdm_slot_bits()` wide, and the front-ends take the top
    AUDIO_SAMPLE_BITS of it - so a declaration at or below that width is
    carried bit-exact and one above it is TRUNCATED. Both are stated; neither
    is dropped."""
    kind = cfg["interface"]["kind"]
    if INTERFACES[kind]["rtl"] == "serdes":
        return []
    wl = cfg["interface"]["word_length_bits"]
    slot = tdm_slot_bits(cfg) or TDM_SLOT_BITS
    where = (f"the slot width reaches milan_datapath AUDIO_IF_WORD_BITS_P "
             f"(--audio-word-bits, withheld at the {slot} default) and from "
             f"there the KL_tdm_capture[_master] WORD_BITS_P"
             if audio_if_slots(cfg) else
             "the I2S front-end frames 32-bclk half-frames off the fixed "
             "audio clock and no argv flag carries a width")
    if wl <= AUDIO_SAMPLE_BITS:
        return [(f"audio_interface.word_length_bits {wl}-in-{slot}",
                 "supported",
                 f"{wl} valid bits MSB-aligned in a {slot}-bclk slot: "
                 f"{where}, and the front-end takes the top "
                 f"{AUDIO_SAMPLE_BITS} bits of the slot onto a "
                 f"{AUDIO_SAMPLE_BITS}-bit pair bus, which carries "
                 f"{wl} MSB-aligned valid bits without loss")]
    return [(f"audio_interface.word_length_bits {wl}-in-{slot}",
             "planned (item 4 subtask - TDM header + SoC wiring)",
             f"{wl} valid bits do not fit the fabric's "
             f"{AUDIO_SAMPLE_BITS}-bit sample: {where}, but the pair bus "
             f"between the front-end and KL_aaf_packetizer is "
             f"{AUDIO_SAMPLE_BITS} bits wide, so the low "
             f"{wl - AUDIO_SAMPLE_BITS} bit(s) of every sample are dropped "
             f"and the AAF PCM32 payload carries "
             f"{AUDIO_SAMPLE_BITS} significant bits")]


def _marks_cluster_pools(cfg):
    """The D8 role pools: the MODEL half is emitted here; each pool that has
    no fabric source behind it is marked, never silently advertised."""
    marks = []
    if cfg["interface"]["cluster_policy"] == "role-pools":
        pools = cfg["interface"]["cluster_pools"]
        ph = cfg["interface"]["physical_channels"]
        n_cl = (sum(p["clusters"] for p in cfg["ports_in"])
                + sum(p["clusters"] for p in cfg["ports_out"]))
        marks.append((f"D8 role-named cluster pools ({n_cl} AUDIO_CLUSTERs)",
                      "supported",
                      f"physical {ph['capture']} cap / {ph['render']} rend "
                      f"(audio_interface.physical_channels), pilot "
                      f"{'1' if pools.get('pilot') else '0'}/talker port, "
                      f"loopback {pools.get('loopback', 0)}/talker port; "
                      "port-relative AUDIO_MAP offsets per 1722.1 7.2.19"))
        if pools.get("pilot"):
            marks.append(("D8 Pilot cluster fan-out",
                          "planned (item 8 - D7 target-keyed dynamic maps)",
                          "the pilot SOURCE exists (KL_tone_gen, "
                          "KL_chan_map_capture src=4 TONE) and one talker "
                          "channel can select it today; fanning ONE pilot "
                          "cluster onto MANY stream channels is what the "
                          "cluster-keyed dynamic-map store forbids - D7 "
                          "flips the key to the target stream channel"))
        if pools.get("loopback"):
            lane = cfg["interface"]["cluster_fabric"]["loopback_lane"]
            marks.append((f"D8 stream-loopback lane "
                          f"({pools['loopback']} clusters/talker port)",
                          "supported" if lane else
                          "declared, fabric lever OFF (task #65)",
                          ("BOTH halves land. MODEL: the clusters exist and "
                           "are named for the rx {stream, channel} they "
                           "offer. FABRIC: milan_soc --loopback-lane sets "
                           "milan_datapath LOOPBACK_P, wiring "
                           "KL_chan_map_capture's src[6:4] = 5 SRC_LOOP "
                           "bucket to the depacketizer payload clone, so a "
                           "talker slot naming a loopback cluster carries "
                           "that received channel pair"
                           if lane else
                           "the clusters exist and are NAMED for the rx "
                           "{stream, channel} they would offer, but this "
                           "build does not elaborate the lane "
                           "(cluster_mapping.fabric.loopback_lane false -> "
                           "no --loopback-lane -> LOOPBACK_P 0), so the "
                           "bucket is tied off and a loopback cluster reads "
                           "as silence. The RTL and its TB are DONE; the "
                           "blocker is area - driving the bucket measured "
                           "+2303 LUT / +1542 FF OOC at 8x8 (32 pair holds "
                           "x 48 b that cannot be LUTRAM). The power-on map "
                           "therefore does NOT point here: primary_segment "
                           "drops the pool. The clusters remain published and "
                           "protocol-mappable, while their CMAP fabric-enable "
                           "marker stays clear") +
                          ". A mapped-but-never-fed slot is DISTINGUISHABLE "
                          "from a quiet one either way: CHMAP_LOOP 0x914 "
                          "[18] LOOP_SUSPECT = mapped & ~fed, so silence "
                          "here is never a lying zero"))
    return marks


def _marks_media_clock(cfg):
    """Whether today's render path can run at the declared sampling rate, at
    EVERY rate the AUDIO_UNIT advertises, and off the declared audio PLL."""
    marks = []
    clk = cfg["clocking"]
    rate = clk["sampling_rate_hz"]
    master = bool(audio_if_slots(cfg)) and tdm_bus_master()
    if rate in RTL_TODAY["sampling_rates"]:
        marks.append((f"{rate} Hz media clock", "supported",
                      "clocking.sampling_rate_hz -> --audio-fs-hz -> "
                      "milan_datapath AUDIO_IF_FS_HZ_P and the bclk it fixes "
                      "(AUDIO_IF_CLK_HZ_P = 2 x SLOTS x slot bits x fs, the "
                      "same number _CRG gives the TDM master's MMCM output); "
                      "withheld at the 48000 default, which is the value "
                      "elaborated here" if master else
                      "the I2S front-end divides it out of the fixed "
                      "24.576 MHz audio clock (/2 /8 /512); no argv flag "
                      "carries it because there is no other rate to reach"))
    else:
        marks.append((f"{rate} Hz media clock",
                      "planned (item 6 - MMCM-DRP media-clock servo)",
                      "render path is 48k-only today" if master else
                      "render path is 48k-only today, and on this shape the "
                      "rate reaches NO argv flag at all: --audio-fs-hz needs "
                      "a TDM bus master, and every other front-end divides "
                      "48 kHz out of the fixed 24.576 MHz audio clock"))
    # #399 acceptance 3: EVERY rate the AUDIO_UNIT advertises as a
    # SET_SAMPLING_RATE target is a rate a controller may ask for, so each one
    # the render path cannot run gets its OWN mark. Marking only the current
    # rate published two promises and checked one.
    for extra in clk["audio_unit_rates_hz"]:
        if extra == rate or extra in RTL_TODAY["sampling_rates"]:
            continue
        marks.append((f"{extra} Hz AUDIO_UNIT sampling rate "
                      f"(clocking.audio_unit_rates_hz)",
                      "planned (item 6 - MMCM-DRP media-clock servo)",
                      "advertised as a SET_SAMPLING_RATE target (1722.1 "
                      "7.2.3) that the render path cannot run: the audio "
                      "clock is the fixed 24.576 MHz two-stage plan and "
                      "nothing re-rates it at runtime, so a controller "
                      "setting this rate would move the AUDIO_UNIT's "
                      "current_sampling_rate over a fabric still framing at "
                      f"{rate} Hz"))
    # #399: clocking.audio_pll_hz names the audio clock but does not DRIVE it.
    # Carried explicitly rather than dropped, so the plan states where the key
    # is elaborated and where it is not.
    marks.append((f"{clk['audio_pll_hz']} Hz audio clock "
                  f"(clocking.audio_pll_hz)",
                  "planned (item 6 - MMCM-DRP media-clock servo)",
                  "the AES3/S-PDIF serial-clock REFERENCE (the family's "
                  "serial clock must be an integer divide of it, refused "
                  "here otherwise) and nothing else: _CRG builds the audio "
                  "clock from a fixed two-stage integer chain - 24.576 MHz "
                  "by contract for KL_i2s_playback and "
                  "KL_mmcm_drp_servo - so no argv flag carries this key and "
                  "re-rating the plan is item 6. What the key can no longer "
                  "do is disagree: a value other than the rate this fabric "
                  "produces is a ConfigError (_load_clocking)"))
    return marks


def _marks_srp(cfg):
    """lwSRP attribute-context capacity and the per-stream TSpec posture."""
    marks = []
    # lwSRP attribute-context capacity. milan_datapath ties N_CTX_P to
    # N_STREAMS = max(L, T), but the 0x800 window row map needs L+T-1 rows
    # (listener k -> row k, talker t -> row (L-1)+t). Every NxN shape beyond
    # 1x1 therefore has more declarations than rows: talker gate bits and
    # listener rows collide. Surfaced here, not hidden.
    srp = cfg["srp"]
    if srp["ctx_rows_required"] > srp["ctx_rows_available"]:
        marks.append((f"{srp['ctx_rows_required']} lwSRP attribute rows "
                      f"(L+T-1) in {srp['ctx_rows_available']} contexts",
                      "planned (item 5 - NxN AAF streams)",
                      "KL_lwsrp_top N_CTX_P = milan_datapath N_STREAMS = "
                      "max(L,T), but the 0x800 window row map (listener k -> "
                      "row k, talker t -> row (L-1)+t) needs L+T-1; the "
                      "surplus listener declarations have no context row "
                      "until N_CTX_P is decoupled from N_STREAMS"))
    else:
        marks.append((f"{srp['ctx_rows_required']} lwSRP attribute row(s) in "
                      f"{srp['ctx_rows_available']} context(s)", "supported",
                      "KL_lwsrp_top ctx table"))
    # per-stream TSpec: CLOSED 2026-07-26. milan_datapath derives a talker
    # row's MaxFrameSize from that row's own TCTX w0 chans field, under the
    # same clamp KL_aaf_packetizer frames with, so the reservation and the
    # wire cannot disagree. MaxIntervalFrames stays shared on purpose - it is
    # an SR-class property, one value per config.
    if srp["tspec_policy"] == "derived" and \
            len({r["max_frame_bytes"] for r in srp["rows"]
                 if r["direction"] == "talker"}) > 1:
        marks.append(("per-stream TSpec (heterogeneous MaxFrameSize)",
                      "supported",
                      "each talker row derives 24 + 24*C from its own TCTX w0 "
                      "chans under the packetizer clamp; row 0 keeps "
                      "LWSRP_TSPEC verbatim (no-regression axiom)"))
    return marks


def _marks_render_width(cfg):
    """Listener formats wider than the physical render interface.

    The comparison is against the LANE this build renders through (issue
    #447), not against a fixed stereo count: an eight-slot TDM render lane
    backs eight physical channels, and reporting the DAC lane's two would
    describe a shape this build does not have."""
    marks = []
    kind = cfg["interface"]["kind"]
    max_ch = max(s["channels"] for s in cfg["listeners"])
    lane_w = render_lane_width(cfg) or RTL_TODAY["render_channels"]
    if max_ch > lane_w and kind in RTL_TODAY["interfaces"]:
        marks.append((f"{max_ch}ch listener formats on a "
                      f"{cfg['interface']['channels']}ch physical interface",
                      "supported",
                      "wire-truth 1-to-1 rule: physical channels bind in "
                      "order, extra stream channels render as virtual"))
    return marks


def rtl_capability_marks(cfg: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(element, status, note) per config element; status is 'supported' or a
    'planned (...)' marker - NEVER an error (the builder validates NxN shapes,
    the RTL catches up in items 5/4-audio)."""
    return (_marks_streams(cfg) + _marks_interface(cfg)
            + _marks_cluster_pools(cfg) + _marks_media_clock(cfg)
            + _marks_srp(cfg) + _marks_render_width(cfg))


# ------------------------------------------------------------ soc_params ----
def _freq(hz):
    """Render a frequency the way the build scripts write it (83.333e6)."""
    return f"{hz / 1e6:g}e6"


def emit_board_opts(cfg: dict[str, Any]) -> list[str]:
    """The board-specific design-flag prefix of the argv = EXACTLY the OPTS
    string sw/litex/sweep.sh keeps per board (test-gated byte match)."""
    c, binfo = cfg["constraints"], BOARDS[cfg["board_target"]]
    opts = ["--board", cfg["board_target"]]
    if c["sys_clk_hz"] != binfo["sys_clk_hz_default"]:
        opts += ["--sys-clk-freq", _freq(c["sys_clk_hz"])]
    opts += ["--milan-clk-freq", _freq(c["milan_clk_hz"])]
    if c["gtx_tx_invert"]:
        opts += ["--gtx-tx-invert"]
    if c["floorplan"]:
        opts += ["--floorplan"]
    if c["eth_port"]:
        opts += ["--eth-port", c["eth_port"]]
    # AREA levers, board-level because fit is a board property: every
    # docs/design/AREA_BUDGET.md tier-1 block emits its --no-* flag HERE, in
    # OPTIONAL_BLOCKS order, ONLY when pruned - so a config that says nothing
    # produces the same bytes it always did (the default-present discipline).
    # block_present() reads the one board.features declaration. These flags
    # MUST live in the board opts, not only in the full soc argv: sweep.sh
    # builds from this fragment, and a prune that reaches the build plan but
    # not the fragment produces an UNPRUNED bitstream that the plan swears is
    # pruned (found 2026-07-28, the DRC UTLZ-1 round: the i2s_playback /
    # latency_taps prunes were invisible to the relaunched sweep).
    for name, (flag, _param, _why) in OPTIONAL_BLOCKS.items():
        if not block_present(cfg, name):
            opts += [flag]
    return opts


def emit_design_opts(cfg: dict[str, Any]) -> list[str]:
    """emit_board_opts + every remaining BITSTREAM-SHAPING flag: this is the
    string a sweep must carry, and the ONLY correct content for
    configs/generated/sweep_opts_<board>.sh.

    Found 2026-07-28, the second member of the check_sweep_shape header's
    class in one day: the fragment carried only board opts, so `sweep.sh
    ax7101` built the 8x8 with the DEFAULT I2S front-end and 2-channel wire
    while the config, the build plan and the tracked AEM ROM all said
    tdm32 + 8-channel (W3 zero-fill shape). check_sweep_shape passed - it
    compared only ns/rxq/l2/lpf - so three Vivado seeds fitted the WRONG,
    SMALLER datapath. The flags live in ONE place now (emit_soc_argv builds
    on this) and the gate compares all of them."""
    c = cfg["constraints"]
    argv = list(emit_board_opts(cfg))
    n_streams = max(len(cfg["listeners"]), len(cfg["talkers"]))
    # State even the one-stream shape explicitly: relying on milan_soc.py's
    # parser default would create a second, implicit shape declaration.
    argv += ["--num-streams", str(n_streams)]
    # item-4 audio-interface family: the tdm kinds select the KL_tdm_capture
    # front-end generate (milan_datapath AUDIO_IF_SLOTS_P). Emitted only for
    # non-default kinds so the shipping i2s argv stays byte-identical;
    # aes3/spdif have no ser/des RTL yet (planned mark) and emit nothing.
    # A PLACEHOLDER interface is not emitted (USER 2026-07-27: "the tdm can
    # be a placeholder") - see interface_is_placeholder().
    kind = cfg["interface"]["kind"]
    if kind in ("tdm8", "tdm16", "tdm32") and not interface_is_placeholder(cfg):
        argv += ["--audio-interface", kind]
        if tdm_bus_master():
            argv += ["--audio-interface-master"]
            # #399: the declared media clock and TDM slot width. Only a bus
            # MASTER generates a frame, so only it has either to set - every
            # other build runs the fixed 24.576 MHz audio clock and milan_soc
            # REFUSES the flags there. Emitted only when the declaration is
            # OFF the SoC's own default (read from milan_soc.py, never
            # restated), so a config that declares the shipping shape keeps a
            # byte-identical argv, fragment and top .v, exactly like
            # --sys-clk-freq off the board default.
            fs_hz = cfg["clocking"]["sampling_rate_hz"]
            if fs_hz != soc_audio_const("AUDIO_IF_FS_HZ_DEFAULT", 48000):
                argv += ["--audio-fs-hz", str(fs_hz)]
            slot_bits = tdm_slot_bits(cfg)
            if slot_bits != soc_audio_const("AUDIO_IF_WORD_BITS_DEFAULT", 32):
                argv += ["--audio-word-bits", str(slot_bits)]
        # issue #447: the RENDER half. Emitted only when this build's render
        # lane IS the TDM bus and the board routes the header the serializer
        # drives, so the advertised physical input cluster count and the
        # elaborated serializer width come from the ONE
        # audio_interface.physical_channels.render fact. Withheld otherwise, so
        # every shape that renders through the DAC lane (or renders nowhere)
        # keeps a byte-identical argv and a byte-identical top .v.
        rslots = render_slots(cfg)
        if rslots:
            argv += ["--audio-interface-render", str(rslots)]
    # item-00 wire channel constant: milan_datapath TALKER_WIRE_CHANS_P,
    # emitted only above the default (the same byte-identity discipline).
    wire_chans = framer_wire_channels(cfg)
    if wire_chans != WIRE_CHANS_MIN:
        argv += ["--talker-wire-chans", str(wire_chans)]
    # NO --cbs-queues-mask. The 2026-07-28 area lever (a credit_based_shaper
    # instance per SR-class queue, class A only since USER 2026-07-31) is
    # gone with its object: milan_datapath no longer instantiates the 802.1Q
    # classifier/queue/CBS chain, because the retired transmit path that was its only
    # source left with #259 and every product source joins the trunk after
    # it. srp.class_queue still names the class-A queue for the SRP engine and
    # the retained LWSRP_CTRL[4:2] scratch field; num_queues still pins the
    # CSR 0x400 geometry against ethernet_packet_pkg::NUMBER_OF_QUEUES.
    # task #65: the rx -> talker LOOP bucket. Emitted ONLY when declared, so
    # every config that predates the key produces a byte-identical argv. This
    # is the SAME declaration primary_segment reads, which is the whole point:
    # the flag that builds the lane and the map that points at it come from
    # one fact, so an AEM can never advertise a lane the bitstream lacks.
    if cfg["interface"].get("cluster_fabric", {}).get("loopback_lane"):
        argv += ["--loopback-lane"]
    if cfg["interface"].get("cluster_fabric", {}).get("input_loopback_lane"):
        argv += ["--input-loopback-lane"]
    # fabric_gptp false never survives load_config (#259), so the emitted
    # owner flag is unconditionally the fabric plane.
    argv += ["--fabric-gptp"]
    # issue #358: the board's timestamp latency corrections. The CONFIG must
    # state both keys for every board (load_config refuses a missing one, so
    # an unmeasured board is visible), but the ARGV carries only a non-zero
    # one: the RTL default is 0 and milan_soc.py emits the parameter only
    # when it is passed, so a board that applies no correction keeps a
    # byte-identical argv, sweep fragment and generated top .v - the same
    # default-absent discipline --audio-fs-hz and the prune flags follow.
    for flag, key in (("--gptp-ingress-lat-ns", "ingress_latency_ns"),
                      ("--gptp-egress-lat-ns", "egress_latency_ns")):
        if cfg["gptp"][key]:
            argv += [flag, str(cfg["gptp"][key])]
    # #1032: the 100 Mb/s pair, on a MAC that switches to MII: the deferred live switch, built only on the builder's
    # explicit flag (#1058)
    if cfg.get("mii_live_switch"):
        argv += ["--experimental-mii-live-switch"]
    pair = mii_latency_pair(cfg)
    for flag, param in (("--gptp-ingress-lat-mii-ns", "GPTP_INGRESS_LAT_MII_NS_P"),
                        ("--gptp-egress-lat-mii-ns", "GPTP_EGRESS_LAT_MII_NS_P")):
        if pair.get(param):
            argv += [flag, str(pair[param])]
    return argv


#: the only syntax reboot_mac_statement evaluates out of the SoC
_REBOOT_MAC_NODES = (ast.Module, ast.Assign, ast.FunctionDef, ast.arguments,
                     ast.arg, ast.Return, ast.Expr, ast.Constant, ast.Name,
                     ast.Load, ast.Store, ast.BinOp, ast.Add, ast.Mult,
                     ast.FloorDiv, ast.IfExp, ast.Dict)
#: the MilanMAC definitions an AECP REBOOT's egress bound is derived from
#: (#787): the depths its transmit FIFOs are built with, the framing octets,
#: its stream width and each board's PHY model with its slowest line rate
REBOOT_MAC_NAMES = ("_AXIS_CDC_DEPTH", "_MAC_TX_SF_PAYLOAD_DEPTH",
                    "_MAC_TX_SF_PARAM_DEPTH", "_MAC_CORE_TX_CDC_DEPTH",
                    "_MAC_CORE_TX_STAGE_BEATS", "_ETH_FRAME_OVERHEAD_OCTETS",
                    "_ETH_MAX_FRAME_LINE_OCTETS", "_MAC_DATA_WIDTH",
                    "_BOARD_PHY_MODEL", "_BOARD_MII_LIVE_SWITCH_PHY_MODEL",
                    "_PHY_MODEL_MIN_MBPS", "_PHY_MODEL_LAUNCH")


def reboot_mac_statement(cfg: dict[str, Any],
                         soc_text: str | None = None) -> dict[str, int]:
    """The parameters by which MilanMAC states its transmit side to
    milan_datapath (#787, #829), EVALUATED out of sw/litex/milan_soc.py.

    The SoC computes them from the depths its FIFOs are built with, through
    `_mac_tx_egress_octets`, so an AECP REBOOT's egress bound cannot drift
    from the build. The builder states the same values for gate 23m and the
    publication census, and a second copy of that arithmetic here would be
    the drift it exists to prevent. So the definitions are taken out of the
    SoC's own text: the module-level names in REBOOT_MAC_NAMES and the
    function, which are plain arithmetic and literals and import nothing.
    Only a build that elaborates the MAC (`--full`) binds them."""
    if not cfg["soc"]["full"]:
        return {}
    found = _soc_mac_definitions(soc_text)
    phy = _board_phy_model(found, cfg)
    crossed = bool(cfg["constraints"]["milan_clk_hz"])
    return {"REBOOT_MAC_TX_OCTETS_P": found["_mac_tx_egress_octets"](
                found["_MAC_DATA_WIDTH"] // 8, crossed),
            "REBOOT_MAC_MIN_MBPS_P": found["_PHY_MODEL_MIN_MBPS"][phy],
            **found["_PHY_MODEL_LAUNCH"][phy]}


def _soc_mac_definitions(soc_text: str | None = None) -> dict[str, Any]:
    """REBOOT_MAC_NAMES and `_mac_tx_egress_octets`, evaluated out of sw/litex/milan_soc.py (reboot_mac_statement)."""
    tree = ast.parse(soc_text if soc_text is not None else SOC_PY.read_text())
    keep = [node for node in tree.body
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id in REBOOT_MAC_NAMES)
            or (isinstance(node, ast.FunctionDef)
                and node.name == "_mac_tx_egress_octets")]
    module = ast.Module(body=keep, type_ignores=[])
    #: THE GUARD: the file is first-party, and still only literals, names,
    #: integer arithmetic and a conditional are evaluated, with no builtins
    for node in ast.walk(module):
        if not isinstance(node, _REBOOT_MAC_NODES):
            raise ConfigError(f"sw/litex/milan_soc.py line {getattr(node, 'lineno', '?')}: "
                              f"the REBOOT egress statement (#787) holds "
                              f"{type(node).__name__}, which is not plain arithmetic")
    found: dict[str, Any] = {"__builtins__": {}}
    exec(compile(module, str(SOC_PY), "exec"), found)
    missing = [name for name in (*REBOOT_MAC_NAMES, "_mac_tx_egress_octets")
               if name not in found]
    if missing:
        raise ConfigError("sw/litex/milan_soc.py no longer defines "
                          + ", ".join(missing) + " at module level: the REBOOT "
                          "egress statement (#787) cannot be evaluated")
    return found


def _board_phy_model(found: dict[str, Any], cfg: dict[str, Any]) -> str:
    """The PHY model `cfg` builds, out of milan_soc.py's evaluated maps, as its _board_phy_model chooses: the board's
    shipping model, or the deferred GMII/MII live switch (#1058) on the builder's explicit flag."""
    board = cfg["board_target"]
    if not cfg.get("mii_live_switch"):
        return found["_BOARD_PHY_MODEL"][board]
    if board not in found["_BOARD_MII_LIVE_SWITCH_PHY_MODEL"]:
        raise ConfigError(f"--experimental-mii-live-switch: the {board} has no GMII/MII live-switch PHY model")
    return found["_BOARD_MII_LIVE_SWITCH_PHY_MODEL"][board]


def mii_latency_pair(cfg: dict[str, Any]) -> dict[str, int]:
    """THE 100 Mb/s PAIR (#1032): the datapath parameters by which the gPTP plane corrects its timestamps while the
    MAC runs MII, from the config's two keys, or none on a MAC that runs at 1000 Mb/s alone.

    Only the deferred live switch (#1058, milan_soc.py's gmii_mii, GPTP_MII_SWITCH_P) runs MII on a
    board with a GMII bus, and only a build with --experimental-mii-live-switch builds it. Such a build must state
    both keys: the plane applies the pair to every timestamp at 100 Mb/s, and a default zero would look like a
    measured one (#358's rule). A shipping build of the same board binds none, the keys kept for that switch; a
    board that has no such switch is refused either key: nothing would ever apply it."""
    # judged on the board's MAC whatever this build elaborates: the pair belongs to the MAC, so a config that does
    # not build it (no --full) must still state it, and a board whose MAC never switches must still be refused it
    full = {**cfg, "soc": {**cfg["soc"], "full": True}}
    switching = bool(reboot_mac_statement(full).get("GPTP_MII_SWITCH_P", 0))
    found = _soc_mac_definitions()
    live = found["_BOARD_MII_LIVE_SWITCH_PHY_MODEL"].get(cfg["board_target"])
    capable = switching or bool(live and found["_PHY_MODEL_LAUNCH"][live].get("GPTP_MII_SWITCH_P"))
    stated = [k for k in GPTP_LATENCY_100M_KEYS if k in (cfg.get("gptp") or {})]
    if switching and len(stated) != len(GPTP_LATENCY_100M_KEYS):
        missing = [k for k in GPTP_LATENCY_100M_KEYS if k not in stated]
        raise ConfigError(f"gptp.{' and gptp.'.join(missing)} required: the {cfg['board_target']} MAC runs MII at "
                          f"100 Mb/s (milan_soc.py's gmii_mii PHY model), where the gPTP plane applies the 100 Mb/s "
                          f"latency pair to every timestamp, and a default zero would look like a measured one")
    if not capable and stated:
        raise ConfigError(f"gptp.{' and gptp.'.join(stated)} stated for the {cfg['board_target']}, whose MAC does "
                          f"not switch to MII: nothing applies a 100 Mb/s pair there")
    if not switching:
        return {}
    return {"GPTP_INGRESS_LAT_MII_NS_P": int(cfg["gptp"]["ingress_latency_100m_ns"]),
            "GPTP_EGRESS_LAT_MII_NS_P": int(cfg["gptp"]["egress_latency_100m_ns"])}


def datapath_params(cfg: dict[str, Any]) -> dict[str, int]:
    """The integer parameters this config's build binds on milan_datapath,
    by the names the module declares them under.

    The same values sw/litex/milan_soc.py's add_milan_datapath hands
    Instance("milan_datapath") for emit_soc_argv(cfg), each taken from the
    fact emit_design_opts emits its flag from; test_builder gate 23m runs the
    SoC on every config and requires the two to be equal. The SoC's three
    text parameters, the ROM image paths, are not here: only the processor
    and gPTP wrappers read them. sw/mailbox/publication_census.py elaborates
    the datapath of every config at exactly these values (#665)."""
    plat, slots = cfg["platform"], audio_if_slots(cfg)
    out = {"MILAN_CLK_FREQ_HZ": int(cfg["constraints"]["milan_clk_hz"]),
           "N_STREAMS": max(len(cfg["listeners"]), len(cfg["talkers"])),
           "AUDIO_IF_SLOTS_P": slots,
           "GPTP_PLANE_EN_P": 1}                  # --fabric-gptp, always
    for param, key in (("GPTP_INGRESS_LAT_NS_P", "ingress_latency_ns"),
                       ("GPTP_EGRESS_LAT_NS_P", "egress_latency_ns")):
        if cfg["gptp"][key]:
            out[param] = int(cfg["gptp"][key])
    out.update({param: value for param, value in mii_latency_pair(cfg).items() if value})
    # The processor window of emit_platform_shape: the descriptor image at
    # its foot, the AECP response buffer in its last 4 KiB.
    base = int(plat["pp_mem_phys"])
    out["PP_DESC_BASE_P"] = base
    out["PP_RESP_BASE_P"] = base + int(plat["pp_mem_bytes"]) - 0x1000
    wire_chans = framer_wire_channels(cfg)
    if wire_chans != WIRE_CHANS_MIN:
        out["TALKER_WIRE_CHANS_P"] = wire_chans
    if cfg["interface"].get("cluster_fabric", {}).get("loopback_lane"):
        out["LOOPBACK_P"] = 1
    if cfg["interface"].get("cluster_fabric", {}).get("input_loopback_lane"):
        out["INPUT_LOOPBACK_P"] = 1
    if slots and tdm_bus_master():
        fs_hz, slot_bits = cfg["clocking"]["sampling_rate_hz"], tdm_slot_bits(cfg)
        out["AUDIO_IF_MASTER_P"] = 1
        out["AUDIO_IF_CLK_HZ_P"] = 2 * slots * slot_bits * fs_hz
        if fs_hz != soc_audio_const("AUDIO_IF_FS_HZ_DEFAULT", 48000):
            out["AUDIO_IF_FS_HZ_P"] = fs_hz
        if slot_bits != soc_audio_const("AUDIO_IF_WORD_BITS_DEFAULT", 32):
            out["AUDIO_IF_WORD_BITS_P"] = slot_bits
        if render_slots(cfg):
            out["AUDIO_IF_RENDER_SLOTS_P"] = render_slots(cfg)
        if i2s_pair_blended(cfg):
            out["AUDIO_IF_I2S_PAIR_P"] = 1
    for name, (_flag, param, _why) in OPTIONAL_BLOCKS.items():
        if not block_present(cfg, name):
            out[param] = 0
    out.update(reboot_mac_statement(cfg))
    # the split placement: stated only when selected, as the SoC binds it
    if cfg["control"]["placement"] == "split":
        out["CTRL_SPLIT_P"] = 1
    return out


def emit_soc_argv(cfg: dict[str, Any]) -> list[str]:
    """The milan_soc.py DESIGN argv this config implies (flow flags -
    --build/--vivado-max-threads/--place-directive/--output-dir - are
    sweep.sh's business, not the end-station definition's).

    Bitstream-shaping flags come FIRST via emit_design_opts() - the single
    emission the sweep fragment also uses - then the SoC/flow plumbing. Order
    within the argv is argparse-irrelevant; every consumer re-derives from
    this function rather than parsing the printed line."""
    c, soc = cfg["constraints"], cfg["soc"]
    argv = list(emit_design_opts(cfg))
    argv += ["--cpu", soc["cpu"]]
    argv += ["--software-profile", soc["software_profile"]]
    argv += ["--xlen", str(soc["xlen"])]
    if soc["full"]:
        argv += ["--full"]
    if c["flashboot"] != "none":
        argv += ["--with-spiflash", "--flashboot", c["flashboot"]]
    if soc["timing_opt"]:
        argv += ["--timing-opt"]
    argv += ["--l2-bytes", str(c["l2_bytes"])]
    argv += [f"--scala-args={a}" for a in soc["scala_args"]]
    argv += ["--uart-baudrate", str(c["uart_baudrate"])]
    argv += ["--cpu-count", str(soc["cpu_count"])]
    # the split placement: the mailbox SoC, which builds the datapath with
    # CTRL_SPLIT_P = 1 and boots the control firmware from block RAM
    if cfg["control"]["placement"] == "split":
        argv += ["--ctrl-mailbox", "--ctrl-firmware", ctrl_firmware_path(cfg)]
    return argv


# ------------------------------------------------------------ sweep opts ----
def emit_sweep_opts(cfg: dict[str, Any]) -> str:
    """Shell fragment sourced by sw/litex/sweep.sh: the complete per-board
    SoC argv, single-sourced from the end-station config. The inline case
    tables in sweep.sh are the FALLBACK only; the builder test gate asserts
    fragment == fallback byte-for-byte."""
    opts = " ".join(emit_soc_argv(cfg))
    return (
        "# GENERATED by sw/builder/endstation_builder.py - DO NOT EDIT.\n"
        f"# FULL bitstream-shaping OPTS/L2 for {cfg['board_target']}, from\n"
        f"# {cfg['source']} (the last-built config of this board OWNS the\n"
        "# fragment, exactly like the tracked gen svh). Since 2026-07-28 the\n"
        "# OPTS carry EVERY design flag - CPU profile, flash mode, caches,\n"
        "# num-streams, audio-interface and the tier-1 --no-* prunes - not\n"
        "# just the board\n"
        "# constraints: a flag that reaches the build plan but not this\n"
        "# fragment builds a bitstream the plan lies about (that is how three\n"
        "# seeds fitted a 2-channel I2S datapath that every document called\n"
        "# tdm32 8-channel). sweep.sh sources this when present; its inline\n"
        "# tables are the fallback, and scripts/check_sweep_shape.py refuses\n"
        "# a launch whose effective flags disagree with SWEEP_CFG. Regenerate:\n"
        "#   python3 sw/builder/endstation_builder.py <cfg.yaml>\n"
        f'OPTS="{opts}"\n'
        # NS stated ALWAYS, even at 1: sweep.sh's inline table is the
        # fallback when the fragment is silent, so a 1-stream config that
        # omitted the key inherited the board default (8) and the shape
        # gate refused the launch (2026-08-05, first 1x1 AX sweep)
        f"NS={max(len(cfg['listeners']), len(cfg['talkers']))}\n"
        f"L2={cfg['constraints']['l2_bytes']}\n")


# -------------------------------------------------------- entity identity ---
def derive_entity_id(cfg: dict[str, Any]) -> int:
    """The ATDECC entity_id (1722.1-2021 6.2.1.7) as an int.

    "mac-derived" is the EUI-48 -> EUI-64 expansion of the STATION MAC the
    platform section already declares (IEEE 802-2014 8.2 / RFC 2464: FF-FE
    injected at the OUI boundary), so the entity id and the protocol-facing
    station identity cannot disagree. An explicit EUI-64 in the config wins."""
    eid = cfg["entity"]["entity_id"]
    if eid != "mac-derived":
        return int(eid, 16)
    b = [int(x, 16) for x in cfg["platform"]["mac_address"].split(":")]
    return int.from_bytes(bytes(b[:3] + [0xFF, 0xFE] + b[3:]), "big")


#: IEEE 802-2014 8.2 and 8.4: bit 1 of a MAC address's first octet is the U/L
#: bit, set for a locally administered address.
MAC48_UL_BIT = 1 << 41


def identity_warnings(cfg: dict[str, Any]) -> list[str]:
    """Warnings, never refusals, about the station identity (#840).

    A locally administered station MAC builds: the prototypes carry one by
    decision. It is still not an IEEE-assigned EUI-48, which IEEE 802.1AS-2011
    8.5.2.2.1 and IEEE 1588-2008 7.5.2.2.2 require of the MAC a clockIdentity
    is formed from, and IEEE 1722.1-2021 6.2.2.7 has the vendor assign the
    entity_id. So the build says so, and a production build owns a block."""
    mac = cfg["platform"]["mac_address"]
    if not _mac48(mac, "platform.mac_address") & MAC48_UL_BIT:
        return []
    return [f"platform.mac_address {mac} has the U/L bit set: it is locally "
            "administered, not an IEEE-assigned EUI-48, and neither are the "
            "gPTP clockIdentity and the mac-derived entity_id formed from it "
            "(IEEE 802.1AS-2011 8.5.2.2.1, IEEE 1588-2008 7.5.2.2.2, "
            "IEEE 1722.1-2021 6.2.2.7). A production build needs an address "
            "from an owned MA-L, MA-M or MA-S block (#840)."]


# ----------------------------------------------------------- aem_overlay ----


def emit_aem_overlay(cfg: dict[str, Any]) -> dict[str, Any]:
    """AEM model overlay: descriptor counts + per-descriptor content that the
    config controls, consumed by avdecc/gen_aem_store.py --overlay. Layout:
    ONE STREAM_PORT per stream (cluster_layout above); every port owns its
    cluster block + one AUDIO_MAP with port-relative cluster offsets
    (1722.1-2021 7.2.19). All input clusters precede all output clusters;
    physical interface channels bind in order to the first clusters of each
    direction (wire-truth rule)."""
    stream_inputs, stream_outputs = _overlay_streams(cfg)
    ports_in, ports_out = _overlay_ports(cfg)
    return _overlay_document(cfg, OverlayParts(
        stream_inputs=stream_inputs, stream_outputs=stream_outputs,
        clock_sources=_overlay_clock_sources(cfg),
        audio_maps=_overlay_audio_maps(cfg),
        audio_clusters=_overlay_audio_clusters(cfg),
        ports_in=ports_in, ports_out=ports_out))


@dataclass(frozen=True)
class OverlayParts:
    """The descriptor lists the overlay document is assembled from - each
    built by its own function above, all of them derived from one config."""
    stream_inputs: list
    stream_outputs: list
    clock_sources: list
    audio_maps: list
    audio_clusters: list
    ports_in: list
    ports_out: list


def _overlay_streams(cfg):
    """The STREAM_INPUT and STREAM_OUTPUT lists, each with the CRF pair
    appended after the AAF streams. Returns (inputs, outputs)."""
    L, T, clk = cfg["listeners"], cfg["talkers"], cfg["clocking"]
    n_crf = 1 if clk["crf_sink"] else 0
    n_crf_out = 1 if clk["crf_output"] else 0
    stream_inputs = [dict(index=i, name=s["name"], kind="aaf",
                          channels=s["channels"], formats=s["formats"],
                          buffer_length_ns=s["buffer_length_ns"])
                     for i, s in enumerate(L)]
    if n_crf:
        stream_inputs.append(dict(index=len(L), name="CRF", kind="crf",
                                  channels=0, formats=[clk["crf_format"]],
                                  buffer_length_ns=BUFLEN_DEFAULT_NS))

    # CRF Media Clock OUTPUT (Milan 7.2.3): a STREAM_OUTPUT appended after
    # the AAF talkers, mirroring the CRF sink - no STREAM_PORT / cluster /
    # AUDIO_MAP (it carries no audio). Its CLOCK_DOMAIN relationship is the
    # STREAM descriptor's own clock_domain_index=0 (1722.1 7.2.6): 7.2.9.2
    # defines no OUTPUT_STREAM CLOCK_SOURCE type - an output distributes the
    # domain clock, it is not a selectable source of it, so the CLOCK_SOURCE
    # set (7.2.32 clock_sources) is unchanged.
    stream_outputs = [dict(index=i, name=s["name"], kind="aaf",
                           channels=s["channels"], formats=s["formats"],
                           presentation_time_offset_ns=s["presentation_time_offset_ns"])
                      for i, s in enumerate(T)]
    if n_crf_out:
        stream_outputs.append(dict(index=len(T), name="CRF", kind="crf",
                                   channels=0,
                                   formats=[clk["crf_output_format"]],
                                   presentation_time_offset_ns=clk[
                                       "crf_output_presentation_time_offset_ns"]))
    return stream_inputs, stream_outputs


def _overlay_clock_sources(cfg):
    """The CLOCK_SOURCE set in the class order of #629 decision D1 = L1
    (CLOCK_SOURCE_CLASS_ORDER): INTERNAL, then the CRF sink's INPUT_STREAM
    source, then one INPUT_STREAM source per AAF listener located on that
    listener's STREAM_INPUT (IEEE 1722.1-2021 7.2.9.2), in STREAM_INPUT
    order. Milan v1.2 5.3.3.6 sets the CRF input's source as a minimum and
    sets no count for an AAF input beside it; the fabric follows each AAF
    source through the AAF clock meter (docs/design/MEDIA_CLOCK_FOLLOWING.md).
    An absent class takes no index. _load_clocking refuses 'crf' without
    the sink, and _streams requires at least one AAF listener, so no
    declared source is dropped here. Each name is CLOCK_SOURCE_NAMES'
    unless `names.clock_sources` declares one; a stream source's name is
    numbered " <k>" when the shape has more than one listener, the pre-#389
    naming."""
    L, clk = cfg["listeners"], cfg["clocking"]
    srcs = clk["media_clock_sources"]
    name = {**CLOCK_SOURCE_NAMES,
            **(cfg.get("names") or {}).get("clock_sources", {})}
    clock_sources = []
    if "internal" in srcs:
        clock_sources.append(dict(index=len(clock_sources),
                                  name=name["internal"],
                                  type="internal",
                                  location_type="CLOCK_SOURCE",
                                  location_index=len(clock_sources)))
    if "crf" in srcs:
        clock_sources.append(dict(index=len(clock_sources), name=name["crf"],
                                  type="crf",
                                  location_type="STREAM_INPUT",
                                  location_index=len(L)))
    if "input_stream" in srcs:
        for k in range(len(L)):
            nm = name["stream"] if len(L) == 1 else f"{name['stream']} {k}"
            clock_sources.append(dict(index=len(clock_sources), name=nm,
                                      type="input_stream",
                                      location_type="STREAM_INPUT",
                                      location_index=k))
    return clock_sources


def _overlay_audio_maps(cfg):
    """The AUDIO_MAPs, sorted by descriptor index."""
    L, T = cfg["listeners"], cfg["talkers"]
    P_in, P_out = cfg["ports_in"], cfg["ports_out"]
    # one AUDIO_MAP per STATIC port; rows = (stream_index, stream_channel,
    # cluster_offset RELATIVE to the port's base_cluster, cluster_channel).
    # map_mode dynamic ports (gaps item 8) emit NO map. GET_AUDIO_MAP reads
    # their root store; ADD/REMOVE are not implemented (Milan 5.4.2.26-28).
    #
    # Under the legacy policies the port's cluster block IS the stream's
    # channel space, so the map is the identity over the whole block. Under
    # D8 role-pools it is not: the pool is a SELECTION SET (physical +
    # pilot + loopback) and only ONE segment can be the power-on source, so
    # the map carries min(stream channels, primary segment width) rows at the
    # primary segment's port-relative offset. Both forms satisfy the 7.2.19
    # uniqueness rules (input: <=1 entry per cluster channel; output: <=1
    # entry per stream channel).
    def rows(p: dict[str, Any], direction: str,
             channels: int) -> list[list[int]]:
        """This port's AUDIO_MAP mappings: one per cluster under the identity
        policies, or min(`channels`, the primary segment's width) rows at that
        segment's port-relative offset under role-pools."""
        if cfg["interface"]["cluster_policy"] != "role-pools":
            return [[p["stream_index"], ch, ch, 0]
                    for ch in range(p["clusters"])]
        g = primary_segment(p, direction)
        if g is None:
            return []
        n = min(channels, g["width"])
        return [[p["stream_index"], ch, g["offset"] + ch, 0]
                for ch in range(n)]

    audio_maps = []
    for p in P_in:
        if p.get("map_mode", "static") == "dynamic":
            continue
        audio_maps.append(dict(
            index=p["base_map"], direction="input", port_index=p["index"],
            primary_role=(primary_segment(p, "input") or {}).get("role"),
            mappings=rows(p, "input", L[p["stream_index"]]["channels"])))
    for p in P_out:
        if p.get("map_mode", "static") == "dynamic":
            continue                    # USER 08-01: dynamic talker port
        audio_maps.append(dict(
            index=p["base_map"], direction="output", port_index=p["index"],
            primary_role=primary_segment(p, "output")["role"],
            mappings=rows(p, "output", T[p["stream_index"]]["channels"])))
    audio_maps.sort(key=lambda m: m["index"])
    return audio_maps


def _overlay_audio_clusters(cfg):
    """Every AUDIO_CLUSTER with its ROLE and the object_name that role
    implies, in global descriptor-index order (all input clusters first)."""
    P_in, P_out = cfg["ports_in"], cfg["ports_out"]
    audio_clusters = []
    for direction, ports in (("input", P_in), ("output", P_out)):
        for p in ports:
            names = cluster_names(cfg, p, direction)
            for g in p["pool"]:
                for n in range(g["width"]):
                    off = g["offset"] + n
                    audio_clusters.append(dict(
                        index=p["base_cluster"] + off, name=names[off],
                        direction=direction, role=g["role"],
                        port_index=p["index"], offset=off))
    return audio_clusters


def _overlay_ports(cfg):
    """The published STREAM_PORT entries. map_mode/map_page keys appear ONLY
    on dynamic ports, so every static config's overlay stays byte-identical.
    Returns (input ports, output ports)."""
    P_in, P_out = cfg["ports_in"], cfg["ports_out"]

    def port_public(p: dict[str, Any],
                    direction: str) -> dict[str, Any]:
        """One STREAM_PORT as the overlay publishes it: the six 7.2.13
        fields, its D8 role pool, and the dynamic keys only when it is
        one - so a static config's overlay stays byte-identical."""
        q = {k: p[k] for k in ("index", "stream_index", "clusters",
                               "base_cluster", "maps", "base_map")}
        if p.get("map_mode", "static") == "dynamic":
            q["map_mode"] = "dynamic"
            if p.get("map_page"):
                q["map_page"] = p["map_page"]
        # the port's role pool (D8), port-relative like 7.2.19 offsets
        q["pool"] = [{"role": g["role"], "offset": g["offset"],
                      "width": g["width"]} for g in p["pool"]]
        for public, group in zip(q["pool"], p["pool"]):
            if group["role"] == "input_loopback":
                public["first"] = group["first"]
        q["primary_role"] = (primary_segment(p, direction) or {}).get("role")
        return q
    return ([port_public(p, "input") for p in P_in],
            [port_public(p, "output") for p in P_out])


def _overlay_document(cfg, parts):
    """The overlay document itself: the identity block, the descriptor
    census, and the descriptor lists `parts` carries."""
    L, T, clk = cfg["listeners"], cfg["talkers"], cfg["clocking"]
    P_in, P_out = cfg["ports_in"], cfg["ports_out"]
    n_crf = 1 if clk["crf_sink"] else 0
    n_crf_out = 1 if clk["crf_output"] else 0
    in_clusters = sum(p["clusters"] for p in P_in)
    out_clusters = sum(p["clusters"] for p in P_out)
    clock_sources, audio_maps = parts.clock_sources, parts.audio_maps
    objects = (cfg.get("names") or {}).get("objects")
    return {
        "_schema": OVERLAY_SCHEMA_ID,
        "_schema_version": OVERLAY_SCHEMA_VERSION,
        "_generated_by": "sw/builder/endstation_builder.py",
        "_source_config": cfg["source"],
        "entity": cfg["entity"],
        "model_id": cfg["model_id"],
        #! CONSTRAINT (1722.1-2021 Table 7-2): the ENTITY descriptor's
        #! entity_id, entity_capabilities, talker_stream_sources,
        #! talker_capabilities, listener_stream_sinks and
        #! listener_capabilities each "is the same as the ... field in ATDECC
        #! Discovery Protocol", and 7.2.8 binds AVB_INTERFACE's mac_address
        #! the same way.  gen_aem_store zero-fills those spans - the deleted
        #! KL_aecp_aem_dyn_mux substituted them from the CSR group at read
        #! time - and the descriptor store that replaced it has no identity
        #! input, so avdecc/gen_aemi_image.py has to bake them into the image.
        #! It can only bake what the overlay states, and until 2026-08-14 the
        #! overlay stated neither the station MAC nor the resolved entity_id:
        #! the image shipped entity_capabilities = 0, AEM_SUPPORTED clear.
        #! entity_model_id is NOT restated here - it is already above, and a
        #! second copy is a second thing to go stale.
        "adp": overlay_adp_block(cfg),
        #! The gPTP clock attributes the AVB_INTERFACE descriptor is built
        #! from, and ONLY those: the two timestamp latency corrections are
        #! stripped for the same reason they are kept out of the model hash
        #! (issue #358). They reach the fabric through the SoC argv, no
        #! descriptor field carries them, and an overlay that named them
        #! would put a build-shaping number in the one artefact whose job is
        #! to be the descriptor set - where the next reader would have to
        #! work out that nothing consumes it.
        **({"gptp": {k: v for k, v in cfg["gptp"].items()
                     if k not in GPTP_LATENCY_KEYS}}
           if cfg.get("gptp") is not None else {}),
        # schema 1.2 singleton object_names, emitted ONLY when declared so a
        # config that states none keeps a byte-identical overlay; what is
        # absent keeps the descriptor layer's literal (OBJECT_NAMES)
        **({"names": objects} if objects else {}),
        # emitted ONLY when declared, so a config that states none keeps a
        # byte-identical overlay
        **({"model_lint_waivers": cfg["model_lint_waivers"]}
           if cfg.get("model_lint_waivers") else {}),
        "sampling_rates_hz": clk["audio_unit_rates_hz"],
        "current_sampling_rate_hz": clk["sampling_rate_hz"],
        "entity_counts": {
            "talker_stream_sources": len(T) + n_crf_out,
            "listener_stream_sinks": len(L) + n_crf,
        },
        "descriptor_counts": {
            "ENTITY": 1, "CONFIGURATION": 1, "AUDIO_UNIT": 1,
            "STREAM_INPUT": len(L) + n_crf,
            "STREAM_OUTPUT": len(T) + n_crf_out,
            "AVB_INTERFACE": 1,
            "CLOCK_SOURCE": len(clock_sources),
            "CLOCK_DOMAIN": 1, "CONTROL": 1, "LOCALE": 1, "STRINGS": 1,
            "STREAM_PORT_INPUT": len(P_in),
            "STREAM_PORT_OUTPUT": len(P_out),
            "AUDIO_CLUSTER": in_clusters + out_clusters,
            "AUDIO_MAP": len(audio_maps),   # dynamic ports carry none
        },
        "stream_inputs": parts.stream_inputs,
        "stream_outputs": parts.stream_outputs,
        "clock_sources": clock_sources,
        "stream_ports": {"input": parts.ports_in,
                         "output": parts.ports_out},
        "audio_maps": audio_maps,
        "audio_clusters": parts.audio_clusters,
        "cluster_format": "MBLA-mono",
        "cluster_policy": cfg["interface"]["cluster_policy"],
        "cluster_pools": cfg["interface"]["cluster_pools"],
        # task #65: which pool sources the BITSTREAM behind this model
        # elaborates. gen_aem_store reads it to decide whether a cluster's
        # capture-crossbar template is a real source or an advertisement, so
        # the power-on dynamic map cannot name a lane that was not built.
        "cluster_fabric": cfg["interface"]["cluster_fabric"],
        "physical_binding": {
            "interface": cfg["interface"]["kind"],
            "channels_per_direction": cfg["interface"]["channels"],
            "physical_channels": cfg["interface"]["physical_channels"],
            "rule": "first-N-clusters-per-direction; extra stream channels "
                    "virtual, missing physical channels render 0 "
                    "(USER wire-truth 1-to-1 rule)",
        },
    }


# ------------------------------------------------------------- build plan ---
def emit_resource_section(est: dict[str, Any]) -> list[str]:
    """The '## Resource estimate' block of the build plan."""
    ln = []
    a = ln.append
    a("## Resource estimate (approximate, pre-Vivado)")
    a("")
    a("Per-module costs calibrated from the REAL arty mf48 hierarchical "
      "place report (cross-checked ax mf38); large blocks measured, "
      "small-module rows low-confidence. NxN scaling (P12): shared engines "
      "charged once at the measured x1, per-extra-context marginals derived "
      "from yosys OOC N=1->8 deltas of the merged engines (LUT4:LUT6 1:1 = "
      "safe-side; see sw/builder/README-parameters.md).")
    a("")
    a("| Module | Inst | LUT | FF | BRAM36 | DSP | Confidence |")
    a("|--------|------|-----|----|--------|-----|------------|")
    for it in est["items"]:
        s = it["subtotal"]
        a(f"| {it['module']} | {it['instances']} | {int(round(s['lut']))} "
          f"| {int(round(s['ff']))} | {s['bram36']:.2f} | {int(round(s['dsp']))} "
          f"| {it['confidence']} |")
    t, p = est["totals"], est["pct"]
    a(f"| **total** | | **{t['lut']}** | **{t['ff']}** | **{t['bram36']:.2f}** "
      f"| **{t['dsp']}** | |")
    a("")
    b = est["part_budget"]
    a(f"Budget vs {est['part']} ({b['lut']} LUT / {b['ff']} FF / "
      f"{b['bram36']} BRAM36 / {b['dsp']} DSP):")
    a("")
    for k, label in (("lut", "LUT"), ("ff", "FF"), ("bram36", "BRAM36"),
                     ("dsp", "DSP")):
        mark = "  <- worst" if k == est["worst_category"] else ""
        a(f"- {label}: {t[k]} / {b[k]} ({p[k]}%){mark}")
    a("")
    v = est["verdict"]
    if v == "OK":
        a(f"**Verdict: OK** (worst category {est['worst_category'].upper()} "
          f"{est['worst_pct']}% < {VERDICT_OK_BELOW:.0f}%).")
    elif v == "TIGHT":
        a(f"**Verdict: TIGHT** (worst category {est['worst_category'].upper()} "
          f"{est['worst_pct']}% in {VERDICT_OK_BELOW:.0f}-"
          f"{VERDICT_TIGHT_UPTO:.0f}%; area-70 directive: keep slice "
          "headroom - docs/findings area-70 campaign).")
    else:
        a(f"**Verdict: OVER** (worst category {est['worst_category'].upper()} "
          f"{est['worst_pct']}% > {VERDICT_TIGHT_UPTO:.0f}% of the part; "
          "expect placement/timing pain - area-70 directive).")
    if est["upper_bound"]:
        a("")
        a("**UPPER BOUND estimate:** rows marked UPPER BOUND charge today's "
          "single-instance module cost per instance (full replication, no "
          "sharing) because the NxN engines do not exist yet (item 5); the "
          "real cost will be lower where contexts share logic.")
    a("")
    return ln


def emit_lwsrp_section(cfg: dict[str, Any],
                       lwsrp: dict[str, Any]) -> list[str]:
    """The '## lwSRP reservation table' block of the build plan."""
    s, b = cfg["srp"], lwsrp["bandwidth"]
    ln = []
    a = ln.append
    a("## lwSRP reservation table (802.1Q MSRP/MVRP, CSR 0x680)")
    a("")
    a(f"- SR class {s['sr_class']} (id {s['class_id']}, priority "
      f"{s['priority']}, rank {s['rank']}, PriorityAndRank "
      f"0x{s['prio_rank']:02X}), VID {s['vid']}, "
      f"stream DMAC base {s['stream_dmac_base']} (stream t = base + t)")
    a(f"- MRP timers: join {s['join_time_ms']} ms, leave "
      f"{s['leave_time_ms']} ms, leaveall {s['leaveall_time_ms']} ms")
    a(f"- TSpec policy `{s['tspec_policy']}`; idleSlope = "
      f"MaxIntervalFrames x (MaxFrameSize + "
      f"{b['frame_overhead_bytes']}) x 8 x {s['intervals_ps']}")
    a(f"- reserved {b['total_idle_slope_bps']} bps of "
      f"{b['link_bps']} bps ({b['utilization_pct']}% of the port; ceiling "
      f"{b['limit_pct']}% = {b['limit_bps']} bps)")
    a("")
    a("| Offset | Register | Reset word |")
    a("|--------|----------|------------|")
    for k, v in lwsrp["reset_words"].items():
        a(f"| `{lwsrp['csr_offsets'][k]}` | `{k}` | `{v}` |")
    a("")
    a("| Dir | Stream | Ch | DMAC | MaxFrameSize | IntervalFrames | "
      "idleSlope bps |")
    a("|-----|--------|----|------|--------------|----------------|"
      "---------------|")
    for r in lwsrp["rows"]:
        a(f"| {r['direction']} | {r['stream_index']} | {r['channels']} "
          f"| {r['dest_mac'] or '(ACMP bind)'} | {r['max_frame_bytes']} "
          f"| {r['interval_frames']} | {r['idle_slope_bps']} |")
    a("")
    cr = lwsrp["ctx_rows"]
    a(f"Attribute context rows: {cr['required']} required (L+T-1), "
      f"{cr['available']} available (`KL_lwsrp_top.N_CTX_P` = "
      "`milan_datapath.N_STREAMS`). Row map: " + cr["row_map"] + ".")
    a("")
    return ln


def emit_platform_section(shape: dict[str, Any]) -> list[str]:
    """The gateware-consumed processor-memory block of the build plan."""
    ln = []
    a = ln.append
    a("## Protocol-processor memory reservation")
    a("")
    a(f"- `pp-mem`: base `{shape['pp_mem']['phys']}`, extent "
      f"`{shape['pp_mem']['bytes']}`")
    a("- `milan_soc.py` consumes this reservation to derive the descriptor "
      "and response-buffer bases; no other hardware inventory is mirrored "
      "in this artifact.")
    a("")
    return ln


#: What re-measurement a prune invalidates. Rule 4 of AREA_BUDGET.md: a
#: parameter that removes logic must say which recorded number stops being
#: about the bitstream you are building. Printed in the build plan so the
#: obligation travels with the config, not with the reviewer's memory.
FEATURE_REMEASURE = {
    "media_clock_servo":
        "every CRF media-clock lock result (the only recovered source since "
        "#389): with no actuator the audio MMCM free-runs, so servo "
        "convergence, MCSRV_STAT states and any recovered-clock jitter "
        "figure are not reproducible",
    "latency_taps":
        "ALL of docs/AAF_LATENCY_TAPS.md - the CAP-SOF, SOF-EOF and EOF-MAC "
        "silicon numbers were read out of this block and cannot be re-read "
        "from a build that does not contain it",
    "maap":
        "MAAP claim/defend behaviour: conflict and defence counts, and any "
        "address-collision result that depended on the engine answering",
    "i2s_playback":
        "every analog measurement taken at the line out (loop THD+N, the "
        "pilot-tone census) and the I2SPB underrun/overrun census",
    "rx_mac_filter":
        "the RX drop census and any statement about what the port refuses; "
        "the port is PROMISCUOUS in the pruned build",
    "render_lpf":
        "the analog loop THD+N record, which was measured THROUGH this "
        "filter (docs/design/AREA_BUDGET.md)",
    "datapath_probes":
        "the APRB pre-match view (parsed/matched/last-sid) and PBK chain "
        "evidence - the 0x8B4-0x8D0 words read 0, so bench recipes that "
        "read them see the LTAP-style absent-block zero, not a measurement",
}


def emit_features_line(cfg: dict[str, Any]) -> str:
    """The '## Optional blocks' section of the build plan. ALWAYS emitted, so
    a reader of any plan can see which optional blocks this bitstream does and
    does not contain - the point of the whole exercise is that an absent block
    is never silent."""
    ln = ["## Optional blocks (docs/design/AREA_BUDGET.md tier 1)", "",
          ("- Fabric gPTP plane: **PRESENT** (`--fabric-gptp`; "
           "`GPTP_PLANE_EN_P=1`)."
           if cfg["features"]["fabric_gptp"] else
           "- Fabric gPTP plane: **ABSENT**: verification-only hardware "
           "with zero gPTP owners, never flashable (#259)."),
          ""]
    pruned = [k for k in OPTIONAL_BLOCKS if not cfg["features"][k]]
    if not pruned:
        ln.append("- ALL PRESENT (the default). This gateware contains every "
                  "tier-1 optional block; no `--no-*` flag is emitted and the "
                  "generated top is the shipping shape.")
        return "\n".join(ln)
    ln.append("| Block | Flag | milan_datapath | RE-MEASURE |")
    ln.append("|-------|------|----------------|------------|")
    for k in pruned:
        flag, param, _why = OPTIONAL_BLOCKS[k]
        ln.append(f"| `{k}` | `{flag}` | `{param}=0` | "
                  f"{FEATURE_REMEASURE[k]} |")
    present = [k for k in OPTIONAL_BLOCKS if cfg["features"][k]]
    ln.append("")
    ln.append(f"- PRESENT: {', '.join(f'`{k}`' for k in present) or '(none)'}")
    ln.append("- Every figure attached to a pruned block in the resource "
              "estimate is a **yosys estimate**, not a placement result.")
    return "\n".join(ln)


@dataclass(frozen=True)
class PlanParts:
    """The artifacts build() has already derived that the plan REPORTS on.
    They travel together because the plan is one document about one config;
    nothing in here is an input the plan re-derives."""
    argv: list
    overlay: dict
    marks: list
    est: dict
    lwsrp: dict
    shape: dict


def _plan_identity(cfg):
    """Who this build is (entity), what it runs on (board + features) and
    what it clocks and converts with."""
    c, e, i = cfg["constraints"], cfg["entity"], cfg["interface"]
    ln = []
    a = ln.append
    a(f"# Build plan - {cfg['name']}")
    a("")
    a(f"Source config: `{cfg['source']}` "
      f"(schema {SCHEMA_ID} v{SCHEMA_MAJOR}.x)")
    a("Generated by sw/builder/endstation_builder.py - do not edit.")
    a("")
    a("## Entity")
    a("")
    # fw carries the raw register beside it on purpose: this is the line a
    # bench engineer reads beside a UART CSR snapshot, and mapping 1.22 onto
    # 0x0001_0016 by eye IS the item-00 check.
    _fwmaj, _fwmin = rtl_version(cfg["control"]["placement"])
    a(f"- name: {e['name']}  (serial {e['serial_number']}, "
      f"fw {e['firmware_version']} = milan_csr VERSION "
      f"0x{_fwmaj:04X}_{_fwmin:04X} . rev {e['firmware_rev']})")
    a(f"- entity_id: {e['entity_id']}, entity_model_id: {e['entity_model_id']} "
      f"({cfg['model_id']['source']}; shape hash {cfg['model_id']['hash']})")
    a("")
    a("## Board")
    a("")
    a(f"- target: {cfg['board_target']} ({c['phy']}), sys {_freq(c['sys_clk_hz'])} Hz"
      f" / milan {_freq(c['milan_clk_hz'])} Hz, L2 {c['l2_bytes']} B,"
      f" flashboot {c['flashboot']}"
      + (f", eth port {c['eth_port']}" if c["eth_port"] else ""))
    a("")
    a(emit_features_line(cfg))
    a("")
    a("## Clocking")
    a("")
    clk = cfg["clocking"]
    a(f"- media clock {clk['sampling_rate_hz']} Hz, sources "
      f"{clk['media_clock_sources']} (default {clk['default_source']}), "
      f"CRF sink {'on' if clk['crf_sink'] else 'off'}, audio PLL "
      f"{_freq(clk['audio_pll_hz'])} Hz")
    a("")
    a("## Audio interface")
    a("")
    a(f"- {i['kind']}: {i['channels']} ch/direction, {i['word_length_bits']}-bit"
      f" words, cluster policy {i['cluster_policy']}")
    ip = emit_interface_params(cfg)
    if ip:
        a(f"- ser/des: `{ip['rx_module']}` + `{ip['tx_module']}` "
          + ", ".join(f"`{k}={v}`" for k, v in ip["params"].items()))
        a(f"- serial clock: {ip['serial_clk_hz']} Hz "
          f"({clk['sampling_rate_hz']} Hz x {AES3_UI_PER_FRAME} UI/frame x "
          f"{AES3_OVERSAMPLE} oversample) = audio PLL / {ip['serial_clk_div']}")
    a("")
    return ln


def _plan_streams(cfg):
    """The declared streams, plus the CRF pair that is a stream on the wire
    without being one in `streams:`."""
    clk = cfg["clocking"]
    ln = []
    a = ln.append
    a("## Streams")
    a("")
    a("| Dir | Index | Name | Channels | Clusters (cfg) | Formats |")
    a("|-----|-------|------|----------|----------------|---------|")
    for k, s in enumerate(cfg["listeners"]):
        a(f"| listener | {k} | {s['name']} | {s['channels']} | {s['clusters']} "
          f"| {', '.join(s['formats'])} |")
    if clk["crf_sink"]:
        a(f"| listener | {len(cfg['listeners'])} | CRF | - | - "
          f"| {clk['crf_format']} |")
    for k, s in enumerate(cfg["talkers"]):
        a(f"| talker | {k} | {s['name']} | {s['channels']} | {s['clusters']} "
          f"| {', '.join(s['formats'])} |")
    if clk["crf_output"]:
        a(f"| talker | {len(cfg['talkers'])} | CRF (Milan 7.2.3) | - | - "
          f"| {clk['crf_output_format']} |")
    a("")
    return ln


def _plan_ports(cfg):
    """One STREAM_PORT per stream, its cluster block, and how much of that
    block the board actually routes to a pin."""
    i = cfg["interface"]
    ln = []
    a = ln.append
    a("## Stream ports (one per stream)")
    a("")
    a("| Port | Stream | Clusters | base_cluster | AUDIO_MAP index | Cluster pool (D8 roles) | Map source |")
    a("|------|--------|----------|--------------|-----------------|-------------------------|------------|")

    def _pool(p, direction):
        primary = primary_segment(p, direction)
        pool = " + ".join(f"{g['role']} x{g['width']}" for g in p["pool"])
        return (pool or "none (headless)",
                primary["role"] if primary is not None else "none")
    for p in cfg["ports_in"]:
        pool, prim = _pool(p, "input")
        a(f"| STREAM_PORT_INPUT {p['index']} | STREAM_INPUT {p['stream_index']}"
          f" | {p['clusters']} | {p['base_cluster']} | {p['base_map']} "
          f"| {pool} | {prim} |")
    for p in cfg["ports_out"]:
        pool, prim = _pool(p, "output")
        a(f"| STREAM_PORT_OUTPUT {p['index']} | STREAM_OUTPUT {p['stream_index']}"
          f" | {p['clusters']} | {p['base_cluster']} | {p['base_map']} "
          f"| {pool} | {prim} |")
    a("")
    ph = i["physical_channels"]
    names = ["`Virtual`", "`Pilot Tone`", "`Loopback S<s> ch <c>`"]
    # #584: `Unrouted S<p>` is listed where a config has one, so every other
    # config's plan is unchanged
    if any(g["role"] == "unrouted" for p in cfg["ports_in"] for g in p["pool"]):
        names.append("`Unrouted S<p>`")
    a(f"Physical audio channels the BOARD routes: {ph['capture']} capture / "
      f"{ph['render']} render (`audio_interface.physical_channels`; default = "
      f"the {i['channels']}-channel `{i['kind']}` interface width). Clusters "
      "past that are non-physical by construction and are named for what they "
      f"ARE - {', '.join(names)} - so a "
      "controller operator can tell a live source from a dead slot.")
    a("")
    return ln


def _plan_descriptors(overlay):
    """The AEM descriptor census the overlay came out with."""
    ln = []
    a = ln.append
    a("## AEM descriptor counts")
    a("")
    a("| Descriptor | Count |")
    a("|------------|-------|")
    for t, n in overlay["descriptor_counts"].items():
        a(f"| {t} | {n} |")
    a("")
    return ln


def _plan_soc_argv(cfg, argv):
    """The exact milan_soc.py invocation this config's design flags mean."""
    ln = []
    a = ln.append
    a("## milan_soc.py parameter set")
    a("")
    a("```")
    a("python3 sw/litex/milan_soc.py " + " ".join(argv))
    a("```")
    a("")
    a("(design flags only - --build / --vivado-max-threads / --place-directive "
      "stay in sw/litex/sweep.sh; sweep.sh sources the generated "
      f"configs/generated/sweep_opts_{cfg['board_target']}.sh for OPTS/L2)")
    a("")
    return ln


def _plan_capability(marks):
    """Which elements today's RTL can actually build, and which are planned."""
    ln = []
    a = ln.append
    a("## RTL capability")
    a("")
    a("| Element | Status | Note |")
    a("|---------|--------|------|")
    for el, status, note in marks:
        a(f"| {el} | {status} | {note} |")
    planned = [m for m in marks if m[1].startswith("planned")]
    a("")
    if planned:
        a(f"**{len(planned)} element(s) beyond current RTL - the config "
          "VALIDATES and the AEM overlay is complete, but gateware for the "
          "marked rows lands with the referenced roadmap items.**")
    else:
        a("**All elements buildable with today's RTL.**")
    a("")
    return ln


def emit_build_plan(cfg: dict[str, Any], parts: PlanParts) -> str:
    """The whole build_plan.md for one config: who it is, what it streams,
    what argv it implies, and what it costs - one document per build so a
    reviewer never has to join two artifacts to answer one question."""
    ln = []
    ln.extend(_plan_identity(cfg))
    ln.extend(_plan_streams(cfg))
    ln.extend(_plan_ports(cfg))
    ln.extend(_plan_descriptors(parts.overlay))
    ln.extend(_plan_soc_argv(cfg, parts.argv))
    ln.extend(emit_lwsrp_section(cfg, parts.lwsrp))
    ln.extend(emit_platform_section(parts.shape))
    ln.extend(emit_resource_section(parts.est))
    ln.extend(_plan_capability(parts.marks))
    return "\n".join(ln)


# ------------------------------------------------------------- tracked RTL --
def write_rtl_entity(cfg: dict[str, Any], adp_svh: str,
                     paths: dict[str, str]) -> None:
    """Write the ENTITY-DEFINITION artifact into the tracked RTL tree.

    Called ONLY by `--write-rtl`, for the config you are about to build - see
    the note at the call site for why this is not automatic.

    ONE FILE, not two.  This used to write the AEM descriptor ROM beside the
    shape include, on the reasoning that both describe the same entity and
    shipping one without the other is what let an 8x8 gateware carry a 1x1
    descriptor set (docs/ENDSTATION_BUILDER.md).  The ROM's
    destination - hdl/ieee17221/aecp/gen/ - is DELETED with the AECP plane,
    and writing a file into a directory that a deleted module used to compile
    would just recreate the directory and mislead the next reader.  The shape
    include survives and is MORE load-bearing than before: milan_datapath.sv
    now sizes the protocol processor's source/sink arrays from it."""
    adp_gen = ROOT / ADP_SHAPE_REL
    adp_gen.parent.mkdir(parents=True, exist_ok=True)
    adp_gen.write_text(adp_svh)
    paths["rtl_adp_shape_svh"] = str(adp_gen)


@dataclass(frozen=True)
class BuildArtifacts:
    """Everything one config IMPLIES, derived before anything is written.
    `aem_rom` is None when the ROM consumer cannot express this overlay, and
    `aem_rom_why` then says so."""
    cfg: dict
    argv: list
    overlay: dict
    lwsrp: dict
    lwsrp_svh: str
    csr_svh: str
    adp_svh: str
    aem_rom: str
    aem_rom_why: str
    iparams: dict
    shape: dict
    marks: list
    est: dict
    plan: str
    sweep: str
    nvm_split: dict


def _derive_artifacts(config_path, placement=None, mii_live_switch=False):
    """The whole derivation pipeline for one config, at the placement
    recipe's `placement` when one is given (with_placement). Writes NOTHING:
    every artifact below is in memory, so a config that cannot be built
    fails before any file has been touched."""
    cfg = load_config(config_path, mii_live_switch=mii_live_switch)
    if cfg["board_target"] == HOST_TARGET:
        raise ConfigError(
            f"{cfg['source']}: board.target '{HOST_TARGET}' is the "
            f"descriptor-only host profile (#983). It elaborates no gateware, "
            f"so this pipeline writes nothing for it; its descriptor image, "
            f"ADP fields and shape header come from emit_aem_overlay and the "
            f"firmware generators (sw/firmware/ctrl/adp/adp_entity.py, "
            f"aecp/aecp_entity.py, srp/srp_entity.py)")
    if placement is not None:
        cfg = with_placement(cfg, placement)
    argv = emit_soc_argv(cfg)
    overlay = emit_aem_overlay(cfg)
    lwsrp = emit_lwsrp_table(cfg)
    lwsrp_svh = emit_lwsrp_svh(cfg, lwsrp)
    csr_svh = emit_csr_defaults_svh(cfg)
    adp_svh = emit_adp_shape_svh(cfg, overlay)
    nvm_split = emit_nvm_split(overlay)
    # The ROM consumer does not yet express every overlay the builder can
    # emit (a shape with no CRF sink has no AEM_CRF_FMTS_C table). That is a
    # real limit, not a reason to fail every OTHER artifact: record it and
    # let --write-rtl below be the thing that refuses, because a shape whose
    # descriptor set cannot be generated is a shape whose declarative entity
    # definition is incomplete - and the ADP counts and capability words that
    # DO reach silicon are derived from that same definition.
    try:
        aem_rom = emit_aem_rom_svh(cfg, overlay)
        aem_rom_why = None
    except (ValueError, KeyError) as e:
        aem_rom, aem_rom_why = None, str(e)
    iparams = emit_interface_params(cfg)
    shape = emit_platform_shape(cfg)
    marks = rtl_capability_marks(cfg)
    est = estimate_resources(cfg, overlay)
    plan = emit_build_plan(
        cfg, PlanParts(argv, overlay, marks, est, lwsrp, shape))
    sweep = emit_sweep_opts(cfg)
    return BuildArtifacts(
        cfg=cfg, argv=argv, overlay=overlay, lwsrp=lwsrp,
        lwsrp_svh=lwsrp_svh, csr_svh=csr_svh, adp_svh=adp_svh,
        aem_rom=aem_rom, aem_rom_why=aem_rom_why, iparams=iparams,
        shape=shape, marks=marks, est=est, plan=plan, sweep=sweep,
        nvm_split=nvm_split)


def _write_artifact_dir(art, outdir):
    """Write the READABLE artifact set to <outdir>/<config name>/. Returns
    (that directory as a `Path`, {label: path string} for everything written
    there).

    The map's values are `str`: test_builder.py hands them straight to
    `subprocess.run` argument lists and to `pathlib.Path(...)`, and
    `endstation_builder` does not get to change that contract from here.
    """
    cfg, overlay = art.cfg, art.overlay
    outdir = Path(outdir) if outdir else HERE / "out"
    if not outdir.is_absolute():
        outdir = Path.cwd() / outdir
    d = outdir / cfg["name"]
    d.mkdir(parents=True, exist_ok=True)
    p_soc = d / "soc_params.json"
    with open(p_soc, "w") as f:
        json.dump({"milan_soc": "sw/litex/milan_soc.py", "argv": art.argv,
                   "_source_config": cfg["source"]}, f, indent=1)
        f.write("\n")
    p_ovl = d / "aem_overlay.json"
    with open(p_ovl, "w") as f:
        json.dump(overlay, f, indent=1)
        f.write("\n")
    p_gptp_ucode = None
    if cfg["features"]["fabric_gptp"]:
        # Gateware ROM, not a runtime configuration: it must carry the same
        # station identity and clock posture as the AEM generated above.
        # Generate it here, once per config, so a three-directive Vivado sweep
        # reads one stable image rather than three jobs racing on a shared
        # relative gptp_ucode.hex in their run directories.
        p_gptp_ucode = d / "gptp_ucode.hex"
        generator = GPTP_UCODE_GENERATOR
        subprocess.run(
            [sys.executable, str(generator), "-o", str(p_gptp_ucode),
             *gptp_ucode_args(cfg)],
            check=True, capture_output=True, text=True)
    p_plan = d / "build_plan.md"
    with open(p_plan, "w") as f:
        f.write(art.plan)
        f.write("\n")
    p_srp = d / "lwsrp_table.json"
    with open(p_srp, "w") as f:
        json.dump(art.lwsrp, f, indent=1)
        f.write("\n")
    p_srp_svh = d / "lwsrp_table.svh"
    with open(p_srp_svh, "w") as f:
        f.write(art.lwsrp_svh)
    p_csr_svh = d / "lwsrp_csr_defaults.svh"
    with open(p_csr_svh, "w") as f:
        f.write(art.csr_svh)
    p_adp_svh = d / "adp_shape_defaults.svh"
    with open(p_adp_svh, "w") as f:
        f.write(art.adp_svh)
    p_aem_rom = d / AEM_ROM_OUT_NAME
    if art.aem_rom is not None:
        with open(p_aem_rom, "w") as f:
            f.write(art.aem_rom)
    p_shape = d / "platform_shape.json"
    with open(p_shape, "w") as f:
        json.dump(art.shape, f, indent=1)
        f.write("\n")
    p_nvm_split = d / "nvm_split.json"
    with open(p_nvm_split, "w") as f:
        json.dump(art.nvm_split, f, indent=1)
        f.write("\n")
    return d, dict(soc_params=str(p_soc), aem_overlay=str(p_ovl),
                   nvm_split=str(p_nvm_split),
                   build_plan=str(p_plan), lwsrp_table=str(p_srp),
                   lwsrp_svh=str(p_srp_svh), csr_defaults_svh=str(p_csr_svh),
                   adp_shape_svh=str(p_adp_svh), platform_shape=str(p_shape),
                   aem_rom_svh=str(p_aem_rom),
                   gptp_ucode=None if p_gptp_ucode is None
                   else str(p_gptp_ucode))


def _write_shape_copies(art, d, write_rtl, write_fragment):
    """The two writes that declare OWNERSHIP rather than just report: the
    per-board sweep fragment and the per-config shape include. Returns
    (sweep fragment path, config shape-include path)."""
    cfg = art.cfg
    # Sweep fragment: written ONLY under --write-rtl, the same "this config
    # owns the tree now" declaration that writes the tracked svh. It used to
    # be written by EVERY build() - defensible while the content was
    # board-constraints-only, but since the fragment carries the FULL design
    # flags (2026-07-28) that meant last-build-wins: test_builder's twenty
    # arty_current throwaway builds silently reverted the arty fragment from
    # the 4x4's tdm8-master flags to the 1x1's, and the next `sweep.sh arty`
    # would have built the wrong shape with a fragment that looked generated
    # and current. One flag, one owner, one moment of transfer.
    gen_dir = ROOT / GEN_CONFIG_DIR
    p_sweep = gen_dir / f"sweep_opts_{cfg['board_target']}.sh"
    # write_fragment defaults to write_rtl but is separable on purpose: the
    # fragment is PER-BOARD (sweep_opts_arty.sh vs sweep_opts_ax7101.sh, no
    # collision), the tracked svh is PER-TREE (one owner). Updating board A's
    # fragment while board B owns the tree needs --write-fragment alone.
    if write_fragment is None:
        write_fragment = write_rtl
    if write_fragment:
        gen_dir.mkdir(parents=True, exist_ok=True)
        p_sweep.write_text(art.sweep)
    # Product identity is carried only in the generated AEM image.
    # per-CONFIG (not per-board) shape include: an include dir whose `gen/`
    # holds this config's entity definition, so a harness or a build selects
    # a shape by pointing +incdir at it. The 1x1 copy is byte-identical to
    # the tracked hdl/ one (check_entity_shape.py compares them).
    #
    # ONLY for configs that live in configs/. test_builder alone runs build()
    # on ~20 throwaway variants in temp directories, and each one leaving a
    # configs/generated/tmpXXXX/ behind is untracked litter that a reader has
    # to guess at. A variant still gets its copy under outdir/<name>/.
    p_cfg_adp = d / "gen" / "adp_shape_defaults.svh"
    source_parts = Path(cfg["source"]).parts
    if len(source_parts) > 1 and source_parts[0] == "configs":
        p_cfg_adp = gen_dir / cfg["name"] / "gen" / "adp_shape_defaults.svh"
    p_cfg_adp.parent.mkdir(parents=True, exist_ok=True)
    p_cfg_adp.write_text(art.adp_svh)
    # NO DESCRIPTOR SET BESIDE IT ANY MORE (2026-08-12). This directory used
    # to get gen/aecp_aem_rom.svh too, because KL_aecp_aem_store `include-d it
    # out of the SAME `gen/` a harness pointed +incdir at, and shipping the
    # shape without the descriptors is how a 1x1 harness came to ask for
    # descriptors that only exist in the 8x8 model. That module is deleted:
    # a `gen/` dir now holds exactly what an elaboration still reads - the
    # shape - and the ROM stays a readable artifact under out/<cfg>/ where no
    # +incdir can accidentally pick it up.
    return str(p_sweep), str(p_cfg_adp)


def build(config_path: str, outdir: str | None = None,
          write_rtl: bool = False,
          write_fragment: bool | None = None,
          placement: str | None = None,
          mii_live_switch: bool = False) -> dict[str, Any]:
    """Run the full pipeline for one config, at the placement recipe's
    `placement` when one is given. Returns dict with the emitted paths +
    in-memory artifacts (for tests).

    A placement recipe writes its artifacts beside the config's own, under
    OUTDIR/<config-stem>/, where a split argv's --ctrl-firmware already
    points, and takes no tracked ownership: the shape include and the sweep
    fragment stay the build of the config's own control.placement (the AX7101
    configs' split since the flip, #665), so a sweep or a named recipe
    never builds the other placement by accident (gate 23o)."""
    if placement is not None and (write_rtl or write_fragment):
        raise ConfigError("the placement recipe writes no tracked file: --write-rtl and --write-fragment "
                          "stay with the config's own control.placement (#665)")
    if mii_live_switch and (write_rtl or write_fragment):
        raise ConfigError("--experimental-mii-live-switch writes no tracked file: the deferred GMII/MII live switch "
                          "(#1058) is not a shipping or lab image")
    art = _derive_artifacts(config_path, placement, mii_live_switch)
    cfg = art.cfg
    d, out = _write_artifact_dir(art, outdir)
    p_sweep, p_cfg_adp = _write_shape_copies(art, d, write_rtl, write_fragment)
    paths = dict(soc_params=out["soc_params"], aem_overlay=out["aem_overlay"],
                 build_plan=out["build_plan"],
                 lwsrp_table=out["lwsrp_table"], lwsrp_svh=out["lwsrp_svh"],
                 csr_defaults_svh=out["csr_defaults_svh"],
                 adp_shape_svh=out["adp_shape_svh"],
                 cfg_adp_shape_svh=p_cfg_adp,
                 platform_shape=out["platform_shape"], sweep_opts=p_sweep,
                 nvm_split=out["nvm_split"])
    if out["gptp_ucode"] is not None:
        paths["gptp_ucode"] = out["gptp_ucode"]
    # The TRACKED RTL header: exactly one config (the DEPLOYED shape, marked
    # srp.rtl_table) owns hdl/common/csr/gen/lwsrp_csr_defaults.svh, the
    # subset milan_csr.sv COMPILES, so a config edit re-elaborates the CSR
    # block instead of drifting away from it (test_builder 18a/20a).
    # ITS SIBLING IS GONE: hdl/ieee8021q/srp/gen/lwsrp_table.svh was the full
    # contract for the srp tree, and that whole tree is deleted. The full
    # table is still emitted to out/<cfg>/lwsrp_table.svh for reading; it is
    # not written into a directory nothing compiles.
    # The ENTITY DEFINITION is written ONLY on an explicit --write-rtl, never
    # as a side effect of building a config: test_builder alone runs build()
    # on a dozen throwaway config variants, and any one of them silently
    # rewriting the shape include would put a shape in the tree that nobody
    # chose. The gate reads the `Source:` header, so "which shape is in the
    # tree" is always answerable.
    if write_rtl:
        if art.aem_rom is None:
            raise ConfigError(
                f"--write-rtl: this shape's AEM descriptor ROM cannot be "
                f"generated, so its entity definition is incomplete and the "
                f"ADP counts derived from it cannot be trusted - "
                f"{art.aem_rom_why}")
        write_rtl_entity(cfg, art.adp_svh, paths)
    if cfg["srp"]["rtl_table"]:
        csr_gen = ROOT / CSR_DEFAULTS_REL
        csr_gen.parent.mkdir(parents=True, exist_ok=True)
        csr_gen.write_text(art.csr_svh)
        paths["rtl_csr_defaults_svh"] = str(csr_gen)
    if art.aem_rom is not None:
        paths["aem_rom_svh"] = out["aem_rom_svh"]
    return dict(cfg=cfg, argv=art.argv, overlay=art.overlay, marks=art.marks,
                plan=art.plan,
                resource_estimate=art.est, sweep_opts=art.sweep,
                lwsrp=art.lwsrp,
                lwsrp_svh=art.lwsrp_svh, csr_defaults_svh=art.csr_svh,
                adp_shape_svh=art.adp_svh, aem_rom_svh=art.aem_rom,
                aem_rom_unsupported=art.aem_rom_why,
                interface_params=art.iparams, platform=art.shape,
                nvm_split=art.nvm_split,
                warnings=identity_warnings(cfg), paths=paths)


def main() -> None:
    """The CLI: build one config, then say what it decided and name every
    file it wrote, so a build is auditable from its own console output."""
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("config", help="end-station YAML config")
    ap.add_argument("-o", "--outdir", default=None,
                    help="output root (default sw/builder/out/)")
    ap.add_argument("--write-fragment", action="store_true",
                    help="write configs/generated/sweep_opts_<board>.sh "
                         "WITHOUT taking tracked-svh ownership (fragments "
                         "are per-board files; the svh is per-tree)")
    ap.add_argument("--write-rtl", action="store_true",
                    help="also write THIS config's advertised shape into the "
                         "tracked RTL tree (hdl/common/gen/"
                         "adp_shape_defaults.svh - ONE file: the AEM "
                         "descriptor ROM no longer has an RTL destination, "
                         "the repository-local AECP plane that compiled it "
                         "is deleted). Run "
                         "this for the config you are about to build: "
                         "milan_csr.sv and milan_datapath.sv `include that "
                         "file, so without it a build inherits whatever shape "
                         "was last committed")
    ap.add_argument("--placement", choices=CONTROL_PLACEMENTS, default=None,
                    help="the placement recipe (#665): build this config at "
                         "control.placement PLACEMENT, its shape unchanged; "
                         "split writes no tracked file")
    ap.add_argument("--experimental-mii-live-switch", action="store_true",
                    help="#1032, DEFERRED (#1058): build the AX7101 MAC as GMII/MII, switching "
                         "1000 <-> 100 Mb/s live (GPTP_MII_SWITCH_P=1), with the config's 100 Mb/s latency pair. "
                         "Not a shipping or lab image: refused with --write-rtl or --write-fragment, and on a board "
                         "without that PHY model")
    args = ap.parse_args()
    try:
        r = build(args.config, args.outdir, write_rtl=args.write_rtl,
                  write_fragment=(True if args.write_fragment else None),
                  placement=args.placement,
                  mii_live_switch=args.experimental_mii_live_switch)
    except ConfigError as e:
        sys.exit(f"CONFIG ERROR: {e}")
    n_planned = sum(1 for m in r["marks"] if m[1].startswith("planned"))
    print(f"[endstation_builder] {r['cfg']['name']}: "
          f"{len(r['cfg']['listeners'])}x{len(r['cfg']['talkers'])} AAF + "
          f"{'CRF' if r['cfg']['clocking']['crf_sink'] else 'no CRF'}, "
          f"{r['cfg']['interface']['kind']}, "
          f"{r['overlay']['descriptor_counts']['AUDIO_CLUSTER']} clusters "
          f"({r['cfg']['interface']['cluster_policy']}), "
          f"model_id {r['cfg']['entity']['entity_model_id']} "
          f"({r['cfg']['model_id']['source']}); "
          f"{n_planned} planned element(s); resources "
          f"{r['resource_estimate']['verdict']} "
          f"(worst {r['resource_estimate']['worst_category'].upper()} "
          f"{r['resource_estimate']['worst_pct']}%"
          + (", UPPER BOUND" if r["resource_estimate"]["upper_bound"] else "")
          + ")")
    for written in r["paths"].values():
        path = Path(written)
        print(f"  wrote "
              f"{path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    for warning in r["warnings"]:
        print(f"[endstation_builder] WARNING: {warning}", file=sys.stderr)


if __name__ == "__main__":
    main()
