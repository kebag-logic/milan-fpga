# Processor descriptor ownership and evidence

This is the parent contract allocation for [#509][coordination].
Original measurements were recorded at `7eb3b0d4a6987fd2e93ffc3b5be125267df7f53a`.
The audit's processor pin was `990f96526bb89356c963a260ebbdcf2a77e6623a`.
F1-F4 and F6 enforcement reflects the assigned parent follow-ups.

The [assignment decision][decision] settles ownership, not implementation completeness.
Processor contract publication follows independent review in a separate change.
No ownership transfer relies on that unpublished processor change.

## Contents

- **[Ownership boundary](#ownership-boundary)** -- Separate shipping semantics from generic packing obligations.
- **[Rule matrix](#rule-matrix)** -- Name producers, consumers, checks, limits and existing owners.
- **[Five configuration measurements](#five-configuration-measurements)** -- Read actual offsets, counts, lengths and metadata.
- **[Boundary and invalid-change probes](#boundary-and-invalid-change-probes)** -- Distinguish demonstrated refusals from accepted invalid inputs.
- **[Identity reconciliation](#identity-reconciliation)** -- Trace advertised identity and retain generator-owned evolution debt.
- **[Follow-up allocation](#follow-up-allocation)** -- Bound remaining work without changing adjacent acceptance criteria.
- **[Reproduction](#reproduction)** -- Regenerate the evidence without changing deployment ownership.

## Ownership boundary

The parent owns shipping-model content and ADP metadata.
The processor owns the generic packed-image format and consumer.
Requirements [REQ-VER-03/04](../../REQUIREMENTS.md#8-verification-and-release-acceptance) remain applicable.

The parent must validate configuration-dependent semantic obligations.
These include identity evolution, AUDIO_UNIT layout and clock-source shape.
Since #661 the processor packer's default model lint checks the last two.
Both parent image emitters run it; gate 36b holds each to it.
ADP counts must represent maxima across supported configurations.

The processor retains generic structural validation duties.
These include image extents, directory structure and type/index consistency.
An allocated duty does not establish an implemented check.
The matrix identifies existing enforcement and remaining gaps separately.

Parent shipping checks are authoritative for generated model content.
Every parent AEM u32 pack rejects negative or overflowing values.
The shared `D.be32` encoder cannot silently truncate these fields.
Retained processor semantic checks provide defence in depth.
Generic packer checks remain authoritative for packed-image acceptance.
Neither layer's passing result proves every rule below.

The current parent emits one configuration per image.
It emits one AVB_INTERFACE, CLOCK_DOMAIN and AUDIO_UNIT.
Five product configurations do not make one five-configuration entity.
Cross-configuration claims require separate fixtures and implementation.

Processor dynamic-state counts come from that same descriptor census.
The builder emits them in `gen/adp_shape_defaults.svh`.
`milan_datapath.pp_shadow` forwards them through `KL_pp_shadow.u_pp`.
The [processor parameter inventory][integration-parameters] defines their consumers.

| Descriptor count | Generated constant | Parent parameter | Processor parameter |
|---|---|---|---|
| AUDIO_UNIT | `AEM_N_AUDIO_UNIT_C` | `N_AUDIO_UNIT_P` | `N_AUDIO_UNIT_P` |
| CLOCK_DOMAIN | `AEM_N_CLKDOM_C` | `N_CLK_DOM_P` | `N_CLK_DOMAIN_P` |
| CONTROL | `AEM_N_CONTROL_C` | `N_CONTROL_P` | `N_CONTROL_P` |

These parameters are explicitly bound, including CONTROL for IDENTIFY.
Milan v1.2 Section 5.3.3 requires these descriptor classes.
`B._overlay_document` constructs one of each unconditionally.
`A._entity_descriptors` emits their descriptor bytes unconditionally.
No configuration input removes them; zero is unreachable.
Therefore no new configuration refusal is needed for these counts.
The shape gate checks header, descriptor bytes and both bindings.
Its self-test rejects unbound, literal and swapped bindings.
Distinct synthetic counts also test the header derivation.

[integration-parameters]: https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/870ff88ad35bbd532244e4c7e6d7661b9f6e1366/docs/guides/integrator.md#integration-parameters

## Rule matrix

Rule labels refer to [processor memory-map section 3.1][memory-map].
`C` means construction; it is not a refusal.
`R` means a demonstrated input refusal.
`T` means a test comparison, not a production validator.

Source abbreviations below identify exact files and functions.
The consumer names identify the boundary relying on each rule.

| Rule and clause | Producer -> consumer | Authoritative enforcement and evidence | Supported boundary; open owner |
|---|---|---|---|
| L1: single parent, cardinalities; Milan 5.3.2 | Parent assembly -> processor descriptor store | Parent **C**: `A._entity_descriptors`, `_port_descriptors`, `B.cluster_layout`; **R**: `B.validate_cluster_minimum` refuses a resolved layout with a zero-cluster port of either direction as `STREAM_PORT_CLUSTER_MINIMUM` (#584); **T**: builder gate 6 `test_port_layout_invariants`, `test_stream_port_cluster_minimum`. No general parent-partition refusal. | Single AUDIO_UNIT/domain; generated contiguous pools. Changed output `base_cluster=0` still packs. [Processor #122][cluster-decision] retains F07.2's Milan 5.3.3.8 cluster minimum. Every tracked configuration meets it: since [#584][cluster-fix] each 8x8 STREAM_PORT_INPUT owns one cluster, and the 8x8 configuration declares no waiver. See [F5](#follow-up-allocation). |
| L2: dense indices and hierarchy ordering; IEEE 1722.1 7.2 | Parent directory -> processor index map/store | Processor **R**: `P._grouped_descriptors` rejects duplicates; `P._index_entries` rejects index gaps. Parent **C/T**: `A.two_level_directory`, `check_two_level`, generator self-test. | Density is checked per configuration/type. Parent multi-level ordering is constructed. Body/key consistency is enforced by the processor packer at `493e5e4b`; see [F7](#follow-up-allocation). [PP60][pp60] retains its published scope. |
| L3: Base formats, role presence and rate completeness; Milan 5.3.3.4, 6.3/6.4 | Parent stream declarations -> processor format tables and media fabric | Parent **R**: `B._streams` rejects an empty direction. **C**: `B.base_format_complete`; **T**: builder gate 29 `test_milan_base_formats_are_rate_complete`. | One configuration; listener Base-rate family completion. Talkers follow 6.3's separate obligation, not listener-wide family completion. Generic model lint remains [PP60][pp60]; multi-configuration claims untested. |
| L4: buffer floor, CLASS_A, format family, current membership, 46-format cap; Milan 5.3.3.4, IEEE Table 7-8 | Parent descriptor constructors -> processor and media consumers | Parent **C**: `D.d_stream`, `A._entity_descriptors` set CLASS_A, use first format as current, and emit Table 7-8. **T**: gate 29 checks shipped formats. `B._stream_buffer_ns` refuses listener declarations below the Milan floor or above UINT32_MAX. `B._validate_stream_formats` checks the final 46-entry cap and AAF/CRF family; `_crf_format` checks both Milan CRF words. Generic processor model lint remains open. | All shipped inputs use 2,126,000 ns; format lists have one or two entries. Buffer declarations outside 2126000..0xFFFFFFFF now refuse (#574). CRF-word, mixed-list and 47-entry declarations now refuse (#575). [PP60][pp60], [F2/F3](#follow-up-allocation). |
| L5: stable physical-port index across configurations; Milan 5.3.3.5 | Parent AVB_INTERFACE -> processor/ADP interface selection | Parent **C**: `D.d_avb_interface` emits descriptor index 0. **T**: builder gate 37 checks its physical port_number against the gPTP declaration. Processor density is only supporting evidence. | One physical interface and configuration. Port_number is 1; descriptor index is 0. No cross-configuration mapping refusal is claimed. [PP60][pp60]. |
| L6: one INPUT_STREAM per CRF input and per AAF input (#629), in class order INTERNAL, CRF, AAF; INTERNAL with outputs, at least one source per domain, identity list, restricted gPTP chain; Milan 5.3.3.6 (a minimum), 7.5; IEEE 1722.1-2021 7.2.32 and Table 7-141 (an unlisted index is BAD_ARGUMENTS), 7.4.23.1 (a failed response carries the current index) | Parent source rows/domain -> processor SET_CLOCK_SOURCE range check | Parent **C**: `B._overlay_clock_sources` emits the class order of #629 D1 and `D.d_clock_domain` the identity list `[0..1+N]`. **R/T**: `_load_clocking`, gate 33 grade the class order, refuse CRF without its sink and refuse a dropped source. `B._validate_output_clock_sources` requires INTERNAL when any AAF/CRF output exists (#576). Empty source lists receive a named L6 `ConfigError`. **R/T**: the processor packer's default model lint (processor PR #144; 07 section 3.1 L6) refuses a list at another offset than 76 or other than the identity list. Builder gate 36b holds both `B._entity_model_image` and `G.build_desc_image` to it (#577). #661 retired the parent's duplicate packed-byte check. | INTERNAL, one CRF input source and one source per AAF input ship (#629: INTERNAL 0, CRF 1, AAF input k at 2 + k). The loader admits INTERNAL, CRF and `input_stream`, so the non-redundant single-interface gPTP-as-media-clock arm is unreachable. Reversed, gapped and duplicate lists are each refused as `L6 domain-source-identity`. CRF-only configurations with outputs refuse. [PP60][pp60], [PP89][pp89], [F4/F6](#follow-up-allocation). |
| L7: dynamic input maps, output uniqueness, mono clusters; Milan 5.3.3.7-.9; IEEE 7.2.19 | Parent ports/maps/clusters -> processor maps and media crossbars | Parent **R**: `B._streams` rejects static listener maps; `M._map_duplicate_rule` rejects duplicate output stream/channel targets. **C**: `D.d_audio_cluster` fixes channel_count=1. Generator self-test supplies negative controls. | Parent checks map indices and cluster bounds before packing. Stream-channel width deviations are recorded, not refused (`M._map_row_bounds`); shipping arty_current carries six, owned by [F8](#follow-up-allocation). Packer accepts static input-map fields, duplicate mapping bytes and channel_count=2. Generic semantic coverage remains [PP60][pp60]; repaired self-test belongs to [#464][selftest]. |
| L8: IDENTIFY at one stable index; Milan 5.3.3.10 | Parent CONTROL/ADP CSR -> processor control lookup | Parent **C**: `D.d_control_identify`, `A._entity_descriptors` emit IDENTIFY[0]. `milan_csr.sv` resets ADP_IDX0 to zero; its upper half drives `identify_index_i`. **T**: gate 37 grades reset_time, not general IDENTIFY/CSR consistency. | Single configuration; no general missing/wrong CONTROL refusal. Packer accepts control_type=0. [PP60][pp60]; closed reset-time repair stays closed. |
| L9: valid model identity and evolution; Milan 5.3.3.1/5.6.2 validity, 5.3.1 evolution; IEEE 6.2.2.8, Table 7-2 | Parent model hash/identity join -> ENTITY bytes, firmware and ADP inputs | Parent **C**: `B.model_shape`, `derive_model_id`, `J.identity_from_overlay`, `apply_identity`. **T**: gates 8/28 compare hashes and packed identity. `B._model_id` refuses zero/all-ones literal, pinned and resolved hash identities; declaration tests compare packed ENTITY and ADP firmware constants. | Zero/all-ones declarations are refused; generator-only reset_time changes retain a hash-derived ID. Evolution belongs to [#495][residue]/[PP38][pp38]; validity is enforced by [F1](#follow-up-allocation). |
| L10: offset 144, count 1..8, full words, length=144+4N, current-rate membership; IEEE 7.2.3/7.4.21.1; Milan 5.3.3.3 | Parent AUDIO_UNIT -> processor SET_SAMPLING_RATE immediate-address walk | Parent **R**: `B._load_clocking` rejects >8 and duplicates; gate 36a proves distinct ninth-entry refusal. **C**: `D.d_audio_unit` emits offset/length. **R/T**: the processor packer's default model lint (07 section 3.1 L10) checks offset, count, full-word extent and a listed current rate. Builder gate 36b holds both `B._entity_model_image` and `G.build_desc_image` to it (#577). #661 retired the parent's duplicate packed-byte check. | Shipped N=1 or 3. Eight-entry loader acceptance does not widen `S.spec_from_overlay`'s 48/96/192 kHz restriction. The lint refuses offset, empty/excess count, missing/partial and extra words, and unlisted current rates. Packer acceptance with the lint off remains insufficient. [#478][rate-bound] remains closed; [PP89][pp89] closed with that lint. |
| ADP maxima; Milan 5.3.3.1, IEEE Table 7-2 | Parent `B.adp_shape`/overlay -> generated header, ENTITY bytes and processor ADP | Parent **C**: common stream counts feed all three paths. **T**: `scripts/check_entity_shape.py --self-test` and builder gate 28 compare artifacts. `J` bakes the same metadata into ENTITY. | One configuration, so its count is its maximum. Packer accepts incorrect ENTITY counts. No two-configuration maximum calculation/refusal is claimed. [PP39][pp39]; future parent multi-configuration delivery remains a prerequisite. |

| Source | Path and relevant responsibilities |
|---|---|
| B | [endstation_builder.py](../../sw/builder/endstation_builder.py): configuration validation, model identity, overlays and ADP shape |
| G | [milan_soc.py](../../sw/litex/milan_soc.py): deployed-image emission before CRC binding and writing |
| D | [aem_descriptors.py](../../avdecc/aem_descriptors.py): descriptor field layouts |
| A | [aem_assemble.py](../../avdecc/aem_assemble.py): descriptor tree, directory and validation tables |
| M | [aem_maps.py](../../avdecc/aem_maps.py): per-port bounds and configuration-wide output uniqueness |
| S | [aem_specs.py](../../avdecc/aem_specs.py): overlay-to-model restrictions |
| J | [gen_aemi_image.py](../../avdecc/gen_aemi_image.py): identity, names and processor packing join |
| P | [pinned processor packer][packer]: `build`, `_grouped_descriptors`, `_index_entries`, `_index_runs`, `_check_name_binding` |
| Tests | [test_builder.py](../../sw/builder/test_builder.py), [gen_aem_store.py](../../avdecc/gen_aem_store.py), [check_entity_shape.py](../../scripts/check_entity_shape.py) |
| CSR | [milan_csr.sv](../../hdl/common/csr/milan_csr.sv): ADP_IDX0 reset and IDENTIFY index connection |

## Five configuration measurements

Names below abbreviate `configs/endstation_<name>.yaml`.
All offsets and lengths are decimal bytes.
The receipt includes every descriptor's absolute image offset and stride.

| Configuration | Descriptors | Image bytes | STREAM_INPUT / OUTPUT | Port input / output | Clusters / static maps | ADP sources / sinks |
|---|---|---|---|---|---|---|
| arty_current | 32 | 5792 | 2 / 1 | 1 / 1 | 16 / 1 | 1 / 2 |
| arty_4x4 | 64 | 10112 | 5 / 5 | 4 / 4 | 32 / 4 | 5 / 5 |
| arty_8ch | 96 | 15360 | 5 / 5 | 4 / 4 | 64 / 4 | 5 / 5 |
| ax7101_1x1_tdm8 | 41 | 7352 | 2 / 2 | 1 / 1 | 25 / 0 | 2 / 2 |
| ax7101_8x8 | 116 | 18288 | 9 / 9 | 8 / 8 | 72 / 0 | 9 / 9 |

Every ENTITY is 312 bytes; configurations_count/current_configuration are `1/0`.
CONFIGURATION uses count offset 74, eight entries, length 106.
Its entries are AUDIO_UNIT, STREAM_INPUT, STREAM_OUTPUT, AVB_INTERFACE,
CLOCK_DOMAIN, CLOCK_SOURCE, CONTROL and LOCALE.
All singleton counts are one; CLOCK_SOURCE count is two.

| Configuration | AUDIO_UNIT image offset | Rate offset / count / length | Rate words, decimal | CLOCK_DOMAIN image offset | Source offset / count / length |
|---|---|---|---|---|---|
| arty_current | 712 | 144 / 3 / 156 | 48000, 96000, 192000 | 3920 | 76 / 2 / 80 |
| arty_4x4 | 712 | 144 / 1 / 148 | 48000 | 6768 | 76 / 2 / 80 |
| arty_8ch | 712 | 144 / 1 / 148 | 48000 | 9968 | 76 / 2 / 80 |
| ax7101_1x1_tdm8 | 696 | 144 / 1 / 148 | 48000 | 4840 | 76 / 2 / 80 |
| ax7101_8x8 | 696 | 144 / 1 / 148 | 48000 | 11872 | 76 / 2 / 80 |

Every rate word has pull=0; current rate is 48000.
Every domain's source list is exactly `[0,1]`.
CLOCK_SOURCE[0] is INTERNAL, located at CLOCK_SOURCE[0].
CLOCK_SOURCE[1] is INPUT_STREAM, located at the CRF input.
That input index is respectively 1, 4, 4, 1, 8.
Each source descriptor is 86 bytes.

| Descriptor class, every configuration | Count/offset/length and other decoded fields |
|---|---|
| AAF STREAM_INPUT | Two formats at 138; length 154; redundant_offset=154; R=0; timing=0; flags=0x0003; buffer_length=2126000 |
| AAF STREAM_OUTPUT | One format at 138; length 146; redundant_offset=146; R=0; timing=0; flags=0x0002 |
| CRF INPUT/OUTPUT | One format at 138; length 146; flags=0x0003; only `0x041060010000BB80`; no CRF output on arty_current |
| AVB_INTERFACE | Index 0; length 102; port_number=1; number_of_controls=0 |
| CONTROL | Index 0; length 113; values_offset=104; type=`0x90E0F00000000001`; reset_time=0 |
| AUDIO_CLUSTER | Length 90; channel_count=1 |
| STREAM_PORT_INPUT/OUTPUT | Length 20; input maps=0; all base/count pairs decoded in the receipt |
| AUDIO_MAP | Offset 8; arty_current: 8 rows, length 72; arty_4x4: 4 rows/map, length 40; arty_8ch: 8 rows/map, length 72 |

All stream current_format values equal their first listed format.
Listener AAF lists include the 48 kHz family-completing ut entry.
ADP capabilities are `0x4001/0x4801` for arty_current, talker/listener.
Every other configuration uses `0x4801/0x4801`.
ENTITY capabilities are `0x0000C588` in all five images.

Each 8x8 input owns one cluster since parent [#584][cluster-fix].
The processor's F07.2 diagram requires a `1..*` minimum.
The [processor #122 disposition][cluster-decision] retains that Milan 5.3.3.8 requirement.
Dynamic mapping permits zero maps, not zero clusters.
Port 0's cluster is the first TDM render channel, backed by the render lane.
Ports 1-7 each own one `Unrouted S<p>` cluster with no render projection.
The builder refuses a zero-cluster port by name, `STREAM_PORT_CLUSTER_MINIMUM`.
The 8x8 configuration's L1 waiver is removed: every input port passes the check.
No input cluster is backed by the loopback lane, which the 8x8 does not build.
Port 0's TDM32 slot 0 stands for the owner's first TDM8 channel.
The owner approved both points on #584 ([D8](../ENDSTATION_BUILDER.md#d8--role-named-88-port-model-per-platform-cluster-pools-pilot-cluster-loopback-lane)).

The shipping `arty_current` image retains six static-map coherence deviations.
They map channels 2..7 against a stereo output format.
[#464][selftest] repaired their fixture indices, not their product policy.
[F8](#follow-up-allocation) owns their remaining product-policy disposition.
They do not become resolved through this ownership audit.

## Boundary and invalid-change probes

Each mutation starts from a fresh accepted input.
Packer acceptance also verifies the mutated bytes survive packing.
The later audit table records original measurements.
Processor acceptance remains distinct from subsequent parent shipping checks.

Parent #577 checks both descriptor-image emitters.
`B._entity_model_image` returns packed bytes for tests and audits.
`G.build_desc_image` returns packed bytes for deployment.
Both pack through the processor's `build()`, which lints the model by default.
The SoC then CRC-binds those bytes into firmware constants.
It writes those same bytes beside the bitstream.
The [round-two decision][image-boundary-decision] defined this enforcement boundary.
It was first enforced by a parent checker on the packed bytes.
#661 retired that checker as a duplicate of the processor lint (processor PR #144).
The ordinary builder CLI emits the overlay, not the image.
The loader and model constructors supply no expected field values.
The lint reads each descriptor's offset, count and contents from its bytes.
It requires the CLOCK_DOMAIN list at 76, per Table 7-61, as the identity list.
It requires the AUDIO_UNIT list at 144, at most 8 words, and length `144 + 4N`.
Current-rate membership compares complete words, including pull bits.

Builder gate 36b plants faults after successful configuration loading.
Each accepted fault reaches the packed bytes unchanged.
Each refused fault is named by the lint check in the table.
One/eight-rate and one/two-source controls pass through both emitters.
SoC tests execute its source function without elaboration dependencies.
Only the overlay-path lookup is substituted.
Eight-rate acceptance is structural, without widening overlay conversion.
All five shipping configurations pass without image changes.

| Packed-image case | Named result |
|---|---|
| Rate offset/count/length `144/1/148`, `144/8/176` | Accepted; eight-entry fixture includes a full pull-bearing word |
| Source lists `[0]`, `[0,1]` | Accepted |
| Rate offset 143 | `L10 rate-offset` |
| Nine complete rate words, declared count 9 | `L10 rate-count` |
| No rate words, declared count 0 | `L10 rate-empty` |
| Current rate absent, including a pull-bit mismatch | `L10 current-rate` |
| Current rate last, or matching pull-bearing current rate | Accepted |
| Declared count 2, one complete rate word | `L10 rate-length` |
| One-rate descriptor one byte short | `L10 rate-length` |
| One-rate descriptor one word too long | `L10 rate-length` |
| Source lists `[1,0]`, `[0,2]` and `[0,0]` | `L6 domain-source-identity` |
| Incomplete AUDIO_UNIT or CLOCK_DOMAIN fixed fields | `L10 rate-count` / `L6 domain-source-count` |
| Empty source list | `L6 domain-source-count` |
| Source offset 70, or padded list at offset 78 | `L6 domain-source-offset` |
| Source list extending beyond descriptor | `L6 domain-source-length` |
| Configuration without its AUDIO_UNIT, either emitter | `L1 audio-unit-for-aaf` |
| Configuration without its CLOCK_DOMAIN, either emitter | `L1 required-type` |

The image header and index rows are the packer's generic format.
The processor owns that format, as the ownership boundary states.

The same committed test fails if either emitter switches the lint off.
These checks preserve #478's separate loader acceptance boundary.

| Layer and rule | Accepted control or boundary | One invalid change | Measured result |
|---|---|---|---|
| Parent loader, L3 | One listener in arty_current | Empty listener list | Refused: `needs at least one listener stream` |
| Parent loader, L7 | Dynamic input map | Set input map_mode to static | Refused for Milan dynamic-input requirement |
| Parent map validator, L7 | Distinct output channels can share a cluster | Repeat output stream/channel with a different cluster | Refused by `_map_duplicate_rule`, IEEE 7.2.19 |
| Parent loader, L10 | Eight distinct unsorted entries, current rate last | Add a distinct ninth entry | Refused for the eight-entry L10 walk bound |
| Parent loader, L10 | Distinct entries | Duplicate 48000 | Refused for duplicate entries |
| Overlay conversion | Shipping one/three-rate lists | The eight-entry loader fixture includes 44100 | Refused for unsupported sampling rates; not an L10 refusal |
| Processor L2 | Dense metadata indices `[0,1]` | Change index 1 to 2 | Refused for density |
| Processor directory | One row per key | Duplicate ENTITY row | Refused for duplicate descriptor |
| Processor name binding | ENTITY name matches name table | Change its first inline name byte | Refused for disagreement with name-table entry |
| Processor generic extent | Opaque descriptor length 576 | Length 577 | Refused for line-buffer size |
| Processor L10 | Offset/count/length `144/8/176` | `144/9/180`, offset 143, count/extent mismatch, or one byte short | Each accepted; no semantic refusal |
| Processor L6 | Source list `[0,1]` | List `[1,0]` | Accepted; no membership-shape refusal |
| Processor L4 | Buffer 2126000; 46-entry size 506 | Buffer 2125999; 47-entry size 514 exceeds the 2021 cap | All accepted; missing semantic refusal remains [PP60][pp60] defence-in-depth debt |
| Processor L1/L2/L7/L8/L9/ADP | Pristine shipping document | Shared cluster block; mismatched wire type/index; static input map; duplicate output target; two-channel cluster; non-IDENTIFY type; invalid ID; wrong counts | Each accepted; see individual receipt rows |

These probe results describe the recorded audit pin.
F7's body/key probes are refused from processor `493e5e4b`.

The synthetic size boundaries establish only the named structural property.
Their rate/format lists do not establish supported media operation.
No multi-configuration validity or maximum-count refusal is claimed.

These reachable parent YAML probes now demonstrate the F1-F4 refusals:

| Rule | Single changed input | Loader / generated image |
|---|---|---|
| L4 | buffer_length_ns=2125999 | refused by `_stream_buffer_ns` / not generated (#574) |
| L4 | CRF word `0x041060010000BB81` | refused by `_crf_format` / not generated (#575) |
| L4 | 47 AAF output format entries | refused by `_validate_stream_formats` / not generated (#575) |
| L4 | AAF output list also contains CRF | refused by `_validate_stream_formats` / not generated (#575) |
| L6 | Sources `[crf]`, default_source=crf, outputs retained | refused by `_validate_output_clock_sources` / not generated (#576) |
| L9 | model_id_pin=0 or all ones | refused by `_model_id` / not generated (#573) |

These variants are not the five tracked shipping inputs.
The original audit accepted these invalid variants.
The assigned parent follow-ups now refuse them before generation.

## Identity reconciliation

`model_shape()` hashes configuration fields with `AEM_LAYOUT_REV`.
The default vendor prefix is `0x001BC5`.
A valid explicit pin overrides that hash.
Neither a pin nor a hash sees the emitted descriptor bytes, so builder gate 40 compares them with a ledger (#981).
`_model_id()` now rejects both endpoint values after numeric-width validation.
Literal, pinned and resolved hash identities share this refusal (#573).
A pin cannot shadow an invalid literal.
Hexadecimal identities, `srp.stream_dmac_base` and format words require YAML strings.
Quote these values; an optional `0x` prefix and single underscores between digits are accepted.
Numbers and other non-strings receive a named `ConfigError`: quote them.
String digits retain their hexadecimal value before field-specific validation.

The shipping identities are listed below, one row per tracked configuration.
[`model_id_ledger.py`](../../sw/builder/model_id_ledger.py) writes the table from [`model_ids.json`](../../sw/builder/model_ids.json), and gate 40 refuses a table that does not restate the build.
The structure digest is the SHA-256 of every packed descriptor, with the fields IEEE 1722.1-2021 6.2.2.8 excludes masked.
The masks are `MASKS` in that module, read from the clause as [ENDSTATION_BUILDER.md](../ENDSTATION_BUILDER.md) records it.
The board-derived entity_id and AVB_INTERFACE clock_identity are masked beside the clause's mac_address.

| Configuration | ENTITY entity_model_id | Source | Structure SHA-256 (first 16) |
|---|---|---|---|
| arty_4x4 | `0x001BC5D06F272F67` | hash | `41500912546e2ba0` |
| arty_8ch | `0x001BC5937F02FFB3` | hash | `04847f5ec4a83bf3` |
| arty_current | `0x001BC50AC1000006` | pin | `ad5806b27a2a5f93` |
| ax7101_1x1_tdm8 | `0x001BC55164069A22` | hash | `2d30170bef3b9d29` |
| ax7101_8x8 | `0x001BC5ECABAAE754` | hash | `6813aed137a16d86` |

Gate 40 refuses a structure digest that moves while its configuration's id stays.
It also refuses an id the ledger retires or reserves, so a rotated id is new.
A hash-derived id rotates through `AEM_LAYOUT_REV`; a pin or a literal rotates in its configuration.
`--write` records a rotation and moves the replaced id to the retired list.
It refuses to record a structure change under an unchanged id.

`overlay_adp_block()` derives identity from the same resolved configuration.
`identity_from_overlay()` supplies MODEL_ID and the ADP metadata fields.
`apply_identity()` fills those spans before the processor packs them.
The generated firmware constants program the same identity into ADP.
Builder gate 28 compares packed fields with their declared authorities.
Its existing loop covers four configurations; this audit decodes all five.
That additional measurement does not repair its [#495][residue] coverage residue.

Generator-owned fields do not automatically enter `model_shape()`.
The audit changes IDENTIFY reset_time from 0 to 3 in memory.
It reloads the configuration while that change is active.
A control includes IDENTIFY bytes in the identity hash.
The audit refuses evidence unless that control changes packed identity.
Integrity refusals also remain active under optimized Python.
On arty_4x4, image byte 6741 changes; the ID remains unchanged.
The unchanged ID is `0x001BC557FC6ABBC8`, including packed ENTITY bytes.
This reproduces the existing [#495][residue]/[PP38][pp38] evolution residue.

| arty_4x4 image | SHA-256 |
|---|---|
| Original | `1b288e13ccbf03410c593a53bc22f4a68e3d289eef8a7f907e63bc98a51415ff` |
| reset_time mutation | `bb036e26ddb773e5b0e59f92dbd2d0eed0ce7793fcca5175cedd657996f50562` |

The mutation is evidence of incomplete identity coverage.
It neither restores old behavior nor reopens the reset-time repair.
Unused tracked ROM snapshot drift also remains with #495.

## Follow-up allocation

Parent issues #573 through #577 implement F1-F4 and F6 below.
[#509][coordination] retains the remaining bounded follow-up records.
Existing processor issues retain their published scope and acceptance criteria.

| Record | Owner and bounded remaining work | Required discriminating evidence |
|---|---|---|
| F1 (#573) | Enforced by `B._model_id` for literal, pinned and resolved hash IDs. Evolution remains with #495 and [PP38][pp38]. | Declaration tests accept legal IDs, refuse both endpoints on both inputs, and compare packed ENTITY/ADP identity. Removing the endpoint guard fails the tests. |
| F2 (#574) | Enforced by `B._stream_buffer_ns` on every listener declaration. Coordinates [PP60][pp60] L4. | Declaration tests pack 2126000 and 0xFFFFFFFF unchanged at every listener index. They refuse 2125999, 2^32 and 2^32+2125999. Removing either bound fails. All five images remain unchanged. |
| F3 (#575) | Enforced by `B._validate_stream_formats` and `_crf_format`. Coordinates [PP60][pp60] L3/L4. | Both directions accept legal families and 46 final entries. Declaration tests independently refuse count overflow, mixed families and altered CRF words. Removed-check mutants fail. |
| F4 (#576) | Enforced by `B._validate_output_clock_sources` for every AAF/CRF output. Coordinates [PP60][pp60] L6. | Declaration tests accept INTERNAL+CRF with either selected. CRF-only outputs refuse; removed-check mutants fail. Input-only clock loading remains supported; full YAML still requires both AAF directions. |
| F5 | [Processor #122][cluster-decision] retains F07.2's Milan 5.3.3.8 minimum. Parent [#584][cluster-fix] corrected D8's zero-cluster 8x8 input pools: one cluster per input port, port 0's the first TDM render channel and the rest unrouted. | Every input port owns at least one cluster; the builder refuses a zero-cluster port by name and the 8x8's L1 waiver is gone. |
| F6 (#577) | Enforced by the processor packer's default model lint ([PP89][pp89], processor PR #144) inside `build()`, which `B._entity_model_image` and `G.build_desc_image` both call. The deployed bytes are packed from a linted model before writing or firmware CRC binding. #661 deleted the parent's duplicate packed-byte checker, `aem_image_checks.py`. | Builder gate 36b accepts one/eight rates and identity lists through both emitters. It requires the lint's named refusal for offset, count, count/extent, partial/extra words, reversed/gapped/duplicate sources, zero rates, unlisted current rates and source offset. A configuration without its AUDIO_UNIT or CLOCK_DOMAIN is refused as `L1 audio-unit-for-aaf` or `L1 required-type`. Either emitter switching the lint off fails. All five configurations pass. #478 loader scope remains unchanged. |
| F7 | Body/key refusal is enforced by the processor packer at `493e5e4b`, adopted through `16be6768` in #580. This is separate from [PP60][pp60]'s published acceptance. | Processor `protocol-processor/tb/desc_store/test_gen_desc_image.py` retains a legal pair and independently rejects mismatched body type and index through `build()` and the CLI. |
| F8 | Parent static-map product-policy follow-up. Disposition the six shipping arty_current stream-channel width deviations. Record a clause-backed policy and implement matching image validation and model changes. [#464][selftest] remains closed. | Decode AUDIO_MAP[0] channels 0..7 against stereo STREAM_OUTPUT[0]. Preserve a legal in-range control; detect each channel 2..7 deviation. Demonstrate the chosen policy with positive/negative image fixtures and matching shipping bytes. |
| Existing L1/L2/L3/L5/L7/L8 debt | [PP60][pp60], with parent semantic allocation above. Generic metadata/body consistency is allocated separately to F7. Parent construction has no comprehensive negative model lint. | Named minimum/parent/order/Base-format/interface/map/IDENTIFY fixtures; supported configuration boundaries stated explicitly. |
| Existing ADP debt | [PP39][pp39]; parent maximum calculation is required before supporting multiple configurations. | Two unequal configurations; legal maximum accepted; under/overstatement and wrong metadata refused. |
| Existing evolution and snapshots | [#495][residue] and [PP38][pp38]; no duplicate repair. | Generator-only field changes rotate identity; excluded instance fields do not; pins are bound to model content. |

[#478][rate-bound] owns the landed rate and bench-drift checks.
[#464][selftest] owns the landed self-test and CI repair.
Neither issue is extended by this audit.

[PP82][pp82] contributes only its model-lint/layout coordination subset.
Dynamic READ_DESCRIPTOR overlays and oversize responses remain processor work.
Parent [#76 qualification][qualification] is also outside this audit.

## Reproduction

Run from the parent checkout with initialized pinned submodules.
The audit writes one JSON receipt and no build tree.

```bash
python3 scripts/audit_pp_descriptors.py --output /tmp/pp-descriptor-audit.json
python3 sw/builder/test_builder.py
python3 avdecc/gen_aem_store.py --self-test
```

For one configuration, reproduce the two generator CLI boundaries:

```bash
python3 sw/builder/endstation_builder.py configs/endstation_arty_current.yaml -o /tmp/pp-audit-build
python3 avdecc/gen_aem_store.py --overlay /tmp/pp-audit-build/endstation_arty_current/aem_overlay.json --out-dir /tmp/pp-audit-store
python3 avdecc/gen_aemi_image.py --overlay /tmp/pp-audit-build/endstation_arty_current/aem_overlay.json -o /tmp/pp-audit-image.bin -m /tmp/pp-audit-image.map --json /tmp/pp-audit-document.json
```

Substitute each other tracked configuration stem for equivalent evidence.
Do not request deployment ownership when reproducing the audit.

The generator self-test historically failed with stale map fixtures.
At this base, #464's repair and docs-check wiring are present.
The audit ran its self-test successfully: 20 checks, exit status 0.
Builder compiler availability and calibration skips remain explicit evidence limits.

[coordination]: https://github.com/kebag-logic/milan-fpga/issues/509
[decision]: https://github.com/kebag-logic/milan-fpga/issues/509#issuecomment-5844867005
[memory-map]: https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/990f96526bb89356c963a260ebbdcf2a77e6623a/docs/architecture/07_memory_maps.md#31-descriptor-tree
[packer]: https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/blob/990f96526bb89356c963a260ebbdcf2a77e6623a/hdl/aecp/desc/gen_desc_image.py
[pp38]: https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/38
[pp39]: https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/39
[pp60]: https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/60
[pp82]: https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/82
[pp89]: https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/89
[rate-bound]: https://github.com/kebag-logic/milan-fpga/issues/478
[selftest]: https://github.com/kebag-logic/milan-fpga/issues/464
[residue]: https://github.com/kebag-logic/milan-fpga/issues/495
[qualification]: https://github.com/kebag-logic/milan-fpga/issues/76
[cluster-decision]: https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/122#issuecomment-5853884588
[cluster-fix]: https://github.com/kebag-logic/milan-fpga/issues/584

[image-boundary-decision]: https://github.com/kebag-logic/milan-fpga/issues/577#issuecomment-5866340517
