# milan-fpga: IEEE 1722 / 1722.1 and Milan on FPGA

> A fully-FPGA **Milan-oriented AVB/TSN audio end-station**: a bare-metal RISC-V/LiteX
> softcore SoC with the entire TSN datapath in **vendor-neutral SystemVerilog fabric**, on
> an Alinx AX7101 (Artix-7). Evolving toward a 4-port AVB switch.

```sh
git clone https://github.com/kebag-logic/milan-fpga && cd milan-fpga
git submodule update --init third_party/verilog-axis protocol-processor gptp-processor
cd tb/verilator/tcam && make                           # ~5 s → RESULT: PASS
```

**Never seen this repo before?** → **[QUICKSTART.md](QUICKSTART.md)** — clone to a green
test run in 30 minutes, no FPGA and no bench access assumed. Want to know what this *is*
before installing anything? → **[docs/overview/ARCHITECTURE.md](docs/overview/ARCHITECTURE.md)**.

![System domain map — every module by layer](docs/SYSTEM_DOMAIN_MAP.png)

## Who are you?

Choose your current responsibility.

| Role | Start | Outcome |
|---|---|---|
| 🛠 Implementation developer | [Implementation guide](docs/guides/IMPLEMENTATION_DEVELOPER.md) | Safe product changes |
| 🧪 Verification developer | [Verification guide](docs/guides/VERIFICATION_DEVELOPER.md) | Independent test evidence |
| 🔌 System integrator | [Integration guide](docs/guides/SYSTEM_INTEGRATOR.md) | Correct boundary wiring |
| 📊 Project manager | [Management guide](docs/guides/PROJECT_MANAGER.md) | Evidence-based decisions |

The [documentation index](docs/README.md) lists current authorities.

The [glossary](docs/GLOSSARY.md) explains shared terminology.

![Documentation map — the four reading lanes by role](docs/DOC_MAP.png)

## What's proven on silicon

| Area | State |
|---|---|
| Milan v1.2 end-station (talker + listener) | internal conformance suite was **green on both boards** at the last measured round — read the control-plane note below before reading that as a current verdict |
| TSN datapath in fabric | MAC · 802.1Qav CBS · gPTP · AVTP/AAF/CRF · MAAP |
| Control plane in fabric | ADP · ACMP · SRP and a partial AECP/AEM surface, served by the pinned `protocol-processor` submodule. See the current boundary below |
| Media-clock servo | MMCM-DRP, analog loop **−83.9 dB** (converter floor) |
| Networking / boot | GMII MAC/PHY with fabric protocol/media ingress and egress · QSPI flash boot |
| Audio | I2S/TDM capture through fabric AAF packetize/render · live talker↔listener E2E |
| CPU / board | 1-hart VexiiRiscv RV32I bare-metal SoC · xc7a100t · DDR3 512 MB |
| Portability | no Xilinx primitives — machine-checked by the [Yosys/ECP5 flow](syn/yosys/README.md) |

> Those rows are **measurements on specific boards on specific dates**, not promises about
> your hardware. Superseded measurements remain in Git history; current findings
> live in [docs/findings/](docs/findings/README.md). Any quoted number is a dated snapshot.

### Current control-plane boundary

The shipping image runs the [Mark II](docs/ARCHITECTURE_HW_SW_SPLIT.md) split placement (#665 S13).
Its VERSION is `0x0003_0060`: major 3 marks a split image.

Bare-metal firmware runs ADP, ACMP, AECP, MAAP and SRP behind the packet mailbox.
AECP includes descriptor serving, unsolicited notifications and counter serving.

The all-fabric build stays built and gated behind `control.placement: all-fabric`.
It keeps VERSION major 2, `hdl/milan/KL_pp_shadow.sv` and the pinned `protocol-processor`.

Each function has one owner in either placement.
The processor is deleted only after the full qualification (NFR-SCOUT-02).

Framing, timestamps, ingress filtering and media remain in fabric.
The fabric gPTP plane owns gPTP today.
A move to the control CPU [waits for measurements](https://github.com/kebag-logic/milan-fpga/issues/884#issuecomment-8195246915) (#884).

Machine-checked status rows are defined by the
[Milan feature status ledger](docs/reference/MILAN_FEATURE_STATUS.md):

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `gateware.current-version` | `implemented` | `0x0003_0060` |
| `aem.served-command-set` | `implemented` | - |
| `aem.acquire-entity-refusal` | `not-supported` | - |
| `aem.mandatory-missing-set` | `implemented` | - |
| `stream-input.start-stop` | `implemented` | - |
| `stream-input.stopped-crf-observation` | `implemented` | - |
| `stream-format.set` | `implemented` | - |
| `stream-info.set-acc-lat` | `implemented` | - |
| `crf.media-clock-consumption` | `implemented` | - |
| `state.nonvolatile-persistence` | `partial` | - |
| `notifications.change-events` | `implemented` | - |
<!-- milan-feature-status:end -->

The current AECP implementation answers these operations with real behavior:

<!-- milan-feature-fact:served_aem_operations:start -->
- `READ_DESCRIPTOR`
- `ACQUIRE_ENTITY` with Milan's required `NOT_SUPPORTED` result
- `LOCK_ENTITY`
- `ENTITY_AVAILABLE` and `GET_CONFIGURATION`
- `SET_CONFIGURATION`
- `SET_STREAM_FORMAT` for both stream directions, with the running, supported-family
  and mapping-survival refusals, the value consumed by the served current format
  and the Stream Input acceptance filter (issue #67)
- `GET_STREAM_FORMAT`
- `SET_NAME` and `GET_NAME` for every generated named descriptor
- `SET_SAMPLING_RATE` and `GET_SAMPLING_RATE`
- `SET_CLOCK_SOURCE` and `GET_CLOCK_SOURCE`
- `SET_CONTROL` and `GET_CONTROL` for Identify
- `START_STREAMING` and `STOP_STREAMING` for Stream Input, completing at the
  binding-record commit, with stopped-CRF observation preserved (issue #97)
- `SET_STREAM_INFO` with Milan's one sub-command (MSRP_ACC_LAT_VALID), setting
  the presentation-time offset the AAF and CRF framers stamp (issue #67)
- `GET_STREAM_INFO`, `GET_AVB_INFO`, and `GET_AS_PATH` (the atomically
  published pathTrace, from its entry 0)
- `REGISTER_UNSOLICITED_NOTIFICATION` and `DEREGISTER_UNSOLICITED_NOTIFICATION`
- `IDENTIFY_NOTIFICATION` commands with the required `BAD_ARGUMENTS` result
- `GET_COUNTERS` for Stream Input, Stream Output, AVB Interface, and Clock Domain
- `REBOOT` of ENTITY 0, answered before the end station resets (processor #203; #787)
- `GET_AUDIO_MAP` for both stream-port directions
- `ADD_AUDIO_MAPPINGS` and `REMOVE_AUDIO_MAPPINGS`
- `GET_DYNAMIC_INFO` for the IEEE fixed-getter whitelist
<!-- milan-feature-fact:served_aem_operations:end -->

<!-- milan-feature-fact:served_mvu_operations:start -->
- Milan Vendor Unique `GET_MILAN_INFO`
<!-- milan-feature-fact:served_mvu_operations:end -->

Unknown and unimplemented operations still receive the correctly sized IEEE
1722.1 echo. Commands for another entity and incoming AECP responses are
silently discarded as required.

The descriptor image supply chain is also present. The named SoC build generates
`aem_desc.bin`, `aem_desc.json`, and `aem_desc.map` from the selected
configuration beside the bitstream. Deployment preflight binds that image to
the bitstream and writes it into the dedicated QSPI slot. At boot, bare-metal
firmware verifies the `AEMI` magic and generated CRC, copies the exact image to
the processor's descriptor-memory window, and enables the entity only after
that check succeeds.

This is still not a full Milan v1.2 implementation. These mandatory operations
are missing:

<!-- milan-feature-fact:missing_mandatory_aem_operations:start -->
None. Every operation Milan v1.2 mandates for this profile is served since
0x0002_0054 (the stream setters at 0x0053, name access at 0x0054).
<!-- milan-feature-fact:missing_mandatory_aem_operations:end -->

The processor accepts and stores clock-source and sampling-rate changes. The
clock-source selection now reaches the media plane's wrapper but nothing there
reads it yet, and the sampling rate is stored and readable over AECP without
being republished to the fabric at all.
Identify control is stored but the root indication remains tied low.
`GET_AVB_INFO` now consumes the selected owner's coherent GM, propagation-delay,
asCapable snapshot. The writable AAF admission bypass remains a deployment
hazard.
Saved state is only partly persistent: a binding survives a cold power cycle,
the scalar settings (configuration, sampling rate, stream formats, presentation
offset, clock source) are written and restored since processor pin `d352bbaa`
with their silicon cold-cycle proof still open, and channel maps and
user names are not persisted. This is a compliance blocker, not a
documentation-only limitation.
The Stream Input START/STOP path completes at the binding record (issue #97):
command success follows the record commit or the confirmed no-op, and a
stopped CRF sink keeps observing and counting while only timing consumption
and the restart echo gate. Since 0x0002_0055 every successful state-changing
command pushes its unsolicited response to the other registered controllers,
the Table 5.22 observed triggers (counters, AVB info, AS_PATH) are wired from
the fabric, and silent controllers are probed and deregistered (Milan 5.4.5.2
and 5.4.5.3, issue #69). Persistence stays with issue #70.
`GET_AS_PATH` follows the same owner selection. The product-default fabric
owner publishes pathTrace (IEEE 802.1AS-2011 10.3.10.2.1 d)): no entries
without a GM; otherwise up to eight identities from entry 0. A path trace TLV's
pathSequence is copied as received, its head included even when that head is
not the grandmaster, and thisClock is appended (FPGA-gPTP #85, #88), so an
explicit one-entry `[GM]` PathTrace is count two and an empty one is
`{thisClock}`. An Announce without the TLV writes no pathTrace, so the previous
one stays (FPGA-gPTP #87). The engine and wrapper commit the complete
count/entries atomically; software writes cannot forge them. The
verification-only option-OFF elaboration is deliberately ownerless: its GM,
parent, path and peer-delay publications are zero, sync/asCapable are zero,
and `tu` is one. Writes to the retained address-map slots are inert and cannot
manufacture live state. In the product build, count one is this station's own
path, `{thisClock}`, before a peer is elected and after it departs
(FPGA-gPTP #82). A GM change on a TLV-less Announce keeps the served path, so it
is silent for AS_PATH but remains live for AVB/GM duties. GM=0 publications,
inactive entry bytes, and identical republishes are silent. The response
snapshots its selected path before gathering entries, so an in-flight response
is wholly old and the next wholly new.

The dated evidence and exact gate results are recorded in
[the 2026-08-16 audit](docs/testing/MILAN_V12_AUDIT_2026-08-16.md). The register
interface is in [docs/reference/REGISTER_MAP.md](docs/reference/REGISTER_MAP.md).

## Prerequisites — by what you actually want to do

Everything is open-source **except the final Xilinx bitstream**. Package names are Arch; the
equivalents exist on any distro. Each tier *adds* to the one above it.

**Tier 1 · simulate + run every testbench** — no FPGA, no vendor tools, ~2 min to install:

```sh
sudo pacman -S --needed gcc make python python-yaml verilator git
git submodule update --init third_party/verilog-axis protocol-processor gptp-processor third_party/tsn-c-stack
```

Git must be 2.39.0 or newer: the sweep's post-merge containment self-test
uses `git patch-id --verbatim`, and an older Git is refused by name.

Verilator must be **≥ 5.050** — that is the CI pin, and CI builds it from source
at that tag rather than trusting a distro package, because 5.020 (Ubuntu 24.04)
cannot build four of the suites and 5.032 (Debian trixie) reads back zeros on six
`aecp` checks. The measured table is in
[Section 7 of docs/testing/TESTING.md](docs/testing/TESTING.md#7-known-gaps-kept-honest).
The protocol and gPTP processors are required by the datapath-level harnesses
and are fetched over anonymous HTTPS.
The remaining `external` submodule is not needed for this tier and may stay
uninitialised.
The processor architecture, compliance review, and SystemVerilog
implementation live at
<https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan>;
this repository pins that implementation rather than duplicating it.
A GitHub *"Download ZIP"* has no
submodule content, so the datapath testbenches will not build from a zip.

**Tier 2 · prove device portability (generic synthesis + Lattice ECP5)** — add:

| Tool | Install | Note |
|---|---|---|
| `yosys` | `pacman -S yosys` | in the Arch official repos |
| `sv2v` | **not in the Arch repos (AUR only)** — take the upstream prebuilt static binary from [github.com/zachjs/sv2v/releases](https://github.com/zachjs/sv2v/releases) and drop it in `~/.local/bin` | yosys cannot read SystemVerilog interfaces without it |

**Tier 3 · build a bitstream / run on hardware** — add:

| Tool | Install (Arch) | Needed for | Required? |
|---|---|---|---|
| `riscv64-elf-gcc` + binutils + newlib | `pacman -S riscv64-elf-gcc riscv64-elf-binutils riscv64-elf-newlib` | BIOS + firmware | ✅ to build gateware |
| `jdk17` + `sbt` | `pacman -S jdk17-openjdk sbt` | generate the VexiiRiscv/NaxRiscv core (SpinalHDL, in Scala) | ✅ to build gateware |
| `meson ninja cmake` | `pacman -S meson ninja cmake` | build tooling | ✅ to build gateware |
| Python 3 + the **LiteX venv** | the pins in `sw/litex/litex_pins.txt` plus `sw/litex/patches` -- see [Section 6 of QUICKSTART.md](QUICKSTART.md#6-track-3--build-a-bitstream-vivado) | SoC elaboration (LiteX/Migen, pinned git revisions) | ✅ to build gateware |
| **Vivado 2026.1** with Artix-7 | Xilinx installer | place & route → `.bit` | ⬦ **proprietary**; only to build a bitstream |
| `openFPGALoader` | `pacman -S openfpgaloader` | flash the board over JTAG | ⬦ only to flash hardware |

Prefer not to install anything? [`Containerfile.dev`](Containerfile.dev) pins tiers 1 and 2
exactly: `podman build -t milan-fpga-dev -f Containerfile.dev . && podman run --rm -v "$PWD":/work:z milan-fpga-dev`.

## Quickstart — copy/paste

```sh
# 1. clone and initialize required RTL and firmware submodules
git clone https://github.com/kebag-logic/milan-fpga && cd milan-fpga
git submodule update --init third_party/verilog-axis protocol-processor gptp-processor \
    third_party/lwSRP third_party/tsn-c-stack

# 2 · tier-1 toolchain, once (Arch shown — see Prerequisites for your distro)
sudo pacman -S --needed gcc make python python-yaml verilator git
python3 scripts/ci_rv32_sdk.py --destination ~/br-milan-rv32/host   # the RV32 compiler

# 3 · run a self-checking testbench: no vendor tools, about two CPU hours, exit 0 = PASS
make -C tb/verilator/milan_dp

# 4 · run the repo gates: no vendor tools (the lint one wants verilator)
python3 scripts/docs_check.py
python3 docs/traceability/gen_module_matrix.py --check
python3 sw/builder/test_builder.py       # compiles the firmware too: about 25 minutes
python3 scripts/lint_rtl.py --check      # RTL lint over all of hdl/, ratcheted

# 5 · build a real bitstream — needs the tier-3 toolchain + Vivado
python3 -m venv ~/litex-milan/venv && . ~/litex-milan/venv/bin/activate
python3 -m pip install -r sw/litex/litex_pins.txt -r sw/litex/platform_image_pins.txt   # pinned, not master
python3 scripts/ci_litex_env.py                     # the VexiiRiscv source LiteX pins
sw/litex/patches/apply.sh                           # the product patch series
export JAVA_HOME=/usr/lib/jvm/java-17-openjdk
python3 sw/litex/platform_image.py build configs/endstation_ax7101_1x1_tdm8.yaml   # the control firmware
sw/litex/build.sh ax7101                            # Vivado: ~/Xilinx2/2026.1/Vivado/settings64.sh
```

Every step starts at the root of the checkout. Step 5 needs neither 3 nor 4.

> ⚠️ Run builds from **any directory except** the litex-repos parent, or `import litex` resolves
> to the repo root (a namespace package) and `get_data_mod` fails.

The long form, with what is verified vs what needs a bench: [QUICKSTART.md](QUICKSTART.md).

## Run the tests

| Suite | Command | Needs |
|---|---|---|
| **All Verilator TBs** | `logs=$(mktemp -d); scripts/run_all_suites.sh "$logs"` | verilator ≥ 5.050, git ≥ 2.39.0 |
| One TB | `cd tb/verilator/<suite> && make` (exit 0 = PASS) | verilator |
| **RTL lint** over all of `hdl/` (ratcheted, ~10 s) | `python3 scripts/lint_rtl.py --check` | verilator (the CI pin) |
| Docs gate (links, wording, dead references; privacy scrub over every tracked text file) | `python3 scripts/docs_check.py` | python3 — **git optional** |
| Traceability no-drift gate | `python3 docs/traceability/gen_module_matrix.py --check` | python3 |
| End-station builder gates | `python3 sw/builder/test_builder.py` | python3 + pyyaml |
| Device portability | `cd syn/yosys && make && make ecp5` | yosys + sv2v |
| **BDD conformance suite** | `cd tests && behave -f plain` | `behave` (any venv; the `@tsn_gen` tier also wants `TSAGEN_DIR`) |

`ls tb/verilator/` is the authoritative suite list. Full map: [docs/testing/TESTING.md](docs/testing/TESTING.md).

## Build & flash a board

`sw/litex/build.sh ax7101` (or `arty`) →
`INSTALLED_BUILD=<exact-current-build> sw/litex/build.sh flash
ax7101:<target-builddir>`. The launcher live-reads QSPI to prove the installed
bitstream owner, preflights the complete target set, and selects the
direction-safe verified write order.

`sw/litex/build.sh ax7101` builds the shipping split image (#665). Its launch
needs the split's platform image at `sw/builder/out/<config>/ctrl_app.elf`.
`python3 sw/litex/platform_image.py build configs/<config>.yaml` links it and
puts it there, with a record of the config and the commit it was made of. The
launch is refused, with that command, when the image is missing or the record
does not fit; it does not see firmware edits that are not committed.
The split image boots its
control firmware from ROM
([boot sequence](docs/ARCHITECTURE_HW_SW_SPLIT.md#2-boot-sequence)), and its
UART reports VERSION `0x00030060`.

The picture is the all-fabric release flow
(`BUILD_PLACEMENT=all-fabric sw/litex/build.sh ax7101`, VERSION `0x00020060`),
which stays built and gated, with the load-bearing rules (matched
bitstream/layout/AEM, recovery):

![Build → Flash → Boot → Verify pipeline, all-fabric release](docs/BUILD_FLASH_BOOT.png)

Details: [docs/integration/BUILDING.md](docs/integration/BUILDING.md) ·
[docs/integration/QSPI_FLASHBOOT.md](docs/integration/QSPI_FLASHBOOT.md) ·
[docs/testing/TESTING.md](docs/testing/TESTING.md).

## Development

AI tools were used to help review and improve this project.
Architecture decisions, verification and testing are done by the maintainers.

## Credits

**Developers:** [Cemal Dogan](https://github.com/cemaldogann) · [Oguz Kahraman](https://github.com/OguzKahramn)
**Maintainer:** [Alexandre Malki](https://github.com/Mister-M-alt)

Licence: CERN-OHL-W-2.0 ([LICENSE](LICENSE)) · vendored third-party code and pins:
[THIRD_PARTY.md](THIRD_PARTY.md).

## Independence & support

This is an **independent open-hardware project**. It is not affiliated with,
sponsored by, or endorsed by any company; no commercial entity stands behind
it. Everything here — RTL, tooling, bench time, documentation — is built and
maintained by individual contributors in their own time.

The project **needs support and resources to keep moving**:

- **Contributors** — RTL/verification, bare-metal firmware, documentation.
  Start at [CONTRIBUTING.md](CONTRIBUTING.md); every open work item is a
  GitHub issue.
- **Hardware** — AVB/TSN switches, Milan-validated peer devices, FPGA boards,
  capture/tap gear for wire-truth testing.
- **Funding / lab access** — above all for an official compliance and
  interoperability test run, which no volunteer bench can substitute for.

If you or your organization can help with any of these, open a GitHub issue
or contact the maintainer.

## Product roadmap

From the current bench (protocol engine graded against the compliance
requirements, crossbars and clocking live) to a shippable Milan end-station.
Each phase's deliverables ride the big arrow. Dates re-baselined
**2026-09-01** (every phase shifted +1.5 months against the original plan)
and still assume the current cadence — this project runs on volunteer time,
so treat them as ordering, not promises.

```text
 2026-09..10        2026-10..11        2026-11..12        2026-12..2027-02    2027-Q2
    |                  |                  |                  |                  |
====\==================\==================\==================\==================\=========>
 P1 CLOSE THE       P2 STATE          P3 ROBUSTNESS      P4 COMPLIANCE          P5 PRODUCT      v1.0
    FABRIC             SURVIVAL          AS A GATE          PCB SPIN           HARDWARE     SHIP
    ROADMAP                                                                                  |
    - deterministic - AEM persistence - one-port link   - compliance test-house  - PCB bring-up ==>
      listener        raw-flash journal loss + return     run (Milan v1.2)   (TCXO, audio
      latency       - image: validate   proof (#394)    - 802.1AS            I/O, power)
      (setpoint law,  fabric ownership - temp-range       conformance      - EMC / safety
      0x002F)         no retired runtime timing signoff - PCB layout +     - factory
    - software DLL  - dual-slot QSPI  - 24 h soak         fab               provisioning
      (GM step        + golden image    + power-cycle   - redundancy        (MAC/EUI-64,
      re-base)      - field update      torture as        (Section 8)       serials, test
    - CRF sink        path              release gates     revisit, #394     fixture)
      followership                    - service-budget                    - TDM/I2S audio
      on silicon                        decision                            as supported
    - stream-clock                      (2nd hart?)                         endpoint I/O
      honesty (done, #389)                                                - config surface
    - ring one-grid                                                         + hardening
      (retire pb                                                          - user manual +
      override)                                                             support policy
    - stream restart
      latency (open,
      12 to 90 s)
```

The setpoint law's first landing was the I2S path in VERSION `0x0001_002F`
(the listener latency became a setpoint, not a midpoint); #386 carried the
same law onto the shipping TDM render path, and #632 replaced it there with
presentation at the timestamp: `KL_render_queue` puts every sample at its
interface's pins at its `avtp_timestamp`
([TIME_SYNC.md](docs/design/TIME_SYNC.md#listener-render-latency)).

Standing invariants across every phase: the ATDECC model stays authoritative
(no side-channel state), every closed bitstream is flashed and soaked, and
the desk suites + internal COMPLIANCE behave gates stay green at 100 % coverage.

> That hole is closed. The entity model is now readable on the wire: the
> protocol processor's AECP engine serves `READ_DESCRIPTOR` out of a DRAM
> descriptor image the build generates, and `tb/verilator/milan_dp`'s
> `[AECP-MODEL]` block proves it by walking **every** descriptor the generator
> emits and grading each answer against the model's own bytes. What is still
> open is the write side. See the mandatory gaps in
> [the dated audit](docs/testing/MILAN_V12_AUDIT_2026-08-16.md) and open GitHub issues.

### P1.5 — Conformance hardening (2026-08, rides P1)

An earlier clause-by-clause traceability review mapped the protocol-facing RTL
elements and identified twelve work packages. The original review page is now
marked obsolete because the 2026-08-13 control-plane substitution changed the
implementation boundary.

> **Most of this campaign was overtaken by the 2026-08-13 substitution**, and
> the AECP half of it has since been partly discharged. The RTL that carried
> these packages is deleted: the ADP, ACMP and SRP items are now the protocol
> processor's to satisfy. The processor's AECP uCPU serves **thirty-one** AEM
> opcodes plus MVU `GET_MILAN_INFO` as of VERSION `0x0055`, so some AECP rows
> below are closed and some are not, and the per-clause status is **not** kept
> here. [The dated audit](docs/testing/MILAN_V12_AUDIT_2026-08-16.md) records
> the exact evidence and remaining gaps. This table is kept
> only as the record of what the traceability review found. Do not read a row
> as work in flight against this tree.

| Order | Package | Issue |
|---|---|---|
| 1 | ACMP listener settled-state law (SRP coupling) | [#54](https://github.com/kebag-logic/milan-fpga/issues/54) |
| 1 | ACMP listener response/field laws | [#55](https://github.com/kebag-logic/milan-fpga/issues/55) |
| 2 | AECP stream-command law (STREAM_IS_RUNNING gates and siblings) | [#58](https://github.com/kebag-logic/milan-fpga/issues/58) |
| 3 | ACMP talker success-response field laws | [#56](https://github.com/kebag-logic/milan-fpga/issues/56) |
| 4 | ADP valid_time reset + advertise-timer restart | [#57](https://github.com/kebag-logic/milan-fpga/issues/57) |
| 5 | Unsolicited GET_COUNTERS coverage + rate law | [#60](https://github.com/kebag-logic/milan-fpga/issues/60) |
| 6 | Handshake-blind monitor taps + SRP rIn law | [#65](https://github.com/kebag-logic/milan-fpga/issues/65), [#63](https://github.com/kebag-logic/milan-fpga/issues/63) |
| 7 | AVTP version gate, media-clock-restart plumbing, CRF rounding | [#62](https://github.com/kebag-logic/milan-fpga/issues/62) |
| 8 | CRF counter widths | [#61](https://github.com/kebag-logic/milan-fpga/issues/61) |
| 9 | Departing-controller detection (Milan 5.4.5.3) | [#59](https://github.com/kebag-logic/milan-fpga/issues/59) |
| 10 | gPTP plane (increment reset, asCapable, latency split, AS_PATH) | [#64](https://github.com/kebag-logic/milan-fpga/issues/64) |
| 11 | SRP deep items (declaration gating, Domain adopt, CBS wire time) | [#63](https://github.com/kebag-logic/milan-fpga/issues/63) |

### P1.6 — Stream restart latency after an ACMP rebind (2026-08, OPEN)

Measured on silicon at VERSION 0x0040. A DISCONNECT_RX followed by a
CONNECT_RX on a listener sink returns SUCCESS immediately, but the talker
does not resume streaming for 12 to 90 seconds, and the delay **grows with
repeated reconnects** (three back-to-back cycles measured 12 to 21 s, then
over 16 s, then 57 to 97 s). A rebind should restart the stream in well
under a second.

Bounded by measurement, so the remaining search space is small:

- **Not the media clock lock.** MEDIA_LOCKED goes 0 to 1 in the same sample
  window the first PDU arrives, which is the Milan 5.3.8.10 first-valid-PDU
  law working correctly.
- **Not the stream table, format gate or RX filter.** The pre-match parser
  probe (`A_APRB_BASE` 0x8B4, the only view upstream of the stream-table
  match) freezes at the disconnect and does not advance until the stream
  resumes. No AVTP frame reaches the end station during the gap, so no
  matching decision is being made at all.
- **Not a late declaration from the fabric.** `A_LWSRP_CNT` 0x69C carries
  `{rx_pdus, tx_pdus}`, and our MSRP transmit rate more than triples within
  about 2 seconds of the CONNECT_RX, with receive rising in step.
- **Not the index-bus narrowing** in `KL_lwsrp_ctx.sv`: the row write is
  gated by `idx_ext_w`, which admits only `ctx_idx_i` in 1 to N_CTX_P-1, so
  the narrowed index cannot wrap.

The open lead is that MSRP settles at roughly 11 PDUs per second in both
directions during the gap, against a 2 to 3 per second baseline, for over a
minute without the stream starting. The engine's own refresh cadence is one
declaration per second (`JOIN_TIME_MS_C` 200 ms, every fifth JoinTime), so
that rate is not a converged MRP. `KL_lwsrp_ctx.sv` re-declares on every
received LeaveAll, which admits a re-declaration echo between the end
station and the bridge, but that is a hypothesis and not yet a finding.

**Blocked on instrumentation.** Separating our declaration contents from the
bridge and talker reaction needs MSRP attribute bytes off the wire. MSRP is
link local, so a workstation hanging off another bridge port cannot see the
exchange and only the in-line tap can. The present tap firmware exposes no
capture interface; replacing or reconfiguring that bench instrument is the
prerequisite for closing this item.

### P1.7 — Media clock lock (2026-08, OPEN, measured)

A listener receiving our stream slips **exactly one 48 kHz sample every
1.96 seconds**, forever, because nothing locks the two media clocks. That
is 10.65 ppm, an ordinary difference between two free-running crystals.
Audibly the tone is essentially perfect (residual −133.85 dB) for two
seconds, then one 50 ms window degrades by about 110 dB, on repeat.

Our arithmetic is not the problem: `media_tick_p` is a Bresenham
fractional-N divider whose residual error is zero, gPTP and the media
tick share one oscillator, and the wire alignment is byte-exact. The gap
is **steerability**. `media_tick_p` is a compile-time constant with no
adjust port, and the MMCM-DRP servo steers only the I2S front-end clock,
so today we cannot act as a media clock sink for the packet grid at all.

A better oscillator does not fix this; it only lengthens the interval
between clicks, because two independent clocks always drift. The fix is a
shared media clock (listener recovers from the stream, or CRF, or both
ends derive from gPTP) plus making the Bresenham remainder a register the
servo drives, which gives 0.01 ppm per LSB for a register and an adder.

Full evidence, the ruled-out list and the oscillator table:
[obsolete historical media-clock finding](docs/history/v1/findings/MEDIA_CLOCK_LOCK_0810.md).
