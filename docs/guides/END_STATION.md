# What is an end station here?

**Level: Entry**, and **Medium** for [changing a file of the repository](#change-a-file-of-the-repository). Unknown words are in the [glossary](../GLOSSARY.md).

An end station is a device at the end of a network cable; a switch is not one. Here it is an FPGA board that sends and receives audio.

One text file describes it: its name, its streams, its audio pins. A program, the **builder**, makes the rest from that file.

## Contents

- **[How it works](#how-it-works)** -- What the box does, its two shapes, and the way from one file to a board.
- **[How to modify](#how-to-modify)** -- Add a stream and see the effect in a minute, without a board.
- **[What a change affects](#what-a-change-affects)** -- Six changes, and what moves with each.
- **[Read next](#read-next)** -- Where the details are.

## How it works

### What the box does

- **Talker**: it takes audio from its pins and sends it as a stream.
- **Listener**: it receives a stream and can play it at its pins.
- **Time**: it shares one clock with the network (gPTP). So several boxes can play a sample at the same moment.
- **Control**: a controller, a program elsewhere on the network, finds the box, reads what it offers and connects streams.

In the image that ships, logic moves the audio and keeps the time. A small processor in the same FPGA answers the controller.

The box aims at the Milan v1.2 profile. The [documentation index](../README.md#current-status) tells where to read how far it is.

### Its two shapes

The **shape** is the number of audio streams, first those that come in, then those that go out.

| | 1x1 | 8x8 |
|---|---|---|
| Its file in `configs/` | [`endstation_ax7101_1x1_tdm8.yaml`](../../configs/endstation_ax7101_1x1_tdm8.yaml) | [`endstation_ax7101_8x8.yaml`](../../configs/endstation_ax7101_8x8.yaml) |
| Audio streams in / out | 1 / 1 | 8 / 8 |
| Channels in each audio stream | 8 | 8 |
| Clock streams in / out | 1 / 1 | 1 / 1 |
| Channels from the pins / to the pins | 8 / 8 | 0 / 1 |
| Its use | the image that ships | a test of many streams at once |

A **clock stream** (CRF) has no audio. It carries the beat of the audio clock to other boxes.

Both shapes are for the AX7101 board. Three more files in `configs/` describe shapes for the Arty board.

### From one file to a board

```mermaid
flowchart LR
    YAML["<b>configs/NAME.yaml</b><br/>you write this"] --> BUILDER["<b>builder</b><br/>endstation_builder.py"]
    BUILDER --> OPT["options of the logic<br/>soc_params.json"]
    BUILDER --> MODEL["entity model<br/>aem_overlay.json"]
    BUILDER --> TIME["time program<br/>gptp_ucode.hex"]
    BUILDER --> PLAN["plan to read<br/>build_plan.md"]
    YAML --> FW[build of the<br/>control firmware]
    OPT --> FPGA[FPGA build]
    MODEL --> FPGA
    TIME --> FPGA
    FW --> FPGA
    FPGA --> BOARD([end station])
```

*Figure 1. An arrow means "is used to make". The firmware build reads the file with the builder's own functions.*

### What the builder makes

The files are in `sw/builder/out/NAME/`. `NAME` is the whole name of your file without `.yaml`, such as `endstation_ax7101_1x1_tdm8`. These are the ones to know:

| File | What it holds |
|---|---|
| `soc_params.json` | The options of the logic: how many streams, which audio pins, which clocks, which parts are left out |
| `aem_overlay.json` | The **entity model**: the names, streams, formats and clock sources that a controller can read |
| `gptp_ucode.hex` | The program of the network time engine, with this box's address and priorities |
| `build_plan.md` | Tables of the streams, the descriptors and the build options, and an estimate of the FPGA resources |

One more file goes to `configs/generated/NAME/gen/`: `adp_shape_defaults.svh`, the numbers of the shape for the logic. The [parameter page](../../sw/builder/README-parameters.md#pipeline) has the other files.

## How to modify

### Try it without a board

You need a clone of this repository and Python with PyYAML. Work in the top folder of the clone. You change a copy, so no file of the repository moves.

1. Build the copy as it is:

   ```sh
   git submodule update --init gptp-processor protocol-processor third_party/verilog-axis
   mkdir -p /tmp/station
   cp configs/endstation_ax7101_1x1_tdm8.yaml /tmp/station/mine.yaml
   python3 sw/builder/endstation_builder.py /tmp/station/mine.yaml -o /tmp/station/before
   ```

   A warning about `mac_address` is normal here. [Board deployment](BOARD_DEPLOYMENT.md) tells how a board gets its own address.

2. Open `/tmp/station/mine.yaml`. At the end, `listeners:` and `talkers:` have one stream each. Add a second one to both:

   ```yaml
     listeners:
       - { name: "Stream In 0", channels: 8, map_mode: dynamic }
       - { name: "Stream In 1", channels: 8, map_mode: dynamic }
     talkers:
       - { name: "Stream Out 0", channels: 8, map_mode: dynamic }
       - { name: "Stream Out 1", channels: 8, map_mode: dynamic }
   ```

3. Build again, and compare:

   ```sh
   python3 sw/builder/endstation_builder.py /tmp/station/mine.yaml -o /tmp/station/after
   diff -rq /tmp/station/before /tmp/station/after
   diff /tmp/station/before/mine/soc_params.json /tmp/station/after/mine/soc_params.json
   ```

The first `diff` names every file that differs, the second shows one of them. What to look for:

| Where to look | Before | After |
|---|---|---|
| The builder's line with the shape | `1x1 AAF + CRF` | `2x2 AAF + CRF` |
| `soc_params.json`, after `--num-streams` | 1 | 2 |
| `build_plan.md`, `STREAM_INPUT` and `STREAM_OUTPUT` | 2 and 2 | 3 and 3 |

The clock stream is one of the 2, and one of the 3.

Keep the two numbers of audio streams equal. The builder accepts 2x1, but `milan_datapath.sv` stops the FPGA build.

### Change a file of the repository

1. Change the file in `configs/`, and run the builder on it.
2. For the 1x1 that ships, add `--write-rtl`. It also renews the logic's default shape and the options of `sweep.sh`.
3. If the model id is new, record it: `python3 sw/builder/model_id_ledger.py --write`.
4. Run the automated checks below.

```sh
python3 scripts/check_entity_shape.py
python3 scripts/check_sweep_shape.py
python3 sw/builder/test_builder.py
```

- The first two take about a minute, and name what else must follow.
- The last one can take half an hour or more. It stops at the first test that expects the old shape.

[Building](../integration/BUILDING.md) goes on from here to an image, and tells how to [add a configuration](../integration/BUILDING.md#adding-a-configuration).

## What a change affects

A controller knows a model by its **model id** (`entity_model_id`), and may keep what it has read under it. Under a new id, nothing that it kept applies.

For both files above, the builder makes the id from the content of the entity model, names left out. These are results for the 1x1 file:

| Change in the file | Model id | What moves |
|---|---|---|
| Another `name`, or other `channel_names` | the same | The names that a controller shows |
| One more stream in and out | new | The options of the logic, the entity model, the reserved bandwidth, the room for saved settings |
| `pilot: false` | new | The entity model, where the talker offers no test tone, and the room for saved settings |
| `priority1: 246` | new | The entity model and the time program |
| `latency_taps: false` | the same | The options of the logic: a measuring part is left out |
| `loopback: 0` | none | Nothing. The builder refuses the file: `loopback_lane` still asks for the logic of the loop |

## Read next

- [Builder parameters](../../sw/builder/README-parameters.md): the keys of the file.
- [The builder's design](../ENDSTATION_BUILDER.md): why each value is what it is, with the clauses of the standards.
- [Architecture](../overview/ARCHITECTURE.md): the parts inside the FPGA.
- [Clocks](../litex/CLOCK_DOMAINS.md): which part runs on which clock.
