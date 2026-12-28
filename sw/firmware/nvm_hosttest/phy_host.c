/* SPDX-License-Identifier: (GPL-2.0 OR MIT) */
/* The unchanged firmware translation unit's PHY poll against the pin-level
 * Clause-22 peer in phy_peer.h. */
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/prctl.h>

/* THE ADVERTISEMENT's read-back (#1135) logs alone: the firmware's console
 * lines pass through, and those naming an advertisement not verified are
 * counted. */
static unsigned int not_verified;

static int host_log(const char *format, ...)
{
	va_list ap;
	int n;

	if (strstr(format, "not its advertisement"))
		++not_verified;
	va_start(ap, format);
	n = vprintf(format, ap);
	va_end(ap);
	return n;
}

#define printf host_log
#include "milan_baremetal.c"
#undef printf
#include "phy_peer.h"

static uint64_t delay_cycles;

void nvm_host_tick(int cycles)
{
	assert(cycles >= 32);
	delay_cycles += (unsigned int)cycles;
}

static void expect_poll(uint64_t now, unsigned int expected)
{
	unsigned int before = publishes;

	phy_link_tick(now);
	assert(publishes > before);
	assert(status_word == expected);
}

/* The PHY's registers as the PHY init first read them. */
static uint16_t initial[16];

/* The index of the last write the peer took for `reg` from write `first`
 * on, or -1. */
static int last_write(unsigned int reg, unsigned int first)
{
	int found = -1;
	unsigned int i;

	for (i = first; i < writes; ++i)
		if (written_register[i] == reg)
			found = (int)i;
	return found;
}

/* #840: the PHY init's writes from write `first` on, each property asserted
 * by its own name against the registers it started from. Register 9 and
 * register 4 carry the advertisement (IEEE 802.3-2022 Table 40-3, Table
 * 28B-1, Table 28-2, 28.2.4.1.3), and register 0 then enables (22.2.4.1.4)
 * and restarts (22.2.4.1.7) auto-negotiation once, after both, with reset
 * and isolate clear (22.2.4.1.1, 22.2.4.1.6) and power-down (22.2.4.1.5)
 * and loopback (22.2.4.1.2) as read. */
static void expect_gigabit_only_advertisement(unsigned int first, unsigned int restarts_expected)
{
	const int at4 = last_write(4, first);
	const int at9 = last_write(9, first);
	const int at0 = last_write(0, first);
	const unsigned int adv = at4 < 0 ? 0x03e0u : written_value[at4];
	const unsigned int gig = at9 < 0 ? 0u : written_value[at9];
	const unsigned int ctl = at0 < 0 ? 0u : written_value[at0];
	const int no_10base_t_advertised = at4 >= 0 && !(adv & 0x0060u);
	const int no_100base_tx_advertised = at4 >= 0 && !(adv & 0x0180u);
	const int no_100base_t4_advertised = at4 >= 0 && !(adv & 0x0200u);
	const int reserved_bit_14_cleared = at4 >= 0 && !(adv & 0x4000u);
	const int pause_bits_kept = at4 >= 0 && (adv & 0x0c00u) == (initial[4] & 0x0c00u);
	const int selector_kept = at4 >= 0 && (adv & 0x001fu) == (initial[4] & 0x001fu);
	const int gigabit_full_duplex_advertised = at9 >= 0 && (gig & 0x0200u);
	const int no_gigabit_half_duplex_advertised = at9 >= 0 && !(gig & 0x01ffu);
	const int master_slave_kept = at9 >= 0 && (gig & 0x1c00u) == (initial[9] & 0x1c00u);
	const int test_mode_cleared = at9 >= 0 && !(gig & 0xe000u);
	const int auto_negotiation_restarted = at0 >= 0 && (ctl & 0x0200u) &&
		restarts == restarts_expected;
	const int reset_cleared = at0 >= 0 && !(ctl & 0x8000u);
	const int isolate_cleared = at0 >= 0 && !(ctl & 0x0400u);
	const int auto_negotiation_enabled = at0 >= 0 && (ctl & 0x1000u);
	const int power_down_kept = at0 >= 0 && (ctl & 0x0800u) == (initial[0] & 0x0800u);
	const int loopback_kept = at0 >= 0 && (ctl & 0x4000u) == (initial[0] & 0x4000u);
	const int restart_after_advertisement = at0 > at4 && at0 > at9;

	assert(no_10base_t_advertised);
	assert(no_100base_tx_advertised);
	assert(no_100base_t4_advertised);
	assert(reserved_bit_14_cleared);
	assert(pause_bits_kept);
	assert(selector_kept);
	assert(gigabit_full_duplex_advertised);
	assert(no_gigabit_half_duplex_advertised);
	assert(master_slave_kept);
	assert(test_mode_cleared);
	assert(auto_negotiation_restarted);
	assert(reset_cleared);
	assert(isolate_cleared);
	assert(auto_negotiation_enabled);
	assert(power_down_kept);
	assert(loopback_kept);
	assert(restart_after_advertisement);
	printf("PHY_ADVERTISEMENT writes=%u reg9=0x%04x reg4=0x%04x reg0=0x%04x restarts=%u\n",
	       writes - first, gig, adv, ctl, restarts);
}

/* A PHY at `target_address` that is discovered afresh, its registers as the
 * caller set them, before any PHY init reads them. */
static void rediscover(uint64_t *now)
{
	unsigned int probe;

	phy_found = 0;
	phy_address = 0;
	phy_advertised = 0;
	phy_published = 0;
	phy_last_poll = 0;
	memcpy(initial, registers, sizeof(initial));
	for (probe = 0; probe < target_address; ++probe)
		expect_poll((*now)++, 0);
}

int main(void)
{
	uint64_t now = 1;
	unsigned int i;
	unsigned int count;
	unsigned int up_before;
	unsigned int down_before;

	/* A planted defect ends in a failed assertion: no core dump, whose writing the test would wait for. */
	(void)prctl(PR_SET_DUMPABLE, 0);
	/* Standard 1000BASE-T full-duplex negotiation, at a nonzero address.
	 * Each bit the PHY init must clear starts set: register 4 advertises
	 * every 10/100 mode, 100BASE-T4 and reserved bit 14; register 9 sets
	 * its test-mode, half duplex and reserved bits; register 0 sets reset
	 * and isolate. A keep is an identity, so one start value cannot grade
	 * it (#840): this arm and the arm below without auto-negotiation
	 * enabled start twelve bits in opposite states, the selector 00001
	 * then 11110, pause 10 then 01, MASTER-SLAVE 101 then 010, power-down
	 * 1 then 0, loopback 0 then 1, so forcing or dropping one of these
	 * changes it in one arm. The init's other pass-through bits in
	 * registers 4 and 0 are unmodified by construction and not graded.
	 * That arm also grades the auto-negotiation enable bit. */
	registers[0] = 0x9c00;
	registers[1] = 0x0124;
	registers[2] = 0x001c;
	registers[4] = 0x4be1;
	registers[5] = 0x01e1;
	registers[9] = 0xf5ff;
	registers[10] = 0x0c00;
	registers[15] = 0x3000;
	memcpy(initial, registers, sizeof(initial));
	for (i = 0; i < target_address; ++i)
		expect_poll(now++, 0);
	/* #840: a register the PHY init reads is not acknowledged, so the init
	 * writes nothing and the next poll retries it: first the ability
	 * register 15, then the 1000BASE-T control register 9, the advertisement
	 * register 4 and the control register 0. */
	nak_register = 15;
	expect_poll(now, 0);
	{
		const int no_write_before_its_ability_read = writes == 0u;

		assert(no_write_before_its_ability_read);
	}
	/* The resolution reads neither register 9 nor register 4 (#1135), so
	 * these two polls publish the link PHYSR resolves: only the absent
	 * write is the property here. */
	nak_register = 9;
	now += 125000000u;
	phy_link_tick(now);
	{
		const int no_write_before_its_read = writes == 0u;

		assert(no_write_before_its_read);
	}
	nak_register = 4;
	now += 125000000u;
	phy_link_tick(now);
	{
		const int no_write_before_its_register_4_read = writes == 0u;

		assert(no_write_before_its_register_4_read);
	}
	nak_register = 0;
	now += 125000000u;
	expect_poll(now, 0);
	{
		const int no_write_before_its_register_0_read = writes == 0u;

		assert(no_write_before_its_register_0_read);
	}
	nak_register = 32;
	now += 125000000u;
	{
		unsigned int before = publishes;

		phy_link_tick(now);
		expect_gigabit_only_advertisement(0, 1);
		assert(publishes > before);
		assert(status_word == 13u);
	}
	count = transfers;
	phy_link_tick(now + 124999999u);
	assert(transfers == count);
	now += 125000000u;
	expect_poll(now, 13);
	{
		const int advertised_once = writes == 3u && restarts == 1u;

		assert(advertised_once);
	}
	up_before = ups;
	down_before = downs;
	registers[1] &= ~4u;
	now += 125000000u;
	expect_poll(now, 0);
	now += 125000000u;
	expect_poll(now, 0);
	registers[1] |= 4u;
	latched_down = 1;
	now += 125000000u;
	expect_poll(now, 13);
	now += 125000000u;
	expect_poll(now, 13);
	assert(ups == up_before + 1u && downs == down_before + 1u);
	/* #840: against the firmware's own advertisement, a partner offering
	 * 10/100 and no 1000BASE-T shares no mode, so the poll publishes no
	 * link, with and without the extended-status register. */
	registers[5] = 0x01e1;
	registers[10] = 0;
	now += 125000000u;
	{
		unsigned int before = publishes;
		int no_link_without_1000base_t;

		phy_link_tick(now);
		no_link_without_1000base_t = publishes > before && status_word == 0u;
		assert(no_link_without_1000base_t);
	}
	registers[1] = 0x24;
	now += 125000000u;
	expect_poll(now, 0);
	registers[10] = 0x0c00;
	/* The resolution arms below grade a PHY whose register 4 still
	 * advertises 10/100, as before the PHY init wrote it. */
	registers[4] = 0x01e1;
	/* Negotiated 100/10, full/half; no extended-status register on MII.
	 * THE FULL DUPLEX RULE and THE RATE FLOOR (#1135): 100BASE-TX half
	 * duplex and a 10 Mb/s link are link down. */
	registers[1] = 0x24;
	for (i = 0; i < 4; ++i) {
		static const uint16_t peer_modes[4] = {
			0x101, 0x81, 0x41, 0x21
		};

		registers[5] = peer_modes[i];
		now += 125000000u;
		if (i == 0u) {
			expect_poll(now, 11);
		} else {
			const unsigned int before = publishes;

			phy_link_tick(now);
			if (i == 1u) {
				const int negotiated_half_is_link_down = publishes > before && status_word == 0u;

				assert(negotiated_half_is_link_down);
			} else {
				const int negotiated_10_is_link_down = publishes > before && status_word == 0u;

				assert(negotiated_10_is_link_down);
			}
		}
	}
	/* NAK of the vendor status after BMSR and BMCR succeed: 0xffff would
	 * read as resolved (#1135: the pages are not read to resolve). */
	registers[5] = 0x101;
	nak_register = PHY_RTL_PHYSR;
	now += 125000000u;
	expect_poll(now, 0);
	nak_register = 32;
	now += 125000000u;
	expect_poll(now, 11);
	/* A brief loss recovered before this poll. Publish both edges now. */
	registers[1] = 0x24;
	registers[5] = 0x101;
	latched_down = 1;
	up_before = ups;
	down_before = downs;
	now += 200000000u;
	expect_poll(now, 11);
	assert(ups == up_before + 1u && downs == down_before + 1u);
	now += 125000000u;
	expect_poll(now, 11);
	assert(ups == up_before + 1u && downs == down_before + 1u);
	/* THE RESOLUTION (#1135): the pages share 100BASE-TX full duplex, and
	 * the vendor status register reads 100BASE-TX half duplex, 10 Mb/s full
	 * duplex, or not acknowledged: link down; then the link it resolves. */
	vendor_raw = 1;
	for (i = 0; i < 3u; ++i) {
		static const uint16_t physr[3] = {
			0x4c00, 0x2c00, 0x6c00
		};

		registers[17] = physr[i];
		nak_register = i == 2u ? 17u : 32u;
		now += 125000000u;
		phy_link_tick(now);
		{
			const int unresolved_pages_are_link_down = status_word == 0u;

			assert(unresolved_pages_are_link_down);
		}
	}
	nak_register = 32;
	now += 125000000u;
	expect_poll(now, 11);
	vendor_raw = 0;
	/* Forced 100 full, then 10 full and half, link down (THE FULL DUPLEX
	 * RULE's forced mode, THE RATE FLOOR); incomplete negotiation; missing
	 * ACK; clock rewind. */
	registers[0] = 0x2100;
	for (i = 0; i < 3u; ++i) {
		now += 125000000u;
		phy_link_tick(now);
		{
			const int forced_100_is_link_down = status_word == 0u;

			assert(forced_100_is_link_down);
		}
	}
	for (i = 0; i < 2u; ++i) {
		registers[0] = i ? 0x0000 : 0x0100;
		now += 125000000u;
		phy_link_tick(now);
		{
			const int forced_10_is_link_down = status_word == 0u;

			assert(forced_10_is_link_down);
		}
	}
	registers[0] = 0x1000;
	registers[1] = 4;
	now += 125000000u;
	expect_poll(now, 0);
	acknowledge = 0;
	now += 125000000u;
	expect_poll(now, 0);
	acknowledge = 1;
	registers[1] = 0x24;
	registers[5] = 0x101;
	expect_poll(1, 11);
	/* THE RATE FLOOR (#1135): a PHY without 1000BASE-T full duplex ability
	 * (IEEE 802.3-2022 22.2.4.2.16, 22.2.4.4.3), as the 10/100 PHY of an MII
	 * build, advertises 100BASE-TX full duplex alone: register 4 written with
	 * no 10BASE-T, 100BASE-TX half duplex or 100BASE-T4 and its selector and
	 * pause bits as read, negotiation restarted once, register 9 never
	 * written. Each is discovered afresh and links at 100BASE-TX full duplex:
	 * first without the extended-status register (its register 15 would
	 * claim the ability if read), then with one lacking bit 15.13, whose
	 * register 15 the init reads once per boot, so a later poll reads it only
	 * to resolve. A register 4 or 0 read not acknowledged writes nothing and
	 * the next poll retries. */
	for (i = 0; i < 2u; ++i) {
		const unsigned int writes_before = writes;
		const unsigned int restarts_before = restarts;
		unsigned int ability_reads;
		int alone;
		int restarted;
		unsigned int k;

		registers[0] = 0x1000;
		registers[1] = i ? 0x0124 : 0x0024;
		registers[4] = 0x0de1;
		registers[5] = 0x01e1;
		registers[9] = 0x0300;
		registers[10] = 0;
		registers[15] = i ? 0x1000 : 0x3000;
		rediscover(&now);
		nak_register = i ? 0 : 4;
		phy_link_tick(now);
		{
			const int no_10_100_write_before_its_read = writes == writes_before;

			assert(no_10_100_write_before_its_read);
		}
		nak_register = 32;
		now += 125000000u;
		phy_link_tick(now);
		alone = last_write(4, writes_before) >= 0 && registers[9] == 0x0300;
		for (k = writes_before; k < writes; ++k)
			alone = alone && written_register[k] != 9u &&
				(written_register[k] != 4u || written_value[k] == 0x0d01u);
		restarted = restarts == restarts_before + 1u;
		if (i) {
			const int register_4_100_full_alone_without_1000base_t_full_ability = alone;
			const int restarted_without_1000base_t_full_ability = restarted;

			assert(register_4_100_full_alone_without_1000base_t_full_ability);
			assert(restarted_without_1000base_t_full_ability);
		} else {
			const int register_4_100_full_alone_without_extended_status = alone;
			const int restarted_without_extended_status = restarted;

			assert(register_4_100_full_alone_without_extended_status);
			assert(restarted_without_extended_status);
		}
		assert(status_word == 11u);
		ability_reads = reads_of[15];
		now += 125000000u;
		expect_poll(now, 11);
		if (i) {
			const int ability_read_once = reads_of[15] == ability_reads + 1u;

			assert(ability_read_once);
		}
	}
	/* B1 and M1 (#1135), on each PHY family: a 10/100 PHY that negotiated
	 * 10BASE-T full duplex alone before the boot, its partner every mode.
	 * The init's register 4 write is taken and its restart lost, so the new
	 * page shares 100BASE-TX full duplex while the old negotiation runs the
	 * wire at 10 Mb/s: THE RESOLUTION reads that link, and four polls publish
	 * it down. Then the init's register 4 write is lost, with the link down
	 * and with it up, the partner offering 100BASE-TX half duplex and 10
	 * Mb/s: the read-back logs the advertisement as not verified, and four
	 * polls publish the half-duplex link down. */
	for (i = 0; i < 4u; ++i) {
		const unsigned int writes_before = writes;
		const unsigned int logged_before = not_verified;
		unsigned int k;

		registers[0] = 0x1000;
		registers[1] = i < 2u ? 0x002c : 0x0028;
		registers[2] = (i & 1u) ? 0x2000 : 0x001c;
		registers[4] = i < 2u ? 0x0041 : 0x01e1;
		registers[5] = i < 2u ? 0x01e1 : 0x00e1;
		registers[9] = 0;
		registers[10] = 0;
		registers[15] = 0;
		page_pending = 0;
		drop_restarts = i < 2u ? 1u : 0u;
		drop_writes_of = i < 2u ? 32u : 4u;
		printf("PHY_ARM %s begin\n", i < 2u ? "lost-restart" : "lost-write");
		rediscover(&now);
		for (k = 0; k < 4u; ++k) {
			now += 125000000u;
			if (i >= 2u && k == 1u)
				registers[1] |= 4u;
			phy_link_tick(now);
			if (i < 2u) {
				const int lost_restart_10_is_link_down = status_word == 0u &&
					phy_peer_resolution() == 9u;

				assert(lost_restart_10_is_link_down);
			} else {
				const int lost_write_half_is_link_down = status_word == 0u;

				assert(lost_write_half_is_link_down);
			}
		}
		{
			const int written_once = last_write(4, writes_before) >= 0 &&
				registers[4] == (i < 2u ? 0x0101 : 0x01e1);

			assert(written_once);
		}
		if (i < 2u) {
			const int verified_write_not_logged = not_verified == logged_before;

			assert(verified_write_not_logged);
		} else {
			const int lost_write_logged_not_verified = not_verified == logged_before + 1u;

			assert(lost_write_logged_not_verified);
		}
		printf("PHY_ARM %s end\n", i < 2u ? "lost-restart" : "lost-write");
	}
	drop_restarts = 0;
	drop_writes_of = 32;
	registers[2] = 0x001c;
	/* A gigabit PHY that loses the init's register 9 write keeps 1000BASE-T
	 * half duplex in it: the read-back logs it as not verified, and the
	 * 1000BASE-T full duplex link THE RESOLUTION reads is published. */
	{
		const unsigned int logged_before = not_verified;

		registers[0] = 0x1000;
		registers[1] = 0x0124;
		registers[4] = 0x01e1;
		registers[5] = 0x01e1;
		registers[9] = 0x0300;
		registers[10] = 0x0c00;
		registers[15] = 0x3000;
		drop_writes_of = 9;
		rediscover(&now);
		now += 125000000u;
		expect_poll(now, 13);
		{
			const int lost_gigabit_write_logged_not_verified = not_verified == logged_before + 1u;

			assert(lost_gigabit_write_logged_not_verified);
		}
		drop_writes_of = 32;
	}
	/* M1 (#1135): a gigabit PHY whose init's restart is lost, so the pages
	 * before it stay in force and the wire runs 100BASE-TX full duplex, its
	 * register 4 write taken (the new page shares no mode with the
	 * partner's) or lost (it still shares 100BASE-TX full duplex). The word
	 * is THE RESOLUTION's alone, checked against the capability: the two
	 * write outcomes publish the same words, link down, since the gigabit
	 * build's MAC does not run 100 Mb/s. The second poll's capability read
	 * is refused: an unreadable capability publishes down, its vendor read
	 * then not required; every poll whose capability was read reads PHYSR
	 * once. */
	{
		unsigned int words[2][3];
		unsigned int run;
		unsigned int k;

		for (run = 0; run < 2u; ++run) {
			registers[0] = 0x1000;
			registers[1] = 0x0124;
			registers[2] = 0x001c;
			registers[4] = 0x01e1;
			registers[5] = 0x01e1;
			registers[9] = 0x0300;
			registers[10] = 0;
			registers[15] = 0x3000;
			page_pending = 0;
			drop_restarts = 1;
			drop_writes_of = run ? 4u : 32u;
			printf("PHY_ARM write-%s begin\n", run ? "dropped" : "taken");
			rediscover(&now);
			for (k = 0; k < 3u; ++k) {
				const unsigned int vendor_reads = reads_of[PHY_RTL_PHYSR];
				const unsigned int ability_reads = reads_of[15];
				const int refused = k == 1u;

				nak_register = refused ? 15u : 32u;
				now += 125000000u;
				phy_link_tick(now);
				words[run][k] = status_word;
				{
					const int capability_asked = reads_of[15] > ability_reads;
					const int one_vendor_read_per_poll = refused ||
						reads_of[PHY_RTL_PHYSR] == vendor_reads + 1u;
					const int unreadable_capability_is_link_down = !refused || status_word == 0u;
					const int gigabit_100_is_link_down = status_word == 0u && phy_peer_resolution() == 11u;

					assert(capability_asked);
					assert(one_vendor_read_per_poll);
					assert(unreadable_capability_is_link_down);
					assert(gigabit_100_is_link_down);
				}
			}
			nak_register = 32;
			printf("PHY_ARM write-%s end\n", run ? "dropped" : "taken");
		}
		{
			const int write_outcome_same_words = memcmp(words[0], words[1], sizeof(words[0])) == 0;

			assert(write_outcome_same_words);
		}
		drop_restarts = 0;
		drop_writes_of = 32;
	}
	/* THE CAPABILITY (#1135): PHYSR, as the test sets it, resolves
	 * 1000BASE-T full duplex on a PHY without that ability as this poll
	 * reads it: without the extended capability, or with an extended status
	 * offering no 1000BASE-T or its half duplex alone. Link down; the
	 * control, an extended status offering 1000BASE-T full duplex, is
	 * published. */
	vendor_raw = 1;
	registers[17] = 0xac00;
	for (i = 0; i < 4u; ++i) {
		static const uint16_t bmsr[4] = {
			0x002c, 0x012c, 0x012c, 0x012c
		};
		static const uint16_t estat[4] = {
			0x0000, 0x0000, 0x1000, 0x2000
		};

		registers[0] = 0x1000;
		registers[1] = bmsr[i];
		registers[2] = 0x001c;
		registers[4] = 0x01e1;
		registers[5] = 0x01e1;
		registers[9] = 0;
		registers[10] = 0;
		registers[15] = estat[i];
		rediscover(&now);
		now += 125000000u;
		phy_link_tick(now);
		if (i < 3u) {
			const int no_ability_1000_is_link_down = status_word == 0u;

			assert(no_ability_1000_is_link_down);
		} else {
			const int ability_1000_is_published = status_word == 13u;

			assert(ability_1000_is_published);
		}
	}
	vendor_raw = 0;
	/* The DP83848 (PHYID1 0x2000): its PHYSTS resolves 100BASE-TX full
	 * duplex, published; forced, link down. */
	{
		registers[0] = 0x1000;
		registers[1] = 0x002c;
		registers[2] = 0x2000;
		registers[4] = 0x01e1;
		registers[5] = 0x01e1;
		rediscover(&now);
		now += 125000000u;
		expect_poll(now, 11);
		registers[0] = 0x2100;
		now += 125000000u;
		phy_link_tick(now);
		{
			const int ti_forced_100_is_link_down = status_word == 0u;

			assert(ti_forced_100_is_link_down);
		}
		registers[2] = 0x001c;
	}
	/* #840: a gigabit PHY strapped with auto-negotiation disabled, forced
	 * to 100 Mb/s full duplex. The PHY init sets bit 0.12 (22.2.4.1.4),
	 * which leaves Figure 28-18's AUTO-NEGOTIATION ENABLE state, so
	 * negotiation starts even where the PHY ignores the bit 0.9 written
	 * with it (22.2.4.1.7); the poll then publishes 1000BASE-T full duplex.
	 * Bit 0.14 starts set only to grade its keep: the peer stores it and
	 * models no loopback. */
	{
		const unsigned int writes_before = writes;
		const unsigned int restarts_before = restarts;
		unsigned int before;

		registers[0] = 0x6100;
		registers[1] = 0x0124;
		registers[4] = 0x47fe;
		registers[5] = 0x01e1;
		registers[9] = 0xe9ff;
		registers[10] = 0x0c00;
		registers[15] = 0x3000;
		rediscover(&now);
		before = publishes;
		phy_link_tick(now);
		expect_gigabit_only_advertisement(writes_before, restarts_before + 1u);
		assert(publishes > before);
		assert(status_word == 13u);
		now += 125000000u;
		expect_poll(now, 13);
	}
	printf("PHY_OK transfers=%u delay_cycles=%llu\n", transfers,
	       (unsigned long long)delay_cycles);
	return 0;
}
