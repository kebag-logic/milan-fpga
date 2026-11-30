# Payload identity at the #116 round-2 pin (manager, 11-30 14:03)

Head `3d3e54c74f95c05f6a6646ecf031e0f57418b709`: the `gptp-processor` pin moved from `e5684935` to
`e03e02e10324f504b8cc9848a8cf60dc0aa4d644` as one commit on `ef1b201a` (the gitlink, its pin sites, both diagrams and
the ROM ledger row by their generators). `KL_gptp_engine.sv` at `e03e02e1` equals `e5684935`'s with comments and blank
lines stripped; nothing else under the donor's `hdl/` or `syn/` changes; `gptp_ucode.hex`'s digest is unchanged
(`52293128...`).

Rebuilt by A877e's recipe (`chainw.sh`: image-input hash, split boot, recipe prep, then `gviv.sh` through
`vivado-slot.sh`), the same directive per shape, the same 16-thread bookings (8x8 cpus 32-47, 1x1 cpus 48-63), and an
argv identical to A877e's but for the clone path.

| | 8x8/1if, ExtraPostPlacementOpt | 1x1/1if, ExtraTimingOpt |
|---|---|---|
| A877e image (clone `c356b2a1`) | `work/c8k/build_ExtraPostPlacementOpt` | `work/c1k/build_ExtraTimingOpt` |
| This build (clone `3d3e54c7`) | `work/c8m/build_ExtraPostPlacementOpt` | `work/c1m/build_ExtraTimingOpt` |
| `ctrl_app.elf` sha256, both | `f1810325725c65db5970926e9065aceae30e7623f558853242f78d74033722f8` | `326e93759db10d8eefcd1bdd091709345a8a76637d7999431ca984e1b3db285f` |
| Bitstream payload sha256, both (manifest and `qspi_owner_transition.bitstream_binding` on each `.bit`) | `d65396f7c2f9767ec1382f7eb726ae645c7bbd68887311812f24199a5e9c30a5` | `b8e4abaa48469029ac6ee591a8b2e8ef5cd5cef79081fc03cf2ecc19eeb4ddb8` |
| Signoff, every corner | WNS +0.053, WHS +0.036 ns (as A877e) | WNS +0.096, WHS +0.036 ns (as A877e) |
| Identity gate | pass | pass |
| Placed LUT / FF | 46,603 / 53,366 (as A877e) | 32,535 / 42,828 (as A877e) |

The `.bit` files differ only in their header (`cmp`: first difference at byte 192, the date and time fields), which the
payload excludes. The image-input hash moves (`f970d0a4...` -> `8ff5835f...`): the gitlink, and files the recipe does not
read (`sweep.sh`'s table and fragment, two host tests, a README).

Verdict: CARRY. The bench images of A877e are the images of `3d3e54c7`.

Receipts: `build-c8m-ExtraPostPlacementOpt.txt`, `build-c1m-ExtraTimingOpt.txt` beside this file; logs in `../logs/`.

## Carried to the final head (11-30 15:12)

FPGA-gPTP #117 merged as `da2c41465f1672bcb6106d5a673bd1559af3f4b7`, whose tree is `e03e02e1`'s
(`8921ad353fd04bca5c6665534668a0e75b6e2704` for both). The lane's unpushed `e03e02e1` pin commit was amended to pin the
merge, and a builder-doc fix was placed before the pin commits, so the branch's last three commits are rewritten:
`e9693769` (the key map's row 33e), `3aeb9013` (pin `e5684935`, was `ef1b201a`), `ec8232d3` (pin `da2c4146`, was
`3d3e54c7`). `git diff --stat 3d3e54c7 ec8232d3` names only Markdown, diagrams, the ROM ledger row and the gitlink,
whose tree is unchanged, so the payload identity above carries to `ec8232d37017f9a4c4362ffe35be7b8f1c21d2f4`. No rebuild.
