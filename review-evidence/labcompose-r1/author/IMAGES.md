# A877 lab images: #1032 + #891 + #981

**The final images are built at `2427d7d7`, the branch head.** Image-input hash: **`174cec0f37c678055bdf3c7481cf2c6bbaa299f5385d167354e255b75bf3a265`**.

They carry:

- the composition and its fixes;
- ruling (A)'s restatement;
- #1032's two firmware fixes: `milan_phy`'s answer while no PHY is found, and THE FULL DUPLEX RULE;
- the fixes' ledger step and tests.

**Why rebuilt.** The two fixes change the firmware, so both `ctrl_app.elf` hashes move from `6c044939`'s images. The four commits after the fixes change no firmware byte and no netlist:

- `06170314`: the ledger step;
- `ad633bec`: docs;
- `57ce73d3`: the split boot's plant anchor;
- `2427d7d7`: the PHY tests.

Each image prep produced the same `ctrl_app.elf`. The gateware export was the same, apart from its generation time and a comment tree's order. Each directive gave the same bitstream payload at every head it was built at ([below](#the-same-image-at-every-later-head)). The image-input hash moved at `57ce73d3` (`tb/verilator/ctrl_split_boot` is an input) and at `2427d7d7` (`sw/`). So the final images are built at the head itself.

## Recipe

- The qualification images' recipe (qual1124-a840/receipts-1128/image/build-{8x8,1x1}.txt): the builder's split argv, then `--eth-port e2`, and the flow `--synth-directive AreaOptimized_high --opt-directive ExploreArea`. Built through `vivado-slot.sh`, at most two builds at once. The argv matches the qual receipt word for word, apart from the placement directive.
- The split boot simulation (`ctrl_split_boot/run.py`) builds the runtime archives, and passed to ready at both shapes at `2427d7d7`. The platform image is linked against the stand-in export's csr.csv and the flash port's map, as in the qual chain.
- Placement: CONTRIBUTING section 3's 3-directive sweep, #818's best of directives. The final directive at each shape gave the best WNS among the builds that meet every floor (WNS and WHS >= +0.030 ns at every corner).

| Directive | 8x8/1if WNS / WHS (worst corner) | 1x1/1if WNS / WHS | Built at |
|---|---|---|---|
| ExtraTimingOpt | +0.026 (Slow) / +0.036: **setup missed** | **+0.198 / +0.036: met, the final** | 8x8 `06170314`; 1x1 `06170314`, `57ce73d3`, `2427d7d7` |
| AltSpreadLogic_high | +0.165 / +0.036: met | +0.086 / +0.036: met | `06170314` |
| ExtraPostPlacementOpt (the qual's) | **+0.196 / +0.036: met, the final** | +0.227 / +0.029 (Fast): **hold missed** | 8x8 `06170314`, `2427d7d7`; 1x1 `2427d7d7` |

The two misses, neither on a path the fixes touch (the fixes are firmware only):

- 8x8 ExtraTimingOpt: setup on the mailbox's event counter (`KL_mbx/u_evt`, `ctr_seen_r` to `tick_cnt_r`) on the 100 MHz `sys` clock, 80 % route delay.
- 1x1 ExtraPostPlacementOpt: hold from the datapath's CSR to the PTP sync's time-of-day capture (`ptp_twlo` to `tod_wr_cap`) on the 50 MHz Milan clock.

## The final images (2427d7d7)

| | 8x8/1if | 1x1/1if |
|---|---|---|
| Directive | ExtraPostPlacementOpt | ExtraTimingOpt |
| Build directory | `$VALIDATION_STORAGE/labcompose/work/c8j/build_ExtraPostPlacementOpt` | `$VALIDATION_STORAGE/labcompose/work/c1j/build_ExtraTimingOpt` |
| Clone (the manifest's firmware path is relative to it) | `$VALIDATION_STORAGE/labcompose/clones/c8j` | `$VALIDATION_STORAGE/labcompose/clones/c1j` |
| Signoff, Slow 0/85 C | WNS +0.196, WHS +0.102 ns | WNS +0.198, WHS +0.102 ns |
| Signoff, Fast 0/85 C | WNS +1.636, WHS +0.036 ns | WNS +1.636, WHS +0.036 ns |
| Failing endpoints, routing errors | 0, 0 | 0, 0 |
| Identity gate (`check_image_identity.py`) | pass | pass |
| **entity_model_id** (ENTITY bytes 12..19 of `aem_desc.bin`) | **`0x001BC5ECABAAE754`**, unchanged | **`0x001BC55164069A22`**, unchanged |
| entity_id | `0x024B4CFFFE4B4C01` | `0x024B4CFFFE4B4C01` |
| `gateware/alinx_ax7101.bit` sha256 | `ce81cb022646eb16bd7d23922b0cf5092b069306aa5af3097d8d4f177a1b8528` | `ba4754e398311ec8315e460d50890b403446da912869a17db9ba2e76e2837192` |
| bitstream payload (manifest) | `9bbdf206232deb48f8922c2c8a8402d0fa02b3f6aac25bd2fc3396be571db04c` | `485430e79da77bfa7b8536ef1a425af098a27739fbe280690ce18d4f5cf226f1` |
| **`ctrl_app.elf` sha256** | **`c4b317bcfff51d9faa4bb4b23fb2876e0a6bc017f8c0304fd0254944fd4e32ce`** (185,780 B) | **`039b80a4bdb21bd4787174cb50841d44207421c17329c40e1ed9b64b299c42da`** (168,880 B) |
| `aem_desc.bin` sha256 | `935a5096f4d76d47bb9e70d565f598ff7ec549fa4502de8cb26519b72d5ab162` (20,800 B), unchanged | `c686c2ce8ea64b30d9f447ddefd9ce441169667ef1c25dd9899ad818359e3b49` (7,512 B), unchanged |
| `image_manifest.json` sha256 | `a6a2cd61321cb197b3ec7a0616e83e48be746c7ccdc51b737de4f827f5f6569e` | `2d75b91a1203dd002f8c846e3792f1a4b8dc37b922ef77641184269c93eada58` |
| `flashboot_layout.json` sha256 | `31fac6728e2476b8edd5e62f5481207a121b37826f534f081c48d2d0a6ec1082` | `de500db366036883bf23fa5193cfb480e64a24706baf9828f4b9da3b08008a68` |
| `csr.csv` sha256 (it carries its generation time) | `2e8151166918d975ab6ea925e456664adbe89b48e3ae43e9fcddc288b5aa1e4f` | `3bbfec686e21a983a3b1211b90d799c6ff02d237906947f639bedb6134c8a454` |
| Version | `0x00030060` | `0x00030060` |
| `6c044939`'s `ctrl_app.elf`, before the fixes | `7975460f...` (185,736 B) | `a7a1be72...` (168,836 B) |
| c1c42843's `ctrl_app.elf` | `fd25a3ed...` | `b68b7810...` |

- The `.bit` file's sha256 carries its header's build time. The payload, which the manifest binds, is the build's identity.
- The AEM is unchanged, so the entity_model_ids are #981's, as in `6c044939`'s images. The requalification's controllers see new ids at both shapes against c1c42843's images (#981): a model cached under the old ids must not be reused.
- The firmware grew 44 B at both shapes (the readout's early answer and THE FULL DUPLEX RULE).

## The same image at every later head

| Shape, directive | `06170314` | `57ce73d3` | `2427d7d7` |
|---|---|---|---|
| 8x8, ExtraPostPlacementOpt | payload `9bbdf206...`, WNS +0.196 | not built | payload `9bbdf206...`, WNS +0.196 (final) |
| 1x1, ExtraTimingOpt | payload `485430e7...`, WNS +0.198 | payload `485430e7...`, WNS +0.198 | payload `485430e7...`, WNS +0.198 (final) |

The manifest and layout are byte-identical between the 8x8's two ExtraPostPlacementOpt builds. The 8x8 prep at `57ce73d3` gave the same ELF, and a gateware export that differs from `06170314`'s only in its generation time and a comment tree's order.

## Area against c1c42843's qualification images

| | 8x8/1if | 1x1/1if |
|---|---|---|
| Routed LUT (c1c42843 / here / delta) | 45,676 / 45,621 / **-55** | 32,579 / 32,744 / **+165** |
| Routed FF | 53,374 / 53,415 / **+41** | 42,803 / 42,840 / **+37** |
| Routed slices | 15,681 / 15,674 | 13,440 / 14,147 |
| BRAM tiles | 100.5 / 100.5 | 82 / 82 |
| Directive (c1c42843's / here) | ExtraPostPlacementOpt / the same | ExtraPostPlacementOpt / ExtraTimingOpt |

- At 8x8 the directive is c1c42843's, so the delta compares like with like. The whole design is 55 LUT smaller and 41 FF larger, in line with #1032's own 45 FF.
- At 1x1 the directives differ, so the delta measures the directive as much as the feature: #1032's lane saw the untouched CPU move by over 100 LUT between two builds.
- #1032's own logic, measured at its own top level by its lane, is about 60 to 80 LUT and 45 FF, plus one BUFGCTRL. Ruling (B) accepts it as a recorded exception.
- Routed figures: `report_utilization` on each routed checkpoint (receipts/image/routed-r3). c1c42843's: the #1032 lane's receipts/image/routed (qual8x8, qual1x1).

## Memory ledger (`plat_ledger.py` at `06170314`: 0 findings, 9 of 9 controls)

| Point | rom, B | sram, B | RAMB36 (entry) | ctrl_plat, B |
|---|---:|---:|---|---:|
| 1x1/1if | 134,868 | 57,056 | 47 (the 56 budget) | 18,304 |
| 1x1/2if | 135,548 | 59,424 | 48.5 (the 56 budget) | 20,032 |
| 8x8/1if | 150,012 | 100,288 | 61.5 (`platform-8x8-one-interface`) | 19,328 |
| 8x8/2if | 149,612 | 117,824 | 66 (`platform-8x8-two-interfaces`, 66.0 since `06170314`) | 22,080 |

The fixes add 176 to 184 B of rom. Only 8x8/2if crosses a tile, 108 B past what 65.5 RAMB36 holds, so its entry is 66.0 (S14 debt). The images above are the 1if shapes, whose tiles are unchanged.

## Receipts

- `receipts/image/build-c8j-ExtraPostPlacementOpt.txt`, `build-c1j-ExtraTimingOpt.txt`: the final images (argv, signoff, identity gate, manifest, hashes, route status, placed utilization).
- `build-c8h-*.txt`, `build-c1h-*.txt` (`06170314`), `build-c1j-ExtraPostPlacementOpt.txt`, `build-c1i-ExtraTimingOpt.txt` (`57ce73d3`): the sweep and the same image at the later heads.
- `routed-r3/`: routed utilization of the final images.
- `build-c8f-*`, `build-c1f-*`, `build-c8-*`, `build-c1-*`, `routed-final/`, `routed/`, `routed-eto/`: the earlier images and sweeps, superseded. Their build directories are removed, logged in disk-cleanup.log.
