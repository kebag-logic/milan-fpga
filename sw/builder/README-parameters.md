# End-station builder parameters

`endstation_builder.py` turns one `configs/endstation_*.yaml` definition into
the product artifacts consumed by the SoC, protocol processor, firmware, and
verification gates.

The dynamic-map command and persistence claims are checked against the
[Milan feature status ledger](../../docs/reference/MILAN_FEATURE_STATUS.md):

<!-- milan-feature-status:start -->
| Feature ID | Status | Canonical value |
|---|---|---|
| `aem.served-command-set` | `implemented` | - |
| `soc.baremetal-profile` | `implemented` | - |
| `state.nonvolatile-persistence` | `partial` | - |
<!-- milan-feature-status:end -->

## Contents

- **[Pipeline](#pipeline)** — The generated artifacts and the single configuration source that feeds them.
- **[Product profile](#product-profile)** — The accepted RV32I bare-metal CPU, cache, and flash values.
- **[Platform shape](#platform-shape)** — The processor-memory reservation shared by configuration and gateware.
- **[Optional fabric blocks](#optional-fabric-blocks)** — The supported synthesis-time pruning switches and their dependencies.
- **[Audio and stream model](#audio-and-stream-model)** — Cluster policies, static and dynamic maps, and physical role-pool validation.
- **[Entity identity](#entity-identity)** — Model-ID derivation and the identity facts baked into the descriptor image.
- **[Reservation table and resource estimate](#reservation-table-and-resource-estimate)** — SRP validation and the pre-place capacity warning.
- **[Validation](#validation)** — Commands that check every configuration, generated artifact, recipe, patch, and elaboration.

## Pipeline

```
configs/endstation_<name>.yaml
  └─ endstation_builder.py
      ├─ soc_params.json
      ├─ aem_overlay.json
      │   └─ aem_desc.bin / aem_desc.json / aem_desc.map
      ├─ platform_shape.json
      ├─ gptp_ucode.hex
      ├─ lwsrp_table.json / lwsrp_table.svh
      ├─ build_plan.md
      └─ configs/generated/sweep_opts_<board>.sh
```

The named SoC build places the descriptor image beside the bitstream and binds
the pair by length, CRC32, SHA-256, CPU width, and parsed bitstream identity.

## Product profile

| Field | Accepted value | Meaning |
|---|---|---|
| `soc.software_profile` | `baremetal` | The single firmware contract. |
| `soc.cpu` | `vexiiriscv` | The cacheless product core. |
| `soc.xlen` | `32` | RV32I machine-mode execution. |
| `soc.cpu_count` | `1` | One firmware hart. |
| `soc.full` | `true` | Elaborate the complete bare-metal SoC (`--full`). |
| `soc.scala_args` | `[]` | No cache or supervisor-mode tuning. |
| `board.constraints.l2_bytes` | `0` | No CPU cache. |
| `board.constraints.milan_clk_hz` | `CPU_HZ` in [recipe.py](../../tb/verilator/nvm_capture_cpu/recipe.py) | Fixed Milan and bare-metal CPU clock; divergent values refuse. |
| `board.constraints.flashboot` | `none` or `baremetal` | No persistent image, or the bitstream/AEM pair. |

Unknown values and keys are rejected; there are no compatibility aliases.

## Platform shape

`platform:` supplies product identity, filtering posture, and the one memory
placement fact shared with gateware:

| Field | Type | Notes |
|---|---|---|
| `mac_address` | EUI-48 YAML string | Required, unicast, and nonzero. Colon and dash spellings remain valid. A set U/L bit builds with a warning on stderr: the address is locally administered, not IEEE-assigned ([#840](https://github.com/kebag-logic/milan-fpga/issues/840)). |
| `pp_mem_phys` | aligned address | Base of the protocol-processor descriptor window. |
| `rx_address_filter` | `promiscuous` | Existing reset/boot accept-all posture. `hardware` refuses with migration text. |

The emitted `platform_shape.json` is schema 2.x and contains only `pp_mem.phys`
and the builder-owned fixed extent, plus provenance metadata. Its real product
consumer is `milan_soc.py`, which derives `PP_DESC_BASE_P` and
`PP_RESP_BASE_P` from that reservation. All other SoC facts come from the SoC's
own generated headers; this artifact does not mirror them. Retired platform
keys fail as unknown input rather than acting as compatibility aliases.

## Optional fabric blocks

The remaining `board.features:` switches are synthesis-time prunes. They
default to present and emit a `--no-*` argument only when disabled.

| Key | Datapath parameter when pruned | Dependency |
|---|---|---|
| `media_clock_servo` | `MCSERVO_P=0` | Only valid with an internal media-clock source. |
| `latency_taps` | `LTAP_P=0` | May be pruned independently. |
| `maap` | `MAAP_P=0` | Refused with declared talkers; numeric scratch cannot allocate addresses. |
| `i2s_playback` | `I2SPB_P=0` | Cannot be pruned when the physical interface needs it. |
| `rx_mac_filter` | `RXFILT_P=0` | Hardware presence, independent of promiscuous boot policy. |
| `render_lpf` | `LPF_P=0` | Cannot remain when its render consumer is pruned. |

`fabric_gptp` has one product value, `true`. The builder emits
`--fabric-gptp`, generates the per-config microcode image, and records owner
`fabric` in the layout. A fabric-off elaboration is verification-only and is
not represented by a YAML configuration or launcher recipe.

## Audio and stream model

`audio_interface.cluster_mapping.policy` selects one of:

- `cluster-per-stream-channel`: use each stream's declared cluster count;
- `cap-at-interface`: cap clusters at the routed interface width; or
- `role-pools`: compose physical, pilot, loopback, and virtual sources.

Each listener and talker owns one stream port. Static ports own one map with
port-relative cluster offsets. Dynamic ports advertise zero maps and are
served by the live map engine. Every listener is dynamic under the Milan
profile; talkers may be consistently static or dynamic across the image.

`physical_channels.capture` and `physical_channels.render` state the channels
actually routed by the board. Role-pool widths and the `loopback_lane` fabric
fact are validated separately so the model cannot advertise a power-on source
that the built datapath cannot provide.

`audio_interface.cluster_mapping.fabric.input_loopback_lane` is a boolean,
default false. It enables a separate mapped input buffer and source bucket 6.
The approved dynamic shapes are 1x1 with eight physical render channels,
and 8x8 with one physical channel owned by input port 0.
The former has 16 input keys; the latter has 64 keys with port widths
`[9,8,8,8,8,8,8,7]`. Physical and loopback destinations are independent.
The new pool contains eight destinations at 1x1 and 63 at 8x8.
`loopback_lane` still selects the earlier bucket-5 implementation independently.
Omitting the new option and setting it false produce identical artifacts.
See [the input-buffer contract](../../docs/design/INPUT_MAPPED_LOOPBACK.md).

The split placement checks writable names against layout 3's declared NAME
capacity. The all-fabric placement checks its own 128-record backend limit.
The enabled 8x8 model needs 234 names. This does not enlarge either capacity
or authorize a firmware-memory allocation above the existing owner ledger.

Every AAF or CRF output requires `internal` in `clocking.media_clock_sources`.
Milan v1.2 5.3.3.6 requires its availability, not its selection.
`default_source: crf` remains valid with both sources available.
Input-only clock loading retains CRF-only support.
Empty source lists raise a named L6 refusal.
`input_stream` adds one INPUT_STREAM source per AAF listener (#629).
The builder emits the classes in one order: INTERNAL, CRF, then listener k.
So CRF is index 1 and listener k is index 2 + k where both lead.
`[internal]` remains valid.
Complete product configurations still require AAF listeners and talkers.

AAF declarations accept only AAF formats; CRF declarations accept only CRF.
Each declared AAF `formats` value must be a list.
Scalar strings, numbers, booleans, nulls and mappings refuse.
Omitting `formats` or declaring `[]` retains derived defaults.
Quote each hexadecimal list entry.
Milan v1.2 5.3.3.4 forbids mixing these families.
Both CRF directions require `0x041060010000BB80` (Milan 7.3.2, Table 7.1).
IEEE 1722.1-2021 Table 7-8 limits each list to 46 formats.
The limit includes derived listener family entries (Milan 6.4).

Every listener `buffer_length_ns` must be an integer, at least `2126000`.
The default equals this Milan v1.2 5.3.3.4 floor.
Values above `0xFFFFFFFF` exceed Table 7-8 and refuse.
Accepted values reach the descriptor without truncation.

Every Stream Output declares `presentation_time_offset_ns`, defaulting to `2000000`.
AAF uses `streams.talkers[]`; CRF uses `clocking.crf_output`.
Other factory values refuse under Milan v1.2 5.3.7.6.
Legal runtime SET_STREAM_INFO values override only their addressed output.
Generated firmware claims exactly the declared output count through MAAP.
AAF_CTRL and MAAP_CTRL reset neutral; firmware supplies active values.

## Entity identity

`entity.model_id_pin`, when present, wins. Otherwise a literal
`entity_model_id` is used or `hash-derived` folds the canonical model shape
under the vendor OUI, `entity.vendor_oui`. Instance-only fields such as the
station MAC, serial, and display name do not affect a hash-derived model ID.

Literal, pinned and hash-derived IDs reject zero and all ones.
A pin cannot hide an invalid literal.
Hexadecimal identity, destination and format values require YAML strings.
Quote `entity_id`, `entity_model_id`, `model_id_pin` and `srp.stream_dmac_base`.
Also quote `platform.mac_address`, `entity.vendor_oui` and `entity.entity_capabilities`.
Quote AAF `formats` entries, `clocking.crf_format` and `clocking.crf_output.format`.
Hexadecimal text is hex digits with an optional `0x` or `0X` prefix.
A single underscore may stand between two digits, as in `"0x001B_C50A_C100_0005"`.
For example, `"1234567890123456"` retains those hexadecimal digits.
The digit count, leading zeros included, must fit the field's width.
`entity.vendor_oui` holds up to 6 digits (an OUI) or 9 (an OUI-36), `entity.entity_capabilities` 8, `srp.stream_dmac_base` 12, and the identity and format fields 16.
Signs, leading or trailing whitespace, and leading, trailing or doubled underscores refuse.
YAML numbers and other non-strings receive a named quote instruction.
This includes octal, base-60 integers, booleans and explicit nulls.
A MAC is six two-digit hex octets with one `:` or `-` separator throughout, or twelve digits of hexadecimal text.
For example, `"020000000002"`, `"0x0200_0000_0002"`, `"02:00:00:00:00:02"` and `"02-00-00-00-00-02"` name the same MAC.
Short or unpadded octets such as `"0:2"` and `"2:0:0:0:0:2"`, mixed separators, and an underscore beside a separator refuse.
Unquoted `020000000002` and `10:20:30:40:50:02` refuse before YAML reinterpretation propagates.
The `hash-derived`, `mac-derived` and `maap` selectors remain supported.
Milan v1.2 5.3.3.1 reserves both endpoints for ENTITY.
Section 5.6.2 repeats this rule for ADPDUs.

The descriptor image bakes the derived entity ID, resolved model ID, stream
counts, capabilities, MAC, and clock identity. No runtime companion file
restates those values.

Schema 1.2 (the version the tracked configs declare) added the keys below.
Every one is optional and defaults to what every earlier image carried, so a
config that states none, including any 1.1 config, builds the same image byte
for byte. A name or locale is non-empty UTF-8 of at most 64 octets with no
NUL.

| Key | Default | Meaning |
|---|---|---|
| `names.configuration` | `Default` | CONFIGURATION object name. |
| `names.audio_unit` | `Audio Unit` | AUDIO_UNIT object name. |
| `names.avb_interface` | `AVB Interface 0` | AVB_INTERFACE object name. |
| `names.clock_domain` | `Clock Reference Format` | CLOCK_DOMAIN object name. |
| `names.control_identify` | `Identify` | IDENTIFY CONTROL object name. |
| `names.clock_sources.internal` | `Internal` | INTERNAL CLOCK_SOURCE name; refused unless the config offers `internal`. |
| `names.clock_sources.crf` | `CRF Clock` | CRF sink CLOCK_SOURCE name; refused unless the config offers `crf`. |
| `entity.locale` | `en-EN` | LOCALE `locale_identifier`. |
| `entity.vendor_oui` | `0x001BC5` | The vendor prefix a hash-derived model ID is folded under: a 24-bit OUI (up to 6 digits; the hash fills 40 bits) or a 36-bit OUI-36 (9 digits; the hash fills 28). |
| `entity.entity_capabilities` | derived | Verified only: must equal the ADP engine's `ADP_ENTITY_CAPS_C`. |

Names and the locale are not model-shape inputs, so they never move a
hash-derived model ID. `entity.vendor_oui` is part of the model ID by
construction: changing it re-identifies the entity, and every controller
cache keyed by the old ID misses. A pinned or literal model ID that carries
another prefix refuses the key, as does a value of 7, 8 or more than 9
digits, or one with the I/G bit of its first octet set. `entity.entity_capabilities` never chooses a
value: a declaration that differs from
`protocol-processor/hdl/adp/pp_adp_pkg.sv` is refused with that file and
line. `names.clock_sources.stream` names every per-listener Stream Clock
source; with several listeners each name gains ` <k>`, and must still fit.

Three descriptor fields are generator-owned and have no key: AVB_INTERFACE
`interface_flags` (`0x0007`) and `port_number` (the gPTP engine's
`OUR_PORTNUM_C`, `1` today, derived rather than stated), and the IDENTIFY
CONTROL's `reset_time` (`0` disables automatic expiry in shipping images).
[ENDSTATION_BUILDER.md](../../docs/ENDSTATION_BUILDER.md#3-config-schema--aem-descriptor-mapping)
section 3 rows 33a to 33c state why.

## Reservation table and resource estimate

`srp:` owns the emitted class-A reservation defaults and derived TSpec. The
builder requires startup VID 2 and fixed MRP timer assertions.
The timers are join 200, leave 5000, LeaveAll lower-bound 10000 ms.
Only derived TSpec and one interval frame are supported.
The build budget accepts 1 through 75 percent.
Numeric destination addresses, queue selection and max-frame bytes are legacy scratch.
Live reset admission bits remain distinct from firmware OR-3 boot policy.
[The leaf inventory](../../docs/ENDSTATION_BUILDER.md#3-config-schema--aem-descriptor-mapping) names every consumer.

Each build plan includes an approximate pre-place resource estimate. It is a
capacity warning, not a timing or placement result; final acceptance still
requires the configured synthesis and implementation sweep.

## Validation

```sh
python3 sw/builder/test_builder.py --require-elaboration
python3 scripts/check_sweep_shape.py
python3 scripts/check_baremetal_only.py --check
```

The builder gate checks every tracked configuration, generated shape, AEM
image, launcher recipe, patch series, and real `milan_datapath` elaboration.
