# Milan FPGA product changelog

This file records current bare-metal product revisions.

Older campaigns remain available in Git history.

The [archived throughput record](docs/history/v1/findings/PERFORMANCE_GOAL.md) preserves closed campaign measurements.

## Contents

- **[Unreleased - wrong FCS](#unreleased---wrong-fcs)** -- Damaged received frames are dropped.
- **[Unreleased - a wrong FCS is counted](#unreleased---a-wrong-fcs-is-counted)** -- It never was before.
- **[Unreleased - a fragment of one octet](#unreleased---a-fragment-of-one-octet)** -- Spares its follower.
- **[Unreleased - Sync at half the interval](#unreleased---sync-at-half-the-interval)** -- Followed, and now checked.
- **[Unreleased - playback delay, new grandmaster](#unreleased---playback-delay-new-grandmaster)** -- 16 frames.
- **[Unreleased - counters notices on the cable](#unreleased---counters-notices-on-the-cable)** -- Waits 1007 ms.
- **[Unreleased - offset to the grandmaster](#unreleased---offset-to-the-grandmaster)** -- Three words read it.
- **[Unreleased - a REBOOT waits for the save](#unreleased---a-reboot-waits-for-the-save)** -- Then reloads.
- **[Unreleased - counters notices a full second apart](#unreleased---counters-notices-a-full-second-apart)** -- Full 1000 ms.
- **[Unreleased - counters notices after 25 days](#unreleased---counters-notices-after-25-days)** -- Sent at once.
- **[Unreleased - gPTP pin 24e1d387](#unreleased---gptp-pin-24e1d387)** -- No false turnaround across a step.
- **[Unreleased - gPTP pin 488cca09](#unreleased---gptp-pin-488cca09)** -- A neighbor's clock step keeps asCapable.
- **[Unreleased - gPTP pin 20a12f58](#unreleased---gptp-pin-20a12f58)** -- Below -150 ns clears asCapable.
- **[Unreleased - gPTP pin da2c4146](#unreleased---gptp-pin-da2c4146)** -- A cut Announce frees its context.
- **[Unreleased - model IDs follow descriptor bytes](#unreleased---model-ids-follow-descriptor-bytes)** -- Rotated, then gated.
- **[Unreleased - 15-bit command_type](#unreleased---15-bit-command_type)** -- Bit 14 is kept.
- **[Unreleased - AX7101 100 Mb/s, deferred](#unreleased---ax7101-100-mbs-deferred)** -- Gigabit ships; MASTER-SLAVE recovers.
- **[Unreleased - pins 3ce71b76 and a795471c](#unreleased---pins-3ce71b76-and-a795471c)** -- Negative link delay; long ENTITY_DISCOVER.
- **[Unreleased - gPTP pin 1213ac5b](#unreleased---gptp-pin-1213ac5b)** -- A new master announces at once.
- **[Unreleased - ADP's draw per link-up](#unreleased---adps-draw-per-link-up)** -- Each samples afresh.
- **[Unreleased - the boot forms its link once](#unreleased---the-boot-forms-its-link-once)** -- No boot restart.
- **[Unreleased - a link-up inside a loop pass](#unreleased---a-link-up-inside-a-loop-pass)** -- SRP resets once.
- **[Unreleased - 8x8 input clusters](#unreleased---8x8-input-clusters)** -- Every input port owns one.
- **[Unreleased - the Mark II split ships](#unreleased---the-mark-ii-split-ships)** -- Firmware control, major 3.
- **[Unreleased - processor pin 801ef228](#unreleased---processor-pin-801ef228)** -- Two News, LeaveAll and available_index.
- **[Unreleased - control-frame drop count](#unreleased---control-frame-drop-count)** -- Lost control frames are counted.
- **[Unreleased - processor pin 044cb25f](#unreleased---processor-pin-044cb25f)** -- Each MRPDU carries a value once.
- **[Unreleased - processor pin 92100657](#unreleased---processor-pin-92100657)** -- Pre-settle Talkers apply at the settle.
- **[Unreleased - station MAC from reset](#unreleased---station-mac-from-reset)** -- No zero source address.
- **[Unreleased - gPTP on the MII port](#unreleased---gptp-on-the-mii-port)** -- Counts transfers, not clocks.
- **[Unreleased - AECP REBOOT resets the end station](#unreleased---aecp-reboot-resets-the-end-station)** -- Reloads from flash.
- **[Unreleased - gPTP pin 1616fc8f](#unreleased---gptp-pin-1616fc8f)** -- clockAccuracy per board.
- **[Unreleased - gPTP pin 135afd04](#unreleased---gptp-pin-135afd04)** -- A link toggle ends the cease.
- **[Unreleased - gPTP pin f97c1803](#unreleased---gptp-pin-f97c1803)** -- Sync loss ages the grandmaster.
- **[Unreleased - processor pin f65c8ff7](#unreleased---processor-pin-f65c8ff7)** -- Moved Stream IDs; settled-only stream fields.
- **[Unreleased - processor pin ed211803](#unreleased---processor-pin-ed211803)** -- A wrong-type GET_AVB_INFO is NOT_SUPPORTED.
- **[Unreleased - per-source TSpec](#unreleased---per-source-tspec)** -- The CRF output declares 29.
- **[Unreleased - talker capture-to-wire latency](#unreleased---talker-capture-to-wire-latency)** -- Stamps cover the wire path.
- **[Unreleased - media clock phase](#unreleased---media-clock-phase)** -- Phase-locked to the followed CRF.
- **[Unreleased - pins 93fb0b2d and 55680bff](#unreleased---pins-93fb0b2d-and-55680bff)** -- Two donor pins move.
- **[Unreleased - processor pin 2ad2f845](#unreleased---processor-pin-2ad2f845)** -- Notifications follow grants and round boundaries.
- **[Unreleased - power-on audio maps](#unreleased---power-on-audio-maps)** -- Identity from power-on.
- **[Unreleased - processor pin ead80360](#unreleased---processor-pin-ead80360)** -- A silent NVM device is answered.
- **[Unreleased - CRF unbind counts its unlock](#unreleased---crf-unbind-counts-its-unlock)** -- Counted at the unbind.
- **[Unreleased - AAF or CRF media-clock following](#unreleased---aaf-or-crf-media-clock-following)** -- Follows one selected source.
- **[Unreleased - processor pin 631eeb34](#unreleased---processor-pin-631eeb34)** -- AECP answers by its deadline.
- **[Unreleased - processor pin b2db3a97](#unreleased---processor-pin-b2db3a97)** -- Scalar settings persist.
- **[Unreleased - frame-atomic TDM capture](#unreleased---frame-atomic-tdm-capture)** -- One TDM frame per AAF column.
- **[Unreleased - processor pin 16be6768](#unreleased---processor-pin-16be6768)** -- Rejects descriptor body/key mismatches.
- **[Unreleased - pending follows live writes](#unreleased---pending-follows-live-writes)** -- Pending follows accepted writes.
- **[Unreleased - processor pin 0922e434](#unreleased---processor-pin-0922e434)** -- MVU waiver and parameter inventory.
- **[Unreleased - CRF servo holds through PHC slew](#unreleased---crf-servo-holds-through-phc-slew)** -- Holds lock.
- **[Unreleased - render setpoint state](#unreleased---render-setpoint-state)** -- Publishes the selected listener's state.
- **[Unreleased - processor pin 990f9652](#unreleased---processor-pin-990f9652)** -- Probing and failure fields move.
- **[Unreleased - one media event per PHC step](#unreleased---one-media-event-per-phc-step)** -- Preserves `mr`.
- **[Unreleased - licence and LeaveAll scope](#unreleased---licence-and-leaveall-scope)** -- No Listener Ready, no stream.
- **[Unreleased - CRF input counters served](#unreleased---crf-input-counters-served)** -- The CRF input answers GET_COUNTERS.
- **[Unreleased - gPTP egress launch time](#unreleased---gptp-egress-launch-time)** -- The queue leaves t1.
- **[At 0x0002_0060 - two descriptor fields name the device](#at-0x0002_0060---two-descriptor-fields-name-the-device)** -- Image only.
- **[Release 0x0002_0060 - saved-state pending bit widened](#release-0x0002_0060---saved-state-pending-bit-widened)** -- Pending covers more cases.
- **[Release 0x0002_005F - saved-state snapshot ownership](#release-0x0002_005f---saved-state-snapshot-ownership)** -- Durable means in a slot.
- **[Release 0x0002_005E - board timestamp latency](#release-0x0002_005e---board-timestamp-latency)** -- The fabric corrects its stamps.
- **[Release 0x0002_005C - SRP status words](#release-0x0002_005c---srp-status-words)** -- Four bits read their subject.
- **[Release 0x0002_005B - SET_SAMPLING_RATE list check](#release-0x0002_005b---set_sampling_rate-list-check)** -- An unlisted rate is refused.
- **[Release 0x0002_005A - GET_TX_STATE Listener code](#release-0x0002_005a---get_tx_state-listener-code)** -- Asking Failed sets the flag.
- **[Release 0x0002_0059 - PPS output](#release-0x0002_0059---pps-output)** -- Six CSR words, one metrology pin.
- **[Release 0x0002_0058 - slip counters readable](#release-0x0002_0058---slip-counters-readable)** -- Two RO words, prefill retired.
- **[Release 0x0002_0057 — live media-clock selection](#release-0x0002_0057--live-media-clock-selection)** -- CRF selection steers the grids.
- **[Release 0x0002_0056 — ownerless gPTP verification form](#release-0x0002_0056--ownerless-gptp-verification-form)** -- Verification only.
- **[Release 0x0002_0055 — fabric gPTP product ownership](#release-0x0002_0055--fabric-gptp-product-ownership)** -- Shipping time owner.
- **[Release 0x0002_0054 — generated names](#release-0x0002_0054--generated-names)** -- Serves generated names and writable overlays.
- **[Release 0x0002_0053 — stream setters](#release-0x0002_0053--stream-setters)** -- Adds supported stream setters.

## Unreleased - wrong FCS

- #1035: the datapath used frames with a wrong FCS.
- It did not read the MAC's error mark.
- The mark now crosses with the frame's last beat.
- Every receiver drops such a frame whole.
- These are audio, CRF, MAAP, gPTP and control.
- No counter of a Stream Input moves for it.
- No drop counter takes it for a loss either.
- It costs the next gPTP frame no stamp.
- The latency taps take no sample or delta from it.
- They count a timeout if it outlasts their guard.
- Frames that are too short are dropped too.
- `STAT_RX_FIFO_BAD_FRAME` counts every dropped frame.
- `STAT_RX_FIFO_GOOD_FRAME` leaves them out now.
- An accepted PDU is now known at its last beat.
- `LTAP_RX_D0` therefore reads longer by the frame's rest.
- `AVTPRX_TSD` and `CRF_DELTA` read lower by it.
- LATE and EARLY are judged at that later time.
- No register changes.

## Unreleased - a wrong FCS is counted

- #1292: the MAC never compared a received FCS.
- A damaged frame got no error mark.
- `STAT_RX_ERROR_BAD_FCS` always read 0.
- So a 0 from an older image proves nothing.
- Now each wrong FCS is marked and counted.
- This holds for whole octets, on GMII, MII and RGMII.
- Half octets at 100 Mb/s are not covered (#1298).
- `STAT_RX_FIFO_BAD_FRAME` counts these frames too.
- The datapath drops them now, see #1035.
- A MAC restart can still add one error (#1299).

## Unreleased - a fragment of one octet

- #1297: a fragment of one octet stayed in the MAC.
- It then stood in front of the next frame.
- So that good frame got a wrong FCS.
- Now the MAC drops the fragment at its end.
- It counts as one wrong FCS, as longer fragments do.
- A LiteEth patch does it: run `sw/litex/patches/apply.sh`.

## Unreleased - Sync at half the interval

- #1086: Milan v1.3 allows Sync at half the interval.
- The board already followed it; no logic changes.
- A new check tests 56.25 and 62.5 ms.
- Milan v1.3 gives receipt timeouts no minimum.
- One bench check and three table rows assumed one.
- They no longer do.

## Unreleased - playback delay, new grandmaster

- #1245: the I2S output holds 16 frames, 333 us.
- A new grandmaster could double that delay for good.
- It needed a rare moment, about one in a thousand.
- The target now counts both sides of the crossing.
- While the audio clock runs, the delay is now kept.
- Playback goes on without a gap when it fits.
- `I2SPB_TRIM` now reads the whole fill, about 16.
- Not healed: a stop of the audio clock (#1278).
- It leaves a longer delay until the next new grandmaster.

## Unreleased - counters notices on the cable

- #1252: a notification can wait behind the mailbox.
- The next one may not.
- So the two could come closer on the cable.
- The most is 5.1 ms, at 100 Mb/s.
- The wait is now 1007 ms, from 1001.
- `egress_bound.py` holds it to the hardware.
- No board has measured it.

## Unreleased - offset to the grandmaster

- #1007: the gPTP offset can now be read.
- `GPTP_OFFS` (`0x7F4`) holds the last offset, in ns, signed.
- `GPTP_OFFS_LO` and `GPTP_OFFS_HI` hold its PHC time.
- A read of `GPTP_OFFS` keeps that time for both.
- A time that stands still means no new offset.
- An offset beyond 2.1 s wraps.
- The three words are read-only.
- VERSION stays: it moves with a release.

## Unreleased - a REBOOT waits for the save

- #1210, #1220: a REBOOT's reload could meet a busy flash.
- It took a flash that failed or was slow.
- The reload then reads no bitstream.
- The PHY hold now waits for the saved-state writer.
- With nothing owed it lasts 3,500 ms, as before.
- At 12,000 ms the reload comes in any case.
- With a working flash the split keeps changes accepted after `nvm_alarm`.
- Two of its largest saves fit in the wait.
- The all-fabric build does not wait for a retry.
- The mailbox contract is 2.5: `F_NVM.OWED`.

## Unreleased - counters notices a full second apart

- #1234: two counters notifications could leave 999 ms apart.
- Milan allows one per second and descriptor.
- The clock counts whole milliseconds.
- The wait is now 1001 of them.
- This holds at the mailbox output.
- #1252 brings it to the cable.

## Unreleased - counters notices after 25 days

- #1186: a counters notification could stay unsent for 25 days.
- The last one was then over 24.8 days old.
- The next one now goes at once.
- The pace of notification retries had the same fault.
- Milan's one notification per second and descriptor stands.
- Once in 49.7 days one may wait 4 s.
- `GET_COUNTERS` always answered with the current counts.

## Unreleased - gPTP pin 24e1d387

- gPTP `24e1d387` brings PR #128, for #1337 and #1343.
- A step of our clock can fall inside an exchange.
- In our answer it falsified the turnaround time.
- The neighbour then computed a wrong link delay.
- Now such an answer gets no Pdelay_Resp_Follow_Up.
- The neighbour counts one lost response.
- In our own exchange a settime falsified our delay.
- That could drop asCapable for two exchanges.
- Now such an exchange measures nothing.
- The last good delay stays.
- The servo's steps and a settime from software count.

## Unreleased - gPTP pin 488cca09

- gPTP `488cca09` brings PRs #125 and #127.
- PR #127 cures gPTP #126.
- A detected neighbor clock step counts as one lost response.
- Before, it was taken as a clock rate.
- One such step could clear asCapable.
- The last good ratio and delay stay.
- The limit is a measured rate 488 ppm from nominal.
- A lasting wrong rate clears asCapable at the fifth exchange.
- At equal rates that is about 0.49 ms/s.
- A rate difference between the clocks moves that figure.
- Smaller steps still pass unseen.
- PR #125 only adds a make target for developers.

## Unreleased - gPTP pin 20a12f58

- Issue #1105 adopts gPTP `20a12f58`: PRs #119, #121, #123, #124.
- A link delay below -150 ns now clears asCapable.
- Before, a negative delay of any magnitude was good.
- Milan `4.2.6.2.7` keeps -80 to 0 ns.
- The lower bound leaves 70 ns of margin.
- Two good exchanges in a row requalify the port.
- A jump in t3 can spoil the next rate window.
- That exchange is then bad too.
- The CSR and GET_AVB_INFO still read 0.
- `gptp_plane`, `gptp_shadow` and the `milan_dp` leg grade it.
- `milan_dp` also checks the engine's signed delay.

## Unreleased - gPTP pin da2c4146

- PR #1036 adopts gPTP `da2c4146`, PR #117's fix for gPTP #116.
- It carries gPTP PRs #112, #114 and #115, not parent-visible.
- A 67- or 68-octet Announce held the Announce context.
- Every later Announce was then dropped until reset.
- So BMCA never adopted a better master.
- That breaks 802.1AS-2011 10.3.10.2.1.
- Each captured end of frame now releases the context.
- The ROM, the ports and the parameters are unchanged.
- Previously, 104 cases failed after those short Announce frames.
- All 104 now pass.

## Unreleased - model IDs follow descriptor bytes

- Issue #981: a changed AEM never keeps its model ID.
- Clause 6.2.2.8 requires a new ID.
- `AEM_LAYOUT_REV` goes from 3 to 4.
- Every hash-derived `entity_model_id` rotates; no other byte moves.
- The 1x1 TDM8 becomes `0x001BC55164069A22`.
- The 8x8 becomes `0x001BC5ECABAAE754`.
- The Arty pin `0x001BC50AC1000006` is unchanged.
- Builder gate 40 hashes every packed descriptor.
- The clause's excluded fields are masked first.
- It refuses a changed digest under an unchanged ID.
- It refuses a retired or reserved ID.
- `sw/builder/model_ids.json` is its ledger.
- Seven planted defects each turn it as required.

## Unreleased - 15-bit command_type

- Issue #891: split AECP decodes command_type as 15 bits.
- The u bit precedes it (9.2.1.2).
- Before, bit 14 was dropped: `0x4000` was taken as ACQUIRE_ENTITY.
- Its response echoed `0x0000`, another command's type.
- Such a command is now NOT_IMPLEMENTED.
- Its response echoes its own command_type.
- A probe's reply must carry command_type 3 with u clear.
- Two planted defects each fail a named check.
- The all-fabric processor still keeps 14 bits.
- Its fix is [Processor #222](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/222).

## Unreleased - AX7101 100 Mb/s, deferred

- Shipping and lab AX7101 images stay at gigabit GMII.
- #1032's 100 Mb/s mode is deferred to #1058.
- Reaching 100 Mb/s switches the MAC clock live.
- Only `--experimental-mii-live-switch` builds that mode.
- The builder refuses it for tracked files.
- MASTER-SLAVE faults change the PHY port type.
- The console reports the registers and link-down reason.
- SRP admits at the published rate.
- The deferred mode uses MII at 100 Mb/s.
- There the PHY confirms changed rates.
- Its ingress correction is 1702 ns, egress 568 ns.
- #1037 and #1054 track physical validation.

## Unreleased - pins 3ce71b76 and a795471c

- Issue #1013 adopts gPTP `3ce71b76` and stack `a795471c`.
- gPTP #109: a negative link delay is a good exchange.
- Before, a delay below -80 ns lost asCapable.
- The Sync path uses it signed, floored at -800 ns.
- 800 ns is good; 801 ns still clears asCapable.
- The CSR and GET_AVB_INFO still read 0.
- `gptp_plane`, `gptp_shadow` and the `milan_dp` legs grade it.
- Eleven planted defects each fail a named check.
- tsn-c-stack #37: a longer ENTITY_DISCOVER is accepted.
- Its first 56 octets after entity_id decide.
- Below 56 it is refused and counted, as before.
- The mailbox's `adp` frame limit stays 128 octets.
- No top-level port, parameter or register changes.
- The ROM ledger adds the row; `gptp_ucode.hex` changes.
- Each selected image routes as the base's, figure for figure.
- 8x8/1if: 45,810 LUTs, on ExtraTimingOpt.
- 1x1/1if: 32,582 LUTs.
- Both meet the build floor at every corner.
- VERSION is unchanged; the release step owns the bump.

## Unreleased - gPTP pin 1213ac5b

- Issue #994 adopts gPTP `1213ac5b`, PR #108 (gPTP #106, #107).
- It carries gPTP PRs #103 and #105, test infrastructure only.
- Taking the grandmaster role sends the first Announce at once.
- Before, an Announce at the timeout instant could pre-empt it.
- The cadence counts from that Announce (802.1AS-2011 Figure 10-15).
- A mastership runs on this oscillator.
- That is its LocalClock (802.1AS-2020 10.1.2.1).
- Taking the role always writes rate 0 to the PHC.
- Before, it kept the slave's last trim.
- Only an active slew applied the write.
- scaledLastGmFreqChange is the negated slave estimate.
- `gptp_shadow` grades both on the real PHC and transport.
- Its campaign plants both donor defects; each fails by name.
- It also grades the Announce credit through the ticket reserve.
- #997 tracks an AECP silence after a -100 ppm takeover.
- It reproduces at both pins.
- No engine or top-level port, parameter or register changes.
- The ROM ledger adds the row; `gptp_ucode.hex` changes.
- The release routes meet the build floor at both shapes.
- 8x8/1if: 46,246 LUTs, 375 fewer than the base `300da99b`.
- 1x1/1if: 32,639 LUTs, 41 fewer, on ExtraTimingOpt.
- BRAM and DSP are equal at both shapes.
- The owner accepted the donor's +455 LUTs at 8x8/1if.
- On this base that growth does not appear.
- VERSION is unchanged; the release step owns the bump.

## Unreleased - ADP's draw per link-up

- #970: ADP's first draws were not uniform.
- Every boot of one entity drew 640 to 890 ms.
- Sixteen neighbouring entity IDs drew within 5 ms.
- A LINK_UP also drew without a fresh sample.
- The stack now samples at each leave of DOWN.
- That is the startup draw and each qualified LINK_UP.
- A duplicate or disabled LINK_UP takes no sample.
- The seed sums the MAC address and the sample.
- It mixes the entity ID and the interface in.
- The sample is the platform's microsecond clock.
- Milan's draw ranges and the 6.0 s stand.
- tsn-c-stack moves to c3bff8f3 (PR #40) for it.

## Unreleased - the boot forms its link once

- #972: the split's boot forms its link once.
- A PHY holding the advertisement is not restarted.
- Holding it needs BMCR negotiating, as #840 asks.
- A forced or isolated PHY is renegotiated, never published up.
- The split's link word now resets to link down.
- Boards without an MDIO pair keep link up.
- So nothing is sent before the PHY's verified link.
- A datapath leg checks it from reset at both shapes.
- FR_NFR derives the declared 6.0 s discovery time.

## Unreleased - a link-up inside a loop pass

- #973: SRP's poll takes an UP the loop dispatched.
- A link-up after a pass's events no longer resets twice.
- A first UP keeps the clean startup participants.
- A DOWN still fails closed from the LINK register.
- Re-attach follows an up link with no LINK owed.
- An UP elided by a DOWN authorizes no later UP.

## Unreleased - 8x8 input clusters

- #584: every STREAM_PORT_INPUT owns an AUDIO_CLUSTER.
- Milan clause 5.3.3.8 requires one.
- The 8x8's port 0 owns the first TDM render channel.
- `TDM32 Out 0` renders on slot 0 of `tdm.dout`.
- The render master frames the bus, storing that slot alone.
- `BUS_SLOTS_P` is the bus; later slots carry zero.
- Ports 1 to 7 own one `Unrouted S<p>` cluster.
- Their mappings are stored but route nothing.
- `render_ports: first` binds it to STREAM_PORT_INPUT 0.
- The builder refuses a port with no cluster.
- Its refusal is named `STREAM_PORT_CLUSTER_MINIMUM`.
- The 8x8 model ID becomes `0x001BC5CFD464421E`.
- The 1x1 TDM8 and Arty artifacts are unchanged.
- Each 8x8 control image plans one more tile.
- That tile is recorded ROM debt owed to S14.
- No input cluster is backed by the loopback lane.
- The 8x8 builds no loopback lane, as before.
- `TDM32 Out 0` stands for the decision's first TDM8 channel.
- The owner approved all three points on #584 (2026-11-23).
- `milan_dp_render` gains `ship8`, the 8x8 at its pins.
- It elaborates the builder's own render parameters.
- Eight listeners feed it; slot 0 renders port 0's source.
- Slots 1-31 stay zero.
- Ports 1-7's mappings reach no slot.
- One record spans each fall or reset to its rebind.
- Only post-loss or post-reset events may render in it.
- `ship8-mutants` plants projection, adapter and bus faults.
- It also replays stale events, which the record refuses.
- The 8x8's build plan now lists `Unrouted S<p>`.

## Unreleased - the Mark II split ships

- #665 S13 flips the AX7101 configs to the split.
- Firmware runs ADP, ACMP, AECP, MAAP and SRP.
- The fabric keeps framing, timestamps, filters and media.
- A split image reads VERSION `0x0003_0060`.
- Its ENTITY firmware_version reads 3.96.0.
- An all-fabric image keeps `0x0002_0060` and 2.96.0.
- `milan_csr.sv` states `VERSION_SPLIT_MAJOR` beside `VERSION`.
- The datapath's `CTRL_SPLIT_P` selects it.
- Only the defaults ROM's word for `0x004` changes.
- `control.placement: all-fabric` keeps the all-fabric build.
- `BUILD_PLACEMENT=all-fabric ./build.sh ax7101` launches it.
- The processor stays until the full qualification.
- NFR-SCOUT-02 sets that order.
- `sim_split.cpp` pins the split VERSION and its major.
- `split_mutants.py` plants a split CSR at major 2.
- The UART grader accepts major 2 or 3.
- The bench gate is on #665.

## Unreleased - processor pin 801ef228

- Issue #883 adopts processor `801ef228` (PRs #218 and #219).
- The FPGA-gPTP pin stays `1616fc8f`.
- FPGA-gPTP PR #103 rides with the next adoption.
- A declaration now sends New twice, then its Join.
- 802.1Q-2018 Table 10-3 says so.
- JoinIn needs the Registrar IN (10.7.6.3).
- Before, the Domain and VID 2 sent one New.
- VID 2 also sent JoinIn with nothing registered (#860).
- MVRP now sends LeaveAll with nothing declared (10.7.9).
- Before, it fell silent with nothing declared (#857).
- READ_DESCRIPTOR(ENTITY) reports the last advertised available_index.
- IEEE 1722.1-2021 Table 7-2 requires it.
- Before, it read the AEM image's constant 0 (#858).
- No top-level port, parameter or register changes.
- The `milan_dp` crflic and notify legs grade all three.
- At the old pins those checks fail.
- Planted processor arms fail them in two campaigns.
- The #851 control now plants both of its layers.
- The best directive, ExtraPostPlacementOpt, is at +0.334 ns.
- Every corner meets the floor.
- Placement leaves 1 of 15,850 slices free.
- Against #854's route it moves -73 LUTs, +121 FFs.
- The resource gate passes all three endpoints.
- All three records are re-recorded.
- The [area budget](docs/design/AREA_BUDGET.md) gives the figures.
- The [pin page](docs/reference/SUBMODULES.md) gives the adopted changes.

## Unreleased - control-frame drop count

- Issue #854 makes the all-fabric tap count what it loses.
- `PP_DIAG[15:8]` counts control frames the tap's FIFO drops.
- The FIFO drops a frame it has no room for.
- It drops one longer than its 4,096 bytes too.
- It holds `tready` high while it drops them.
- The count read `tready`, so it never moved.
- It now reads the FIFO's own overflow indication.
- Each control frame lost counts once.
- A refused frame or a runt is not counted.
- The count saturates at 255.
- `pp_shadow` section `[DR]` grades it.
- `drops-mutant` plants eight defects, each caught.
- No port, parameter or register changes.
- The image now holds the count.
- Its best directive, ExtraPostPlacementOpt, is at +0.166 ns.
- Every corner meets the floor.
- Placement leaves 30 of 15,850 slices free.
- Against #851's route it grows 106 LUTs and 13 FFs.
- At ExtraPostPlacementOpt alone it grows 151 LUTs.
- There WNS rises by 0.054 ns.
- The resource gate passes all three endpoints.
- All three records are re-recorded.
- `check` exits 0 against them.
- The [area budget](docs/design/AREA_BUDGET.md) gives the figures.

## Unreleased - processor pin 044cb25f

- Issue #851 adopts processor `044cb25f` (PR #215, issue #214).
- It lands with #843's FPGA-gPTP `1616fc8f`.
- Each MRPDU now carries each attribute value once.
- That covers MSRP Domain, Talker and Listener values.
- It covers MVRP VIDs too.
- 802.1Q-2022 10.7.7 keeps one Applicant per value.
- A value in two VectorAttributes is two events.
- Clause 10.7.5.13 c) says so.
- So does 10.8.2.10.1.
- Before, a second hand-over in one window repeated it.
- The Domain repeated after a received LeaveAll and `periodic!`.
- MVRP repeated VID 2 after boot.
- A second message now rewrites the value's pending entry.
- A pending New stays New under a join.
- A later New or Lv replaces what is pending.
- The encoder searches its table before taking a push.
- Each pending entry costs one clock.
- No top-level port, parameter or register changes.
- Both processor ROM digests match the `92100657` rows.
- The `milan_dp` crflic leg checks every MRPDU on the wire.
- A planted encoder that never merges fails it.
- The image is the first with all four lab fixes.
- Its best directive, AltSpreadLogic_high, is at +0.210 ns.
- Every corner meets the floor.
- Placement leaves 21 of 15,850 slices free.
- Against #843's route it grows 207 LUTs and 83 FFs.
- On dev `1eb5289d` it grew 77 LUTs.
- The resource gate passes all three endpoints.
- All three records are re-recorded at the merge.
- `check` exits 0 against them.
- The [area budget](docs/design/AREA_BUDGET.md) gives the figures.
- The [pin page](docs/reference/SUBMODULES.md) gives the merge rules.

## Unreleased - processor pin 92100657

- Issue #845 adopts processor `92100657` (PR #213, issue #212).
- FPGA-gPTP stays at `135afd04`.
- A Stream Input may settle on an already registered Talker.
- That Talker attribute now applies at the settle.
- It may be a Talker Advertise or Talker Failed.
- Milan v1.2 5.3.8.5 asks this.
- So does 5.5.3.5.18 step 4.
- The input declares within one T-MRP-JOIN of the settle.
- Its SRP state, GET_RX_STATE and GET_STREAM_INFO follow at once.
- Before, it waited for the talker's next declaration.
- The port keeps one Talker registrar per Stream Input.
- Shipping N is 2: the AAF and CRF inputs.
- A value arriving while both are taken is not held.
- Its input still waits for the talker's next declaration.
- At the latest, the talker re-joins after the next LeaveAll.
- A port receives every Talker declaration of its VLAN.
- With more than two Talker values, most power-on settles wait.
- A re-bind to the same stream keeps its registration.
- A link down or up ends every Talker registration.
- A settled input's registration ends too.
- It reports a timed-out registration and withdraws its declaration.
- That input leaves the settled state.
- Milan v1.2 5.5.3.5.48 asks this.
- Its three stream-valid flags clear.
- `probing_status` becomes active when its talker is discovered, passive otherwise.
- The talker's next declaration alone does not return it.
- It must probe and settle again.
- A value registered meanwhile applies at that settle.
- 802.1Q-2022 Table 10-4: Flush! and Begin! give MT.
- LINK_DOWN is Flush!; LINK_UP is Begin!.
- Both processor ROM digests match the `a9e84b66` rows.
- No top-level port, parameter or register changes.
- The shipping route grows 503 LUTs and 478 FFs.
- Placement leaves 70 of 15,850 slices free.
- WNS is +0.198 ns; every corner meets the floor.
- The resource gate refused this growth on all three endpoints.
- It selects ExtraTimingOpt at +0.373 ns.
- That route leaves 15 of 15,850 slices free.
- The [maintainer decision of 2026-11-06](https://github.com/kebag-logic/milan-fpga/issues/845#issuecomment-6689114981) accepts the growth.
- The gate's records are re-recorded; `check` exits 0.
- The [area budget](docs/design/AREA_BUDGET.md) gives the figures.

## Unreleased - station MAC from reset

- Issue #839: the first MSRP PDU had an all-zero source.
- The SRP engine runs from reset.
- Firmware writes the station MAC in `configure_fabric()`.
- That write came after the first PDU was built.
- The datapath records each half's first CSR write.
- Until both are written, four transmitters cannot start.
- They are the processor lane, MAAP, AAF and CRF.
- Control-lane frames take octets 6 to 11 from the CSR.
- So a PDU built before the write still leaves correct.
- The gPTP plane is not held.
- Its program ROM carries the same station MAC.
- `milan_csr` and the register map's fields are unchanged.
- VERSION stays `0x0002_0060`.
- The `bootsa` leg boots through `milan_init()`'s own order.
- It grades every frame's source past ENTITY_AVAILABLE.
- Two more boots write one half, then the other.
- Two more enable MAAP, AAF and CRF from reset.
- Each source that offers a frame then must be held.
- The stamp must leave octets outside 6 to 11 unchanged.
- `bootsa-mutants` plants the shipped defect and eleven more.

## Unreleased - gPTP on the MII port

- Issue #829: the gPTP plane timed no MII frame.
- That port runs at 100 Mb/s.
- `phy.sink` holds each MII octet for two clocks.
- The launch observer read one octet per clock.
- Its delimiter check failed on the held preamble.
- So no frame was attributed.
- No launch record came, and the engine waited for one.
- Its event queue filled.
- The observer now counts an octet where `valid` and `ready` coincide.
- On GMII `ready` is a flop.
- It is 1 from the first clock after reset.
- The observer's own reset covers that reset.
- So no octet is held on GMII.
- The MII correction is 3770 ns.
- The GMII correction is 426 ns.
- `make -C tb/verilator/gptp_txts run-mii` runs the closed loop on this shape.

## Unreleased - AECP REBOOT resets the end station

- Issue #787 adopts processor `a9e84b66` for its #203.
- It is processor PR #209's merge commit.
- REBOOT of ENTITY 0 answers SUCCESS (IEEE 7.4.43).
- The processor then sends ENTITY_DEPARTING and raises `reboot_req_o`.
- The top adds that one output.
- `KL_reboot_ctrl` resets the end station on it.
- It waits up to 10 s for saved state.
- It then waits for the MAC to send every frame.
- `MilanMAC` flips a frame-end toggle at `phy.sink` for that.
- The MAC states its buffering.
- The wait's bound derives from it.
- The bound is 2 ms on the AX7101.
- It is 11 ms on the Arty.
- So ENTITY_DEPARTING reaches the wire before the PHY reset.
- It then holds the PHY reset for 3.5 s.
- Then it sends IPROG on an ICAPE2 port.
- The configuration reloads from flash as at power-on.
- `MilanMAC` instantiates the primitive and the PHY hold.
- IPROG follows the request by at most 13,505 ms.
- That bound is the AX7101's.
- No CSR or register field is added.
- The #396 power area's soft resets are AECP REBOOTs.
- Each soft reset grades its exchange and the gPTP relock.
- The UART smoke grades a reboot with `--after-reboot`.
- The behave SERVED table lists REBOOT.

## Unreleased - gPTP pin 1616fc8f

- Issue #843 adopts gPTP `1616fc8f`, PRs #99 and #101.
- An unknown TLV may precede the Follow_Up information TLV.
- A mastership sets the TLV values (11.4.4.3).
- Announce timeout follows the received interval (10.3.9.1).
- An Announce at the timeout instant ages the port first.
- A Pdelay response past Milan's 15 ms bound counts lost.
- clockAccuracy is per board: AX7101 `0x22`, Arty `0xFE`.
- The builder passes `gptp.clock_accuracy` to `--clock-accuracy`.
- An omitted key is `0xFE` (8.6.2.3 b).
- The AX7101 model ids move; the Arty's stay.
- The milan_dp gptp legs grade both values on the wire.
- No top-level port, parameter or register changes.
- The ROM ledger adds the gPTP row; `gptp_ucode.hex` changes.
- Its route is the first with both lab-fix pins.
- The best of three directives is AltSpreadLogic_high.
- It reaches +0.242 ns WNS, over the build floor.
- It uses 248 LUTs, 159 FFs and two DSPs more.
- That is against dev's best, ExtraTimingOpt at +0.234 ns.
- 16 of 15,850 slices remain.
- The gate refused the LUT and DSP growth.
- The 2026-11-06 maintainer decision accepts it.
- `route-1x1` is re-recorded; the standalone records stay.
- VERSION is unchanged; the release step owns the bump.

## Unreleased - gPTP pin 135afd04

- Issue #806 adopts gPTP `135afd04`, PR #95 (gPTP #94).
- The engine takes portEnabled (802.1AS-2011 10.2.4.11).
- `milan_datapath` drives it from `eff_link_w`.
- That is the PHY link, `LINK_CTRL[0]` and the guard's estimate.
- A link loss clears asCapable at once.
- It no longer waits for the fifth lost response.
- A disabled port starts no gPTP frame.
- Each link edge ends the Pdelay_Req cease.
- Milan 4.2.6.2.5 lists that toggle.
- A rise sends one Pdelay_Req at once.
- The 5-minute countdown exit is unchanged.
- The engine's one port change is `port_enabled_i`.
- `KL_gptp_shadow` adds the same input.
- No top-level port, parameter or register changes.
- The ROM ledger adds the gPTP row; `gptp_ucode.hex` changes.
- route-1x1 is 175 LUTs under the twelfth record.
- Against dev's route it adds 36 LUTs and 28 FFs.
- Slices fall by 11; 27 of 15,850 remain.
- Every corner meets the build floor.
- The slow corners' WNS is +0.032 ns.
- The record holds +0.440 ns, tolerance 0.25.
- Before #818 the gate refused that 0.408 ns fall.
- Under #818 that fall is a WARNING.
- Timing recovery is ruled under #814/#818.
- The best directive meets the build floor at every corner.
- ooc-1x1 and ooc-8x8 equal the record in every figure.
- VERSION is unchanged; the release step owns the bump.

## Unreleased - gPTP pin f97c1803

- Issue #803 adopts gPTP `f97c1803`, PRs #92 and #93.
- A 375 ms Sync timeout ages the grandmaster (gPTP #89).
- That applies while gmPresent holds (Figure 10-13, Cor1).
- With no other peer, this station becomes grandmaster then.
- A priority1 255 grandmaster stays; its timeout clears sync only.
- asCapable clears at the fifth lost Pdelay response (gPTP #90).
- A duplicate Pdelay_Resp resets the exchange (gPTP #91).
- Announce qualification keeps only a) to c) (gPTP #88).
- The clause is 10.3.10.2.1.
- A path count other than stepsRemoved+1 is accepted.
- So is a path head other than the grandmaster.
- The path is copied as received, head included, plus thisClock.
- An empty path trace TLV gives `{thisClock}`.
- Without a TLV, the previous pathTrace stays (gPTP #87).
- GET_AS_PATH serves entry 0 from the engine's head.
- Entry 0 was the grandmaster identity.
- Its clause is IEEE 1722.1-2021 7.4.41.2.
- The AS_PATH notification compares entry 0, not the grandmaster.
- The engine path output gains entry 0.
- That is the engine's one port change.
- No top-level port, parameter or register changes.
- `KL_gptp_shadow.pub_path_o` widens with the engine's.
- It carries eight entries from entry 0.
- Its test wrapper `gptp_shadow_wrap` adds `pub_path_head_o`.
- Two parent companions adapt the wrapper, datapath and benches.
- The ROM ledger adds the gPTP row; `gptp_ucode.hex` changes.
- The physical gPTP leg spans one more Pdelay interval.
- Its nightly suite deadline rises to 6900 s.
- Its job's timeout rises to 145 minutes.
- route-1x1 is 211 LUTs under the twelfth record; tolerance 500.
- That record has dev `e78472ff`'s synthesis inputs.
- This adoption adds 53 FFs and 54 slices.
- Sixteen slices remain free; WNS is +0.303 ns.
- VERSION is unchanged; the release step owns the bump.

## Unreleased - processor pin f65c8ff7

- Issue #799 adopts processor `f65c8ff7` (PRs #204, #207, #208).
- FPGA-gPTP stays at `55680bff`.
- Processor #202: a MAAP conflict moves a declared Stream ID.
- The new ID keeps the upper 48 bits.
- It is declared at once, without a LeaveAll wait.
- The 802.1Q wait guards only a returning StreamID.
- Milan Table 5.3 allows another Stream ID.
- `src_stream_id_o` publishes each source's current ID.
- `KL_pp_shadow` passes it out; the AAF and CRF frames carry it.
- An output's GET_STREAM_INFO stream_id is that ID.
- A TCTX unique ID no longer reaches the wire.
- STRMW talker SID words keep a source's first ID.
- milan_dp's `sidmove` and `sidmove8` legs drive a real conflict.
- The torture plan no longer expects a two-LeaveAll wait.
- Processor #205: unknown-source GET_TX_STATE echoes the listener fields.
- Milan Table 5.46 gives them.
- Processor #206: an unsettled input reports no stream fields.
- Its three Table 5.9 flags stay clear.
- This closes #790; `[GSI]` G11 and `pp_shadow` `[GSI]` grade four cases.
- `make gsi-mutants` plants the pass-through in the processor copy.
- Both processor ROM digests match the `ed211803` rows.
- The top adds one output; no parameter or register changes.
- Mailbox contract 2.4 publishes each source's current Stream ID.
- `KL_mbx` adds `pub_src_sid_o`; #665's firmware writes it later.
- The publication census maps both stamps to `SRC_SID_LO`.
- Issue #800 tracks the 8x8 MAAP source index width.
- The resource gate re-baselines under an owner decision.
- The route grows 753 LUTs and 499 FFs.
- 70 slices stay free; Mark II (#640) recovers the area.

## Unreleased - processor pin ed211803

- Issue #780 adopts processor `ed211803` (PR #201, issue #200).
- GET_AVB_INFO on another descriptor answers NOT_SUPPORTED (11).
- It answered NOT_IMPLEMENTED (1) since #177.
- IEEE 1722.1-2021 Table 7-141: 11 is an unsupported target.
- Only its target, a type other than AVB_INTERFACE, is unsupported.
- The command is echoed at its own length, as before.
- An absent AVB_INTERFACE index still answers NO_SUCH_DESCRIPTOR.
- A command under cdl 16 still answers BAD_ARGUMENTS.
- No parent test, model or document expected status 1 here.
- Both processor ROM digests match the `93fb0b2d` rows.
- No port, parameter or register changes.

## Unreleased - per-source TSpec

- Issue #774 declares each source's own TSpec.
- Milan v1.2 Table 4.4 sets it per format.
- The CRF output declared the AAF value, 217.
- Table 4.4 gives CRF with one timestamp 28 + 1.
- `KL_pp_shadow` now takes one MaxFrameSize per source.
- Each AAF talker declares 24*N + 24 + 1 as before.
- The CRF output declares 29 from `KL_crf_tx`'s PDU.
- `tb/verilator/milan_dp` grades it in `[TSPEC]`.
- `obj_crflic` runs it on the 1x1, `obj_tspec8` on the 8x8.
- `make crflic-mutants` plants talker 0's value everywhere.

## Unreleased - talker capture-to-wire latency

- Issue #773 corrects #770's AAF stamp.
- At 125 us each AAF PDU left after its stamp.
- The stamp's base is the PDU's first frame instant.
- The PDU leaves 112 to 149 us after that instant.
- The AAF stamp now adds eight sample periods first.
- Six estimate the crossing: the PDU's sample span.
- Two are Milan's 5.3.7.6 fixed delay.
- The delay is derived from the talker's own path.
- A delay above 125 us refuses to build.
- The CRF output adds Equation (14)'s TC.
- TC is two periods at 1x1 and one at 8x8.
- Both terms are whole periods, so the grid holds.
- GET_STREAM_INFO still reads the offset alone.
- End-to-end latency is the offset plus 166,667 ns.

## Unreleased - media clock phase

- Issues #632 and #764 phase the followed media clock.
- Milan v1.2 7.6.1 asks for both.
- The servo locked frequency only before.
- Each engagement kept whatever phase its pull-in left.
- The servo now phases the domain media event to CRF.
- The phase term rides the servo's own integrator.
- It is type 2, slew-limited to 0.5 ppm.
- Its pole is 0.944 per window: 8.9 s.
- The integrator now keeps eight fractional bits.
- Flooring odd errors drifted up to 1.95 ns/s.
- The domain media event is each frame's pin instant.
- One event serves every interface of the clock domain.
- Each interface derives its own latency constants.
- The CRF output stamps every 96th domain event.
- Its free-running divider is retired.
- The AAF talkers stamp their frame's pin instant.
- The capture crossbar banks that instant with the frame.
- Capture age and pair offset leave the timestamp.
- Both outputs stamp the same frame instants (4.3.5).
- Once settled those sit within 5 % of a period.
- That is IEEE 1722-2016 10.8 and 4.3.5.
- `MCSRV_STAT[9]` now reads the phase settled.
- Each phase sample is unwrapped against a tracking reference.
- Samples either side of +/-Ps/2 no longer cancel.
- Settled needs every sample of four full windows in band.
- A hold on a window's closing edge drops its correction.
- AAF stamps the offset as set (5.4.2.9).
- Only CRF rounds it, by Equation 14.
- GET_STREAM_INFO reads AAF as set (5.4.2.10.2).
- It reads the CRF offset as applied.
- SET_STREAM_INFO still echoes the value set (5.4.2.9).
- Pushes need a changed value set (5.4.5.2).
- That gate is the processor's; pin `93fb0b2d` carries it.
- Rounding past 2^32 ns keeps its carry.
- The CRF timestamp adds it; AAF needs 32 bits.
- GET_STREAM_INFO reads such a row as 0xFFFFFFFF.
- The I2S blend's frame now closes on its I2S pair.
- The I2S capture's pairs ride their own strobe again.
- They carried the previous pair, a frame older.
- No top-level port changes; `RENDER_STAT`'s fields change below.
- AAF following keeps the rate loop alone.
- The listener now presents every sample at its presentation time.
- `KL_render_queue` replaces the #386 setpoint stage on the TDM path.
- It places each event in the frame its timestamp names.
- Each interface reads the frame its own out-lead names.
- Two block RAMs per 8-channel stream hold 2.126 ms.
- Late and too-early events are dropped and counted.
- Each event is judged on its own frame.
- Untimed PDUs are dropped and counted.
- No PHC step, identity or source change re-centres it.
- The #386 recentres and #387's render re-base retire.
- #645's settle recentre stays, for the LOOP queues only.
- `RENDER_STAT` (`0x8DC`) reads lead, idle, convergence and refusals.
- The Arty I2S DAC keeps its own fill law.
- VERSION is unchanged; the release step owns the bump.
- `tb/verilator/media_phase` proves the loop and the interfaces.
- It grades the in-tree blend and four AAF offsets too.
- Its `make mutants` target plants forty defects.
- `render_queue` grades the stage byte-exact against a model.
- `capture_coherence` grades the talker's stamps at the TDM pins.
- The bench proof follows after merge.
- The resource gate re-baselines under two owner exceptions.
- The route grows 500 LUTs, 107 slices and 2 RAMB18.
- 15 slices stay free; Mark II (#640) recovers the area.
- A gmstep control now stops the talker at GM B.
- FPGA-gPTP #82's boot pulse had stopped it first.
- Dev's own campaign failed the same way.
- The gmstep leg now records that boot pulse.
- A new control removing the pulse must fail.

## Unreleased - pins 93fb0b2d and 55680bff

- Issue #771 adopts processor `93fb0b2d` and gPTP `55680bff`.
- The processor pin carries PRs #173 to #175 and #180.
- It also carries #182, #183, #187 and #191.
- It also carries #194 to #199.
- Every processor elaboration guard is now a `$fatal` (#151).
- One command model generates the AECP dispatch data (#73).
- An unchanged SET_CONFIGURATION index pushes no notification (#178).
- A missing configuration index answers NO_SUCH_DESCRIPTOR (#179).
- GET_AVB_INFO on another descriptor answers NOT_IMPLEMENTED (#177).
- SET_STREAM_INFO also accepts the 2013 48-byte body (#176).
- The notification router's select reads registers only (#181).
- Without a peer Domain, the MSRP Domain re-joins JoinMt (#184).
- The TSpec MaxFrameSize port is now per source (#190).
- The wrapper drives every slot with its one value.
- READ_DESCRIPTOR CONTROL serves the IDENTIFY value (#185).
- Both unlock notifications carry flags UNLOCK (#186).
- A rebind keeps the owed Listener Leave (#188).
- REGISTERING_FAILED follows the registered type (#189).
- Started/stopped changes notify every controller, the requester included (#192).
- SET_STREAM_INFO's notification compares the stored offset (#632).
- Sinks on one StreamID share one Listener declaration (#193).
- gPTP #78 adds nothing: its tree is the previous pin.
- From reset, this station is its own grandmaster (gPTP #82).
- Its path is `{thisClock}` until a peer is elected.
- As grandmaster, sync is set and `tu` clear (gPTP #84).
- A grandmaster change arms the Annex B.1.1 holdover.
- The published path appends thisClock (gPTP #85).
- So GET_AS_PATH gains one identity, up to eight.
- Eight or more received entries serve their first eight.
- There the count stays 8, without thisClock (gPTP #86).
- Eight parent patches adapt evidence, wrapper and harness rows.
- The ROM ledger adds both pins' rows; two ROMs change.
- The resource gate re-baselines under an owner exception.
- The route grows 770 LUTs over dev's own route.
- Mark II (#640) addresses that growth.
- VERSION is unchanged; the release step owns the bump.

## Unreleased - processor pin 2ad2f845

- Issue #682 adopts processor `2ad2f845`.
- That pin carries processor PRs #156 and #159 to #162.
- It also carries #164.
- GET_COUNTERS notification spacing is now measured at grant (#148).
- Later MAC stalls remain a wire-gap limitation.
- The capture harness finishes frames crossing its observation boundary.
- That extension stops after at most 2,048 cycles.
- C11 documents the landed byte interfaces and TX backpressure.
- It also documents complete FCS-good RX frames.
- SRP registrar expiry precedes same-clock reception (#134).
- Lv and LeaveAll finish MT; New and Join renew IN.
- A held DEREGISTER waits for the notification round boundary (#158).
- Subsequent controllers keep their notifications.
- Its contents stay unchanged, but delivery can arrive later.
- Existing declarations now precede use (#22).
- The parent analysis budget has zero processor findings.
- Domain and link-edge notification triggers gain tests (#42).
- The parent still owns GET_AVB_INFO mapping words.
- The processor top remains byte-identical to `ead80360`.
- No port, parameter or register changes require parent adaptation.
- The resource gate records this image as baseline F.
- The ROM ledger adds `2ad2f845` rows; both ROMs are unchanged.
- The capture census, receipt and product firmware remain unchanged.
- After merge, the manager repeats #608 withdrawal cycles.
- The manager also reads #658's default map.
- VERSION is unchanged; the release step owns the bump.

## Unreleased - power-on audio maps

- Every dynamic stream port powered up unmapped (#658).
- A controller saw no mapping until it added one.
- Now stream channel c maps to the port's cluster c.
- That holds below the smaller of channels and clusters.
- AX7101: TDM8 In slot c feeds talker channel c.
- Listener channel c renders on TDM8 Out slot c.
- Both crossbar RAMs hold that map from boot.
- A restored narrower format comes back with its map clipped.
- Milan 5.4.2.7 still refuses an orphaning format.
- So narrowing a listener first needs REMOVEs.
- The CSR map window refuses writes.
- That lasts until one sweep after the restore's terminal.
- No port, register field or parameter changes.
- VERSION is unchanged; the release step owns the bump.
- `tb/verilator/milan_dp` proves it in `[DYNMAP]`.
- It also stages the boot window's guard arms.
- `make dynmap-mutants` plants 13 defects over three legs.

## Unreleased - processor pin ead80360

- Issue #661 adopts processor `ead80360`.
- That pin carries processor PRs #144 to #147 and #149.
- It also carries #150 and #152 to #155 and #157.
- A silent NVM device is answered after 1,000 ms.
- The port's error carries the new cause DEADLINE.
- The change then fails three attempts and raises `nvm_alarm`.
- `nvm_backed` is revoked instead of pending for ever.
- Quarantine is still never released by time alone.
- `NVM_MEM_TMO_CYC_P` sets that deadline; `KL_pp_shadow` keeps its default.
- The D3 writer and walk now also carry user names.
- Name pending still uses the sticky live-write term.
- Channel maps are the parent's to persist (#637).
- GET_DYNAMIC_INFO and ACMP stream steps no longer overlap.
- `available_index` resets to 0 after ENTITY_DEPARTING.
- The packer lints every descriptor model by default.
- The 8x8 configuration declares its #584 cluster waiver.
- The duplicate parent L6/L10 image checker is retired.
- Three area lanes move processor storage into distributed RAM.
- The resource gate records this image as its baseline.
- The ROM ledger adds `ead80360` rows; both ROMs are unchanged.
- The capture census and product firmware are unchanged.
- VERSION is unchanged; the release step owns the bump.

## Unreleased - CRF unbind counts its unlock

- A locked CRF input's unbind left MEDIA_UNLOCKED unmoved (#653).
- Only the 100 ms silence timeout counted the unlock.
- Until then, Table 5.6 read the input as synchronized.
- `KL_crf_rx` now counts it, dropping lock, at the bind fall.
- The AAF inputs already did this (task #32).
- The later timeout finds no lock and counts nothing.
- STREAM_INTERRUPTED still never counts an unbind.
- Simulation shows the UNBIND_RX response leaving before the counters push. The hardware order in #653 awaits a bench capture.
- `CRF_CTRL[31]` now falls at the unbind.
- So do the CRF lock's datapath consumers.
- They saw it up to 100 ms later.
- No port, register field or parameter changes.
- `KL_crf_rx` out of context: Yosys LUTs 433 to 368.
- Vivado LUTs 373 to 352; FFs stay 544 in both.
- VERSION is unchanged; the release step owns the bump.
- `tb/verilator/milan_dp` proves it in `[UNB]`; `make unb-mutants` plants five defects.

## Unreleased - AAF or CRF media-clock following

- Issue #629 implements the [media-clock following design](docs/design/MEDIA_CLOCK_FOLLOWING.md).
- The media clock follows one selected source.
- The choices are INTERNAL, CRF and each AAF Stream Input.
- FR-CLK-03 and FR-CLK-04 follow the owner decision.
- That reverses #389 option (a) for AAF Stream Inputs.
- The builder admits `input_stream` again.
- It emits one source per AAF listener.
- Sources are listed by class: INTERNAL, CRF, then AAF.
- INTERNAL is 0 and CRF is 1.
- AAF input k is source 2 + k.
- All five shipping configurations declare them.
- Every regenerated image moves its `entity_model_id` once.
- RELEASE NOTE: every unit refuses its saved state once.
- That happens on the first boot after the update.
- No saved record is restored, the clock source included.
- The domain comes up on INTERNAL, its initial index.
- `KL_aaf_clock_meter` measures the selected AAF input's media clock.
- It takes the 48 kHz Base format only.
- That format carries 6 samples per PDU.
- It keeps the mean of each group of 16 PDUs.
- A deviation beyond 4,096 ns restarts its history.
- Its rate is a two-point difference over 4.096 s.
- A lost PDU voids only its own group.
- `KL_mmcm_drp_servo` takes a one-bit select and one reference.
- Its state machine and arithmetic are unchanged.
- A source switch holds the trim and re-acquires.
- Each switch requests one media-clock restart.
- The meter's timeout also requests one.
- So does a toggle of the followed stream's `mr`.
- CLOCK_DOMAIN LOCKED and UNLOCKED now include servo lock.
- That term applies only while a stream is followed.
- The grid aligner and NCO run at INTERNAL too.
- So at INTERNAL the plan drift is aligned away.
- KNOWN RISK: INTERNAL accuracy rests on the oscillator grade.
- Plan A sits 10.64 ppm under nominal.
- The limit is Milan v1.2 section 7.4.
- It then needs an oscillator within 39 ppm.
- The owner assumes the grade adequate.
- The grade is unconfirmed.
- `AAFM_STAT` (`0x8E0`) and `AAFM_RATE` (`0x8E4`) are new.
- Both are read-only live words.
- They read zero without an AAF clock source.
- No other CSR address, width or access moves.
- VERSION remains `0x0002_0060`; the release step owns the minor bump.
- Issue #629 carries the design, the rulings and the evidence.

## Unreleased - processor pin 631eeb34

- Issue #635 adopts processor `631eeb34`.
- That pin carries processor PRs #135 to #140 and #142.
- An AECP command past its 100 ms deadline is answered.
- Its answer is ENTITY_MISBEHAVING unless a refusal was already chosen.
- A command that had already changed state answers for itself.
- Non-AEM messages on that path answer NOT_IMPLEMENTED, echoed.
- So does a non-AEM command whose response memory fails.
- GET_MILAN_INFO is one; at `b2db3a97` it answered ENTITY_MISBEHAVING.
- Processor PR #140 cites Milan Table 5.19 for this.
- AECP and ACMP work now serialize by hazard class.
- Locked `SET_SAMPLING_RATE`, `SET_CLOCK_SOURCE` and `SET_CONTROL` refusals carry the value in force.
- `SET_CONTROL`'s out-of-range refusal carries it too.
- GET_AUDIO_MAP serves pages of 63 to 71 records whole.
- READ_DESCRIPTOR carries the current values a SET stored.
- A restored value reads back the same way.
- The ADPDU configuration index follows SET_CONFIGURATION.
- Unsolicited SET_STREAM_INFO carries the 84-byte SET body.
- `KL_pp_shadow` ties the new identify button input to 0.
- `EN_IDENTIFY_NOTIF_P` stays 0, so IDENTIFY_NOTIFICATION stays off.
- SET/GET_CLOCK_SOURCE are graded over ten sources for #629.
- The ROM ledger adds `631eeb34` rows; `ucode.hex` changes.
- The capture census and product firmware are unchanged.
- VERSION remains `0x0002_0060`; the release step owns the minor bump.

## Unreleased - processor pin b2db3a97

- Issue #70 lane 2 adopts processor `b2db3a97`.
- That pin carries processor PRs #132 and #133.
- The processor's D3 writer writes and restores the scalar records.
- They are configuration, sampling rates and clock sources.
- Both stream formats and the presentation offsets are included.
- Channel maps and user names still have no record writer.
- The restore runs the binding walk, then the D3 walk.
- AECP is held from reset until the D3 walk's terminal.
- One AECP command waits; later ones are dropped and counted.
- Side-port snapshot word 37 counts those drops.
- ADP advertises only once the restore is done.
- `PP_STAT[16]` reports a CLOSED restore: fail, never done.
- `PP_STAT[17]` reports a roll-back to DEFAULTS.
- `PP_STAT[20:18]` and `[22:21]` carry both walks' abort causes.
- `PP_STAT` done, fail and blank combine both walks.
- Only a blind walk reads blank beside fail.
- Saved-state pending takes the D3 writer's unflushed records.
- The dynamic-state dirty level leaves pending and stays diagnostic.
- The restore deadlines and write backoff derive from the clock.
- Every firmware boot path now starts the restore walk.
- A shape-mismatched record set runs it blind.
- The restore wait ends on done or CLOSED.
- `test_boot_walk.py` grades five boot paths per shape.
- The AEM image loads and CRC-checks before `nvm_boot()`.
- Gate 1b keeps the pinned verdict across that call.
- The pins are decided by address on a linked image.
- Writes via pointers without a verdict relocation stay outside them.
- Examples: a literal, another object's overrun, a run-time pointer.
- Service stretches are charged from the first heartbeat opportunity.
- The capture receipt and service figures are re-measured.
- Every harness that sends AECP starts the walk first.
- A received LeaveAll restarts the leavealltimer and goes Passive.
- The talker licence waits for the stream VID's MVRP join.
- The crflic `[C]` phase grades that restart and holds three exchanges.
- VERSION remains `0x0002_0060`; the release step owns the minor bump.

## Unreleased - frame-atomic TDM capture

- Issue #617 makes the talker's TDM capture frame-atomic.
- Every AAF column now carries one TDM frame.
- A frame publishes whole when its last pair lands.
- Each media-tick walk reads one snapshot of it.
- Earlier pairs wait for their frame to complete.
- Pair delay grows by 1.68 to 15.75 us.
- [Talker capture handoff](docs/design/TIME_SYNC.md#talker-capture-handoff) tables the exact change.
- The walk and `SLIP_TDM` share one crossing: close against tick.
- The grid aligner now keys on that frame close.
- It sees the tick one cycle late; keep-off 256 cycles.
- No settled CRF lock repeats or skips a frame.
- Measured converging to +/-100 ppm relative rate.
- Recorded converged to +/-150 ppm.
- The rate is the TDM frame against the local clock.
- Only acquisition may repeat and skip, net zero.
- [The guarded crossing](docs/design/TIME_SYNC.md#the-guarded-crossing) states the measured envelope.
- `SLIP_TDM` counts the talker's own repeated and skipped frames.
- `KL_media_nco` now ends a period at or past its end.
- A trim update on any cycle no longer loses ticks.
- A late update is a one-cycle phase step instead.
- The render path and channel-map semantics are unchanged.
- `tb/verilator/capture_coherence` grades drift in INTERNAL and CRF.
- It sweeps CRF engagement phases densely through the crossing.
- It binds the datapath's own keep-off declaration.
- Its build refuses a datapath aligner bound to anything else.
- Its mutation arm runs in parallel, one build per CPU.
- A failed build prints its compiler and make output.
- VERSION remains `0x0002_0060`; the release step owns the minor bump.

## Unreleased - processor pin 16be6768

- Issue #580 adopts processor `16be6768`.
- The packer rejects body/key type and index mismatches.
- The processor documents descriptor ownership.
- [Processor #122](https://github.com/Mister-M-alt/protocol-processor-control-plane-avb-milan/issues/122#issuecomment-5853884588) retains Milan 5.3.3.8's cluster minimum.
- The zero-cluster 8x8 input pools violate that minimum.
- Parent [#584](https://github.com/kebag-logic/milan-fpga/issues/584) owns the D8 product correction.
- All five configurations retain identical AEM images and builder outputs.
- The ROM ledger adds current rows and retains earlier pins.
- The capture was re-measured at the adopted processor pin.
- The receipt identifies the measured parent tree and processor pins.
- Each of the six traffic arms contains 16 captures.
- The 8x8 maximum remains below 24.5 ms.

## Unreleased - pending follows live writes

- Issue #502 advances the processor pin to `870ff88a`.
- Accepted name writes now raise saved-state pending immediately.
- Actual parent phase-5 map writes raise the same sticky source.
- Unchanged map records raise nothing.
- The backend samples each pulse on its accepting edge.
- Command marks retain their later completion meaning.
- Neither group has a record writer; pending clears at reset.
- K10/K12 run real commands through the shipping datapath.
- A late-mark mutant must fail both durability checks.
- Firmware and the CSR layout remain unchanged.

## Unreleased - processor pin 0922e434

- Issue #567 advances the processor from `990f9652` to `0922e434`.
- Processor PR 118 records the October MVU waiver.
- Its tests pin unsupported-command responses, including under lock.
- Processor PR 119 completes the integration parameter inventory.
- Its checker compares the guide, diagram and top declarations.
- Parent parameter bindings agree with that inventory.
- The repository generator refreshes the submodule diagram and pin text.
- Processor HDL and ROM generator sources are unchanged.
- The repository tool recorded ROM digest rows for `0922e434`.
- Their digests match the `990f9652` rows.
- Parent RTL and VERSION are unchanged.

## Unreleased - CRF servo holds through PHC slew

- Issue #545 isolates the media loop from policy correction.
- Overlapped windows hold the integrator, trim and lock.
- The partial window after completion is also discarded.
- Clean windows resume without acquisition.
- `MCSRV_STAT[15:10]` counts these discarded windows too.
- The gPTP processor pin advances to `5dce647a`.
- Its registered level follows measured completion, without a timeout.
- The repository recipe regenerates the ROM digest ledger.
- Silicon-scale tests cover +/-100 us at 200 ppm.
- Connected tests drive the level from real Sync pairs.
- Removal, tie-off, tail and tally controls must fail.

## Unreleased - render setpoint state

- Issue #443 adds `RENDER_STAT` at `0x8DC`.
- It exposes selected-listener fill, prefill and convergence.
- The upper half holds the global saturating rail count.
- Absent stages supply structural zero.
- Rail and underrun events do not raise `STREAM_INTERRUPTED`.
- VERSION remains `0x0002_0060`; the release step owns the minor bump.
- [The recorded decision](https://github.com/kebag-logic/milan-fpga/issues/443#issuecomment-5826779078) follows the existing `GPTP_DROPE[31:16]` deferral.

## Unreleased - processor pin 990f9652

- The processor pin moves from `09f9bf38` to `990f9652` (#508).
- Processor issues 92 and 93: saved bindings survive the walk.
- The walk now has a deadline: 20 ms by default.
- The ACMP listener waits from reset for the walk.
- So `PP_CTRL[1]` must start the walk on every boot.
- The firmware's `nvm_boot()` already does; the harnesses now do too.
- Processor issue 94: a descriptor-memory guard holds a late burst.
- No port changes; the guard's debt output stays internal.
- Processor issues 43 and 49: GET_STREAM_INFO reads processor state.
- Input probing and ACMP status come from the listener record.
- Input failure code and bridge id come from SRP.
- Input selectors 5 and 7 never reach the datapath.
- Its bound/settled approximation and zero bridge id are gone.
- It leaves the input failure-code byte of selector 4 zero.
- Every change of those fields pushes GET_STREAM_INFO once.
- Processor issue 112: a re-declaration drops the grant until evaluated.
- `LWSRP_STATUS[9]` and `LWSRP_SLOPE` follow as diagnostics.
- The per-source real grant also qualifies the licence (#551).
- A round that meets a pending declaration now publishes nothing.
- Processor issue 116: parent-gate comments and mutation deadlines corrected.
- No behavior or external port changes; parent ratchets stay unchanged.
- Processor issue 113: latency-only input changes now push GET_STREAM_INFO.
- Unchanged refreshes stay silent; simultaneous field changes coalesce.
- Its ROM digests are re-recorded; the images are unchanged.
- `tb/verilator/milan_dp` `obj_notify` grades the seam in `[GSI]`.
- `make gsi-mutants` holds its eight failing arms.
- VERSION is unchanged; the release step owns the bump.

## Unreleased - one media event per PHC step

- Issue #387 decided a PHC step's media reaction.
- The [#602 ruling](https://github.com/kebag-logic/milan-fpga/issues/602#issuecomment-5859297355) reverses its PHC-only restart obligation.
- A PHC-only re-base leaves `mr` and MEDIA_RESET unchanged.
- That holds under INTERNAL and CRF selection.
- `tu` and its holdover still signal the discontinuity.
- Source changes and selected-CRF causes still request restarts.
- The render stage re-centres once, on the step.
- A grandmaster identity change no longer re-centres it.
- So a change that steps counts one re-base, not two.
- Software settime and plane-off adjtime are steps too.
- A PHC-only step leaves any genuine pending restart alone.
- A second genuine request merges with a pending restart.
- A restart stays pending until its level is sent.
- Exactly one toggle follows; nothing is cancelled.
- Before, a second request flipped the target back.
- Neither restart then reached the wire.
- The restart target is therefore per stream.
- The `milan_dp` gmstep leg grades exclusion and genuine restarts.
- Five negative controls run in the default sweep.
- `make gmstep-mutants` plants the full documented inventory.
- Option-off checks compare `mr` across each PHC event.
- Coincident CRF toggles still propagate during a PHC step.
- `tkdiag` T17 grades the merge; T18 grades its end.
- Four mutants must fail them.
- No CSR moves.

## Unreleased - licence and LeaveAll scope

- Silicon streamed the CRF output before any Listener Ready (#530).
- Every talker gate read the processor's raw admission verdict.
- The Talker Advertise declaration alone raises that verdict.
- The gates require ACTIVE and the real per-source grant (#551).
- ACTIVE needs a Listener Ready or Ready Failed as well.
- That covers the CRF licence and every AAF talker gate.
- `CRFT_CTRL[6]` and `LWSRP_STATUS[8]` follow.
- So do the `0x82C` talker lobs above index 0.
- `LWSRP_STATUS[9]` remains the OR of real admission grants.
- `LWSRP_SLOPE` remains their diagnostic sum; no shaper consumes it.
- ACTIVE includes three published rounds of optimistic admission.
- An early Listener Ready can raise ACTIVE before real admission.
- Each declaration clears its registered Listener first.
- A refused stream can keep ACTIVE until optimism expires.
- Refused re-declarations cannot open CRF or AAF licences.
- No `STREAM_START`/`STREAM_STOP` pair, interval-counter reset or PDU follows.
- The grant now waits for the current TSpec (#112, #508).
- Pending rounds hold other grants, the slope sum and over-limit.
- `LWSRP_STATUS[6]` remains raw ACTIVE ORed over all sources.
- The default licence simulation covers identical and changed TSpecs.
- Its unwarmed refusal arm is a required pass.
- Grant-removal mutants must fail its refused-source checks.
- Both histories add 3--5 cycles on the two-source fixture.
- See the licence leg README for per-source, per-phase cycle counts.
- Ordinary Listener Ready arrivals add no cycles.
- A bound CRF talker also ended its own bursts.
- The processor pin moves to `09f9bf38` (processor issue 106).
- Its LeaveAll now flags every MSRP attribute type.
- It applies a received LeaveAll per attribute type.
- Its ROM digests are re-recorded; the images are unchanged.
- FRAMES_TX read 16: Table 5.4 counts intervals, not PDUs.
- `CRFT_COUNT` is the PDU total; its row now says so.
- VERSION is unchanged; the release step owns the bump.
- No descriptor changes.
- `tb/verilator/milan_dp` `obj_crflic` proves it at compressed time.
- `make crflic-mutants` holds its failing arms.

## Unreleased - CRF input counters served

- The CRF Media Clock Input's counters mask was empty.
- Controllers therefore rated the entity IEEE 1722.1 only (#529).
- `KL_crf_rx` already kept all ten Table 5.16 counters.
- The root now serves them for STREAM_INPUT `N_STREAMS`.
- Each is 32 bits wide, at its Table 7-157 quadlet.
- `counters_valid` is `0xF3F`; the two tv tallies stay unclaimed.
- The AAF inputs keep `0xFFF`.
- An undeclared index still answers NO_SUCH_DESCRIPTOR.
- Its dirty pulse now reaches the Table 5.22 arbiter.
- That row pushes at most once a second.
- Generic synthesis of `milan_datapath` grows by 1,134 cells (0.07%).
- VERSION is unchanged; the release step owns the bump.
- `tb/verilator/milan_dp` proves it in `[CTRS-CRF]` and `[NOTIFY-CRF]`.

## Unreleased - gPTP egress launch time

- The egress timestamp was the first accepted MAC-boundary beat.
- Two crossings and a store-and-forward buffer follow that beat.
- That queue entered t1 and biased the peer delay (#360).
- t1 is now the frame's launch.
- It is observed one register stage before the pads.
- `KL_gptp_gmii_launch` reports one ordered record per frame.
- `KL_gptp_txticket` allocates one entry per admitted frame.
- `KL_gptp_txret` owns the ledger and the correction.
- It also owns the fence and the recovery demand.
- Identity is position; generation and tags cross-check it.
- The correction is 426 ns of register stages.
- No term of it is a queue allowance.
- An unreconstructable launch is a counted loss.
- `GPTP_DROPE[31:16]` publishes that count.
- The word's low half is unchanged.
- VERSION is unchanged; the release step owns the bump.
- `tb/verilator/gptp_txts` closes the loop over the converted MAC.
- `sw/litex/test_gptp_tx_timestamp.py` proves that conversion behaves.

## At 0x0002_0060 - two descriptor fields name the device

- The model told a controller two untrue things.
- AVB_INTERFACE `port_number` said 0.
- The gPTP plane announces port 1.
- It is in every sourcePortIdentity.
- A controller saw one port under two numbers.
- The descriptor now takes the engine's number.
- `gptp_engine_port_number` parses `OUR_PORTNUM_C` from the generator.
- It derives on every load.
- No second literal is kept.
- The IDENTIFY CONTROL's `reset_time` said 3.
- 7.2.22 reads that as a 3 ms return.
- Nothing in this entity performs it.
- `SET_CONTROL` writes the volatile IDENTIFY row.
- No timer reads that row back.
- Milan 5.3.12 clears the value on RESET.
- That reset is a power cycle.
- Milan 5.4.2.17 and .18 add no expiry.
- So no clause required the promised reset.
- `reset_time` is now 0: no automatic reset.
- Both fields are descriptor content under 6.2.2.8.
- Every tracked config's `entity_model_id` moves.
- Four are hash-derived and rotate.
- `endstation_arty_current`'s pin steps to `0x001BC50AC1000005`.
- `AEM_LAYOUT_REV` stays 3.
- No descriptor byte layout moved.
- Each `aem_desc.bin` changes in those three fields.
- It changes nowhere else.
- No CSR address, width, access or meaning moves.
- No RTL changes.
- The processor serves the image bytes unchanged.
- The gateware VERSION is unchanged.
- No release step is owed.
- `test_builder.py` gate 37 reads both emitted fields.
- It parses the engine generator itself.
- A planted port number is refused.
- The pre-change `reset_time` is refused.

## Release 0x0002_0060 - saved-state pending bit widened

Historical behavior before issue #502's live-write reporting correction.
The original mark trigger left the later-discovered program-tail window.

- 0x005F defined `PP_STAT[11]` `nvm_pend` but could not fully raise it.
- The pinned processor exported only the AECP store's dirty level.
- Two of the bit's three terms read a constant zero.
- The pinned processor now exports the other two.
- `nvm_unflushed_o` is the binding manager's per-sink dirty vector.
- `aecp_nvm_stb_o` and `aecp_nvm_mark_o` are a committed command's mark.
- `KL_pp_shadow` binds both in the one place reserved for them.
- The dirty vector is ORed into the backend's `pend_i`.
- Class 6 is a channel map, class 7 a name.
- Either mark sets a sticky pending source.
- Class 1 is not taken; `aecp_dyn_dirty_o` already publishes it.
- A binding accepted inside the manager's debounce now reads pending.
- So does an uncommitted channel map or user name change.
- No record writer exists for either group.
- Only reset clears that source.
- The durable reading is honest for a controller host.
- Before, those cases could be polled as durable.
- No CSR address, width, access or other field moves.
- Donor scopes D1 and D2 are retired.
- KNOWN LIMITATION: donor scope D3 stays open.
- It is materialization of the non-binding fields, UNRESOLVED 1.
- A map or name change is reported, never made durable.
- `tb/verilator/nvm_cosim` case E3 is now an ordinary passing case.
- It was the suite's one labelled expected failure.
- The suite grades 465 checks at both shapes.
- No labelled failure is left.
- The protocol-processor pin moves to `424c688f` (processor issue 90).
- Both ROM images are byte-identical at the new pin.
- Only the pin column of `syn/yosys/rom_digests.tsv` moves.
- Issue 496 carries this step and the ledgers.

## Release 0x0002_005F - saved-state snapshot ownership

- Every allocated record carries an OPEN bit.
- A mutating grant sets it.
- Only a whole-record WRITE with done clears it.
- The writer copies closed records into a private stage.
- A bounded hold defers mutating requests during that copy.
- The backend attests the copy.
- Only an attested copy reaches flash.
- The acknowledgement quotes the capture identity word.
- A completion after the arm therefore stays owned.
- `nvm_dirty` is now the committable work.
- `PP_STAT[11]` `nvm_pend` carries the rest.
- The durable reading gains that bit 0.
- The backend checks RELOAD and accepts one per reset.
- A boot accepting no load opens no capture.
- A reported flash failure revokes `nvm_backed`.
- So does the manager alarm.
- The generator withdraws `MILAN_NVM_IMAGE_BASE`.
- It publishes a live base and a stage base.
- An older writer no longer compiles against this gateware.
- `tb/verilator/nvm_cosim` grades 469 checks at both shapes.
- One named check kills each of its 39 mutants.
- A 2-bit capture identity must alias.
- The shipping 16 bits must not.
- A capture identity that wraps to 0 is ordinary.
- The writer acknowledges it like any other.
- That arm runs at 2 identity bits, the contract's minimum.
- A width outside 2..16 is refused at elaboration.
- Issue 484 carries the contract and the evidence.

## Release 0x0002_005E - board timestamp latency

- The fabric gPTP plane applies two per-board latency corrections.
- Ingress is subtracted from every arrival stamp.
- Egress is added to every reconstructed launch.
- An inline tap measured 875 ns of total stamp error.
- The published peer delay sat above the 800 ns bound.
- A conformant bridge withholds Announce and Sync above it.
- The two values are declared in the board configuration.
- `gptp.ingress_latency_ns` and `gptp.egress_latency_ns`, both required.
- The builder refuses a board that omits either.
- A generated default would hide an unmeasured board.
- The Arty configurations declare zero and say so.
- `GPTP_LAT` `0x7F0` publishes the applied pair, read-only.
- `PTP_INGRESS_LAT` and `PTP_EGRESS_LAT` stay inert scratch.
- A correction two owners apply is applied twice.
- The digital distance inside `milan_datapath` measures zero both ways.
- `tb/verilator/milan_dp` prints and grades that count.
- So the remainder is physical plus the LiteEth chain.
- The split is 3:1 receive to transmit.
- That is 656 ns and 219 ns.
- This PHY's datasheet states no latency figure.
- The split moves the synchronized offset, not the peer delay.
- Issue 488 owns the instrument that would close it.
- 0x005D was never released.
- A parallel lane held it and landed as 0x005F.
- Part of issue 358; the board's ten checks close it.

## Release 0x0002_005C - SRP status words

- `LWSRP_STATUS` `0x694` `[3:0]` describes one subject again.
- That subject is the Listener attribute registered on source 0.
- `[2]` listener registered now counts Asking Failed in.
- It had read bit 1 of that value instead.
- So an asking Listener reported that nobody wanted the stream.
- `[1:0]` and `[3]` had described our own Listener.
- `[3]` listener ready is the Milan 5.3.7.3 pair.
- `ACMPL_STATE` `0x6A4` `[6]` is live for sink 0.
- It compares the registered Talker code against ADVERTISE.
- Bit 1 of that code is FAILED, reading backwards.
- The map had called `[6]` and `[7]` structural zeros.
- Both are real, and the map now says so.
- `tb/verilator/pp_shadow` groups T and U grade all four bits.
- Their registrations are real MSRP frames on the RX port.
- No CSR address, width or access moves.
- Issues 471 and 472 carry the measurements.

## Release 0x0002_005B - SET_SAMPLING_RATE list check

- The protocol-processor pin moves to `ce448dd` (#483).
- SET_SAMPLING_RATE now refuses a rate the AUDIO_UNIT list omits.
- The refusal is BAD_ARGUMENTS carrying the current rate.
- That is Milan v1.2 Section 5.4.2.13.
- The microprogram had checked the lock and stored any rate.
- An unlisted rate was accepted, read back and announced.
- The refusal stores nothing, marks nothing and notifies nothing.
- `tb/verilator/pp_shadow` group R grades both rates end to end.
- No parent consumer reads the rate, so no grid moved.
- Only `VERSION` moves in this repository's RTL.
- No CSR address moves.
- This build also carries the gPTP egress entry above.

## Release 0x0002_005A - GET_TX_STATE Listener code

- The protocol-processor pin moves to `6a9a124` (#473).
- GET_TX_STATE now flags a registered Listener Asking Failed.
- REGISTERING_FAILED no longer follows a Listener Ready Failed.
- That is Milan v1.2 Section 5.5.4.3.
- The talker had used a private Listener code order.
- It now reads `srp_pkg::srp_decl_e`, the engine's own codes.
- GET_STREAM_INFO already read those codes and is unchanged.
- `tb/verilator/pp_shadow` group T grades all four Listener cases.
- Only `VERSION` moves in this repository's RTL.
- No CSR address moves.
- This build also carries the gPTP egress entry above.

## Release 0x0002_0059 - PPS output

- The PHC can drive a pulse-per-second pin (#260).
- Six words land at `0x548`-`0x55C`.
- `PTP_PPS_CTRL` holds the enable, the arm strobe and a built bit.
- `PTP_PPS_TGT_{LO,HI}` carries the second boundary to arm.
- `PTP_PPS_RD_{LO,HI}` reads the live target back.
- It advances by exactly `1e9` per pulse, so drift is measurable.
- `PTP_PPS_WIDTH` publishes the elaborated width in PHC cycles.
- `PPS_CTRL[16]` reads 0 when the comparator was never built.
- Arm and enable can go in one word.
- That write emits no pulse before the boundary.
- The comparator is gated on having been armed.
- The output is off by default and needs `--pps` to exist.
- On the AX7101 it is J11 pin 35, ball `C17`.
- No existing CSR address moves.

## Release 0x0002_0058 - slip counters readable

- `SLIP_LB` (`0x8D4`) and `SLIP_TDM` (`0x8D8`) expose the media-boundary slip counters (#390).
- `SLIP_LB` counts the loopback ring; `SLIP_TDM` counts the TDM junction.
- Each word is live RO, `{skip[31:16], dup[15:0]}`, saturating.
- Read twice and difference for a rate below the ceiling.
- A starved fed pair counts one dup per tick.
- A half at `0xFFFF` is spent until reset.
- `SLIP_LB` is a structural zero without the loopback lane.
- The true-ratio leg feeds the ring at the physical rate.
- At INTERNAL each fed pair dups once per beat period.
- Under CRF the same window shows zero: one grid.
- The `PB_PREFILL_C` bench override is retired.
- Every suite grades the shipped prefill.
- No existing CSR address moves.

## Release 0x0002_0057 — live media-clock selection

- The stored `SET_CLOCK_SOURCE` index reaches the media plane (#74).
- One registered resolve compares it against the generated CRF index.
- A CRF-less shape resolves structurally false through the `16'hFFFF` fold.
- The verdict arms the MMCM servo, the align chain, and `mr`.
- `KL_media_grid_align` holds the packet grid on the physical fsync grid.
- The chain runs CRF, MMCM, fsync, then tick.
- The MMCM status slice belongs to the MMCM alone.
- INTERNAL remains bit-exact free-run with slips accepted and now counted. Since 0x0002_0058 they read at `SLIP_LB`/`SLIP_TDM` (`0x8D4`/`0x8D8`).
- `KL_chan_map_capture` gains TDM junction slip counters.
- The true-ratio leg proves the INTERNAL drift.
- The same leg proves its close under CRF.
- Received toggles and source changes both fire `mr`.
- The 10.4.3 scoping negative holds at INTERNAL.
- The CLOCK_SOURCE shape constants join `adp_shape_defaults.svh`, derived.
- Every shape carries its own CRF index.
- The 8-listener shapes read index 9.
- No CSR addresses move.

The bench probe stays open on issue #74.

## Release 0x0002_0056 — ownerless gPTP verification form

- The fabric gPTP plane remains the sole shipping time owner.
- It owns protocol, servo, and publication state.
- `GPTP_PLANE_EN_P=0` remains buildable only for verification.
- Its GM, parent, PathTrace, and peer-delay publications remain zero.
- Sync and asCapable remain zero.
- `tu` remains one.
- Compatibility writes remain inert.
- Bare-metal UART status exposes the complete timing record.
- The smoke grader validates every published field.
- The bare-metal gate rejects superseded runtime surfaces.
- Mutation controls cover every tracked path class.
- `milan_datapath` no longer instantiates classifier or queue stages.
- It also omits credit shaping and record stamping.
- Their only packet source left under #259.
- Product sources already join the downstream trunk.
- CSR addresses remain stable.
- Retained classifier and shaping registers are scratch.
- Retired capability and diagnostic bits read structural zero.
- The builder drops `--cbs-queues-mask`.
- Standalone suites and Yosys tops retain block coverage.
- Fabric credit shaping remains separately scoped.
- `milan_datapath` shrinks by 180,840 Yosys cells.
- Issue #259 removes 163 files and 57,135 lines.
- Commit `59ba6ffb` preserves them in Git history.
- Removed surfaces include campaign and vendor-build infrastructure.
- They also include superseded audio staging and benches.
- Target-era findings, logs, product pages, tests, and diagrams left.
- The archive lost only material covered by #259.
- The bare-metal scanner guards future reintroduction.
- General archives retain visibly labelled obsolete evidence.
- Issue #259 keeps target-only material solely in Git history.
- Other protocol records remain in the general archive.
- Current authorities replace stale status pages.

Physical closure still requires #70 and #117 evidence.

## Release 0x0002_0055 — fabric gPTP product ownership

- Product configurations select the integrated fabric gPTP engine.
- One atomic bank publishes GM, parent, and PathTrace.
- It also publishes delay, sync, asCapable, and AVTP `tu`.
- Fabric publication writes cannot be forged through CSRs.

## Release 0x0002_0054 — generated names

- `SET_NAME` and `GET_NAME` serve generated AEM names.
- Responses and `READ_DESCRIPTOR` share one writable overlay.

## Release 0x0002_0053 — stream setters

- Stream-format setters apply descriptor-specific validation.
- Supported stream-info setters apply equivalent validation.
- Accepted presentation offsets reach their fabric consumers.
- Accepted stream formats reach their fabric consumers.

Earlier revisions remain in this file's Git history.

The CSR RTL history provides the version source.
