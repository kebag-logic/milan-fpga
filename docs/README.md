# Documentation index

Choose one role.

Follow its ordered guide.

![Four documentation paths](DOC_MAP.svg)

## Contents

- **[Choose a role](#choose-a-role)** — Start with personal responsibilities.
- **[Trusted authorities](#trusted-authorities)** — Resolve conflicting information safely.
- **[Architecture and integration](#architecture-and-integration)** — Understand product boundaries.
- **[Verification](#verification)** — Find executable evidence.
- **[Operations](#operations)** — Build, deploy, and recover.
- **[Current status](#current-status)** — Judge present readiness.
- **[History](#history)** — Find obsolete documentation safely.

## Choose a role

| Role | Start here | Primary outcome |
|---|---|---|
| Implementation developer | [Implementation guide](guides/IMPLEMENTATION_DEVELOPER.md) | Safe product changes |
| Verification developer | [Verification guide](guides/VERIFICATION_DEVELOPER.md) | Defect-detecting evidence |
| System integrator | [Integration guide](guides/SYSTEM_INTEGRATOR.md) | Correct boundary wiring |
| Project manager | [Management guide](guides/PROJECT_MANAGER.md) | Evidence-based decisions |

These developer roles remain intentionally separate.

Code providers own implementation behavior.

Test providers own independent verification evidence.

## Trusted authorities

Use this authority order.

```mermaid
flowchart LR
    R[Requirements] --> I[Interfaces]
    I --> C[Code]
    C --> T[Executable tests]
    T --> S[Summaries]
```

- [`REQUIREMENTS.md`](../REQUIREMENTS.md) defines normative behavior.
- [`CONTRIBUTING.md`](../CONTRIBUTING.md) defines engineering gates.
- [Architecture](overview/ARCHITECTURE.md) defines current boundaries.
- [Feature status](reference/MILAN_FEATURE_STATUS.md) records canonical status.
- Executable tests provide reproducible evidence.
- Summaries never override normative requirements.

Publish conflicts before continuing.

## Architecture and integration

| Need | Current document |
|---|---|
| Learn what the box is and what defines it | [What is an end station here?](guides/END_STATION.md) |
| Understand the system | [Architecture](overview/ARCHITECTURE.md) |
| Locate ownership domains | [System domain map](overview/SYSTEM_DOMAIN_MAP.md) |
| Trace clocks, resets, and crossings | [Clock-domain guide](litex/CLOCK_DOMAINS.md) |
| Understand imported ownership | [Submodule boundaries](reference/SUBMODULES.md) |
| Audit descriptor ownership | [Processor descriptor contract](reference/PP_DESCRIPTOR_OWNERSHIP.md) |
| Locate RTL modules | [FPGA design](fpga/FPGA_DESIGN.md) |
| Follow datapath stages | [Dataplane walkthrough](fpga/DATAPLANE_WALKTHROUGH.md) |
| Integrate the datapath | [Integration contract](integration/INTEGRATION_GUIDE.md) |
| Port vendor dependencies | [Porting guide](integration/PORTING_GUIDE.md) |
| Bring up the Zynq-7020 test board | [Build, load and judge an image](integration/BOARD_ZYNQ7020.md) |
| Implement software registers | [Register map](reference/REGISTER_MAP.md) |
| Attach a control CPU to the fabric | [Control host interface](reference/CHI_CONTRACT.md) |
| Understand why a register works as it does | [CSR design notes](design/CSR_REGISTER_NOTES.md) |
| Integrate the reference SoC | [LiteX SoC](litex/LITEX_SOC.md) |
| Understand fabric time | [Fabric gPTP plane](design/GPTP_PLANE.md) |
| Handle grandmaster loss | [Grandmaster recovery](design/GM_LOSS_RECOVERY.md) |
| Reset on an AECP REBOOT | [End-station reset](design/REBOOT_RESET.md) |
| Follow a stream's media clock | [Media-clock following, implemented](design/MEDIA_CLOCK_FOLLOWING.md) |
| Understand the CRF receiver, the servo, the sample grid and the CRF talker | [The media clock's path](design/MEDIA_CLOCK_PATH.md) |
| Choose the datapath's options, or connect its ports | [The datapath's face](design/DATAPATH_FACE.md) |
| Follow a received frame to its samples | [The listener's stream path](design/LISTENER_PATH.md) |
| Follow a sample to the wire | [The talker's stream path](design/TALKER_PATH.md) |
| Review the firmware saved-state store | [Saved-state store, F1](../sw/firmware/ctrl_nvm/README.md) |
| Review the firmware AECP owner and its evidence | [AECP core and adapters, F5](../sw/firmware/ctrl/aecp/README.md) |
| Review saved-state snapshot ownership | [Snapshot ownership, implemented](design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md) |
| Review saved-state materialization | [Materialization contract, accepted](design/SAVED_STATE_MATERIALIZATION.md) |
| Review the saved-state format up to 32x32 | [Saved-state format 32x32, split placement](design/SAVED_STATE_FORMAT_32X32.md) |
| Review Mark II placement and timing | [Split architecture](ARCHITECTURE_HW_SW_SPLIT.md) |
| Review the firmware mailbox | [Packet mailbox split, F0](design/MAILBOX_SPLIT.md) |
| Review the split placement's firmware memory | [Split control memory, M8a-1](design/SPLIT_CONTROL_MEMORY.md) |
| Review the Mark II 32x32 datapath | [Mark II stream engines, proposed](design/MARK_II_STREAM_ENGINES.md) |
| Review input-mapped loopback design | [Loopback topology approved](design/INPUT_MAPPED_LOOPBACK.md) |

## Verification

| Need | Current document |
|---|---|
| Choose verification layers | [Testing guide](testing/TESTING.md) |
| Run complete gates | [Running tests](testing/RUNNING_TESTS.md) |
| Understand CI scheduling | [CI workflow policy](testing/CI_WORKFLOWS.md) |
| Rebuild the pinned CI tools image | [CI tools image](testing/CI_IMAGE.md) |
| Run RTL harnesses | [Verilator suites](../tb/verilator/README.md) |
| Add bound assertions | [Assertion guide](testing/ASSERTIONS.md) |
| Run behavior tests | [Behavior tests](../tests/README.md) |
| Run or extend the firmware's host unit tests | [Firmware GoogleTest harness](../sw/firmware/gtest/README.md) |
| Understand simulation boundaries | [Simulation guide](testing/SIMULATION.md) |
| Check stream counters | [Packet and notification measurements](testing/726_STREAM_COUNTERS.md) |
| Trace modules into tests | [Generated module matrix](traceability/MODULE_MATRIX.md) |
| Check the per-clause compliance position | [Compliance matrix](reference/MILAN_COMPLIANCE_MATRIX.md) |
| Review documentation health | [Documentation audit](DOCUMENTATION_AUDIT.md) |

Avoid copied test counts.

Suite inventories change frequently.

## Operations

| Need | Current document |
|---|---|
| Start without hardware | [Quickstart](../QUICKSTART.md) |
| Build artifacts | [Building guide](integration/BUILDING.md) |
| Flash matched images | [QSPI flash boot](integration/QSPI_FLASHBOOT.md) |
| Diagnose failures | [Troubleshooting](limitations/TROUBLESHOOTING.md) |
| Check the lowest link rate | [Link-rate floor](limitations/LINK_RATE_FLOOR.md) |
| Plan verification | [Testing guide](testing/TESTING.md) |
| Find measured changes | [Current changelog](../CHANGELOG.md) |

Board measurements remain dated evidence.

They never become universal guarantees.

## Current status

The implementation remains Milan-oriented.

It is not fully Milan-compliant.

- Read the [dated Milan audit](testing/MILAN_V12_AUDIT_2026-08-16.md).
- Read the [Milan roadmap](MILAN_V12_ROADMAP.md).
- Read the [compliance matrix](reference/MILAN_COMPLIANCE_MATRIX.md).
- Read the [stricter readings](reference/STRICTER_READINGS.md).
- Read the [requirements register](reference/FR_NFR.md).
- Review open Issues before planning delivery.

## History

Obsolete documentation lives under versioned history.

- Use the [historical v1 index](history/v1/README.md).
- Historical pages never define current behavior.
- Every historical page names its successor.
- Git preserves detailed evolution.

## Documentation rules

- Prefer diagrams for structural relationships.
- Prefer bullets for independent facts.
- Keep current paragraphs small.
- Keep current sentences under eleven words.
- Never add an em dash; see [the rule](../CONTRIBUTING.md#61-the-em-dash-rule).
- Edit diagram masters first.
- Regenerate every committed render.
- Inspect diagrams before publishing.
- Use [generation commands](DOC_GENERATION.md).
