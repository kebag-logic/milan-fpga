/* SPDX-License-Identifier: (GPL-2.0 OR MIT) */
/* Pin-level Clause-22 peer behind the firmware's three MDIO and link-status
 * accessors, shared by phy_host.c and the PHY build of nvm_host.c. */
#ifndef PHY_PEER_H
#define PHY_PEER_H
#include <assert.h>
#include <stdint.h>
#include <stdio.h>

void milan_mac_phy_mdio_w_write(uint32_t value);
uint32_t milan_mac_phy_mdio_r_read(void);
void milan_mac_link_status_write(uint32_t value);

static uint16_t registers[32];
static unsigned int clock_bit;
static unsigned int previous_pins;
static unsigned int command_bits;
static unsigned int reply_bit;
static unsigned int transfers;
static unsigned int target_address = 7;
static unsigned int input_word;
static unsigned int status_word;
static unsigned int ups;
static unsigned int downs;
static unsigned int publishes;
static int latched_down;
static int acknowledge = 1;
static unsigned int nak_register = 32;
/* #840: the Clause-22 writes this PHY accepted, in order, and the
 * auto-negotiation restarts they requested (IEEE 802.3 22.2.4.1.7). */
static unsigned int write_bits;
static unsigned int writes;
static unsigned int written_register[64];
static unsigned int written_value[64];
static unsigned int restarts;
/* #840: the reads addressed to this PHY, per register, so a register the
 * PHY init should read once per boot is graded against every later poll. */
static unsigned int reads_of[32];
/* THE RESOLUTION (#1135): the vendor status register reads the link the PHY
 * resolved, as the RTL8211E's PHYSR (register 17, PHYID1 0x001c: speed
 * 15:14, full duplex 13, resolved 11, link 10) or the DP83848's PHYSTS
 * (register 16, PHYID1 0x2000: link 0, 10 Mb/s 1, full duplex 2): on a link
 * up, BMCR's forced mode, or with negotiation complete the highest mode the
 * pages in force share with the partner's (registers 5 and 10; 1000BASE-T
 * only with BMSR's extended status, register 15's 1000BASE-T and no
 * MASTER-SLAVE fault). A page written is in force once a restart is taken
 * (28.2.4.1.3); the next `drop_restarts` restart writes are lost whole, so
 * the pages before the write stay in force, and every write to register
 * `drop_writes_of` is lost. Where `vendor_raw` registers 16 and 17 read as
 * the test set them. */
static int vendor_raw;
static unsigned int drop_restarts;
static unsigned int drop_writes_of = 32;
static int page_pending;
static uint16_t page_in_force[2];

/* The mode the PHY resolved: 0 none, else 1 | the speed code (0 10, 1 100,
 * 2 1000 Mb/s) << 1 | full duplex << 3, as the link-status word. */
static unsigned int phy_peer_resolution(void)
{
	const unsigned int bmcr = registers[0];
	const unsigned int local = page_pending ? page_in_force[0] : registers[4];
	const unsigned int gig = page_pending ? page_in_force[1] : registers[9];
	const unsigned int common = local & registers[5];
	const unsigned int g = (gig << 2) & registers[10];

	if (!(registers[1] & 4u))
		return 0;
	if (!(bmcr & 0x1000u))
		return 1u | ((bmcr & 0x40u) ? 4u : (bmcr & 0x2000u) ? 2u : 0u) | ((bmcr & 0x100u) ? 8u : 0u);
	if (!(registers[1] & 0x20u))
		return 0;
	if ((registers[1] & 0x100u) && (registers[15] & 0x3000u) && !(registers[10] & 0x8000u) && (g & 0xc00u))
		return 5u | ((g & 0x800u) ? 8u : 0u);
	return (common & 0x100u) ? 11u : (common & 0x80u) ? 3u : (common & 0x40u) ? 9u :
		(common & 0x20u) ? 1u : 0u;
}

static unsigned int phy_peer_read(unsigned int reg)
{
	unsigned int r;

	if (vendor_raw || !((reg == 17u && registers[2] == 0x001cu) || (reg == 16u && registers[2] == 0x2000u)))
		return registers[reg];
	r = phy_peer_resolution();
	if (!r)
		return 0;
	if (reg == 16u)
		return 1u | ((r & 6u) ? 0u : 2u) | ((r & 8u) ? 4u : 0u);
	return ((r >> 1) & 3u) << 14 | ((r & 8u) ? 0x2000u : 0u) | 0x0c00u;
}

/* IEEE 802.3 22.2.4.5: a write's TA is 10 and its data follows, all driven
 * by the station. Bit 0.9 self-clears once the restart is taken. */
static void phy_peer_write_bit(uint32_t value)
{
	unsigned int reg = command_bits & 31u;

	assert(value & 2u);
	write_bits = (write_bits << 1) | ((value >> 2) & 1u);
	reply_bit = 1;
	if (clock_bit != 63u || ((command_bits >> 5) & 31u) != target_address ||
	    !acknowledge)
		return;
	assert((write_bits >> 16) == 2u);
	assert(writes < 64u);
	written_register[writes] = reg;
	written_value[writes] = write_bits & 0xffffu;
	++writes;
	if (reg == drop_writes_of)
		return;
	if (reg == 0u && (write_bits & 0x0200u) && drop_restarts) {
		--drop_restarts;
		return;
	}
	if ((reg == 4u || reg == 9u) && !page_pending) {
		page_in_force[0] = registers[4];
		page_in_force[1] = registers[9];
		page_pending = 1;
	}
	registers[reg] = (uint16_t)(write_bits & 0xffffu);
	if (reg == 0u && (registers[0] & 0x0200u)) {
		++restarts;
		page_pending = 0;
		registers[0] &= (uint16_t)~0x0200u;
	}
}

void milan_mac_phy_mdio_w_write(uint32_t value)
{
	if ((value & 1u) && !(previous_pins & 1u)) {
		assert(clock_bit < 64u);
		if (clock_bit < 46u) {
			assert(value & 2u);
			if (clock_bit < 32u)
				assert(value & 4u);
			else
				command_bits = (command_bits << 1) | ((value >> 2) & 1u);
			write_bits = 0;
			reply_bit = 1;
		} else if ((command_bits >> 10) == 5u) {
			phy_peer_write_bit(value);
		} else {
			unsigned int addressed = ((command_bits >> 5) & 31u) == target_address;

			assert(!(value & 2u));
			assert((command_bits >> 10) == 6u);
			if (clock_bit == 46u) {
				unsigned int reg = command_bits & 31u;

				input_word = phy_peer_read(reg);
				if (addressed)
					++reads_of[reg];
				if (reg == 1u && latched_down && addressed) {
					input_word &= ~4u;
					latched_down = 0;
				}
			}
			/* IEEE 802.3 22.3.4: edge k launches frame bit k+1.
			 * Edge 46 launches TA zero; edge 47 launches D15. */
			reply_bit = clock_bit == 46u ? 0u : clock_bit == 63u ? 1u :
				((input_word >> (62u - clock_bit)) & 1u);
			if (!addressed || !acknowledge || (command_bits & 31u) == nak_register)
				reply_bit = 1;
		}
		++clock_bit;
	}
	if (!(value & 1u) && clock_bit == 64u) {
		clock_bit = 0;
		command_bits = 0;
		++transfers;
	}
	previous_pins = value;
}

uint32_t milan_mac_phy_mdio_r_read(void)
{
	return reply_bit;
}

void milan_mac_link_status_write(uint32_t value)
{
	assert(value < 16u);
	if ((status_word ^ value) & 1u) {
		if (value & 1u)
			++ups;
		else
			++downs;
	}
	status_word = value;
	++publishes;
	printf("PHY_PUBLISH value=%u up=%u down=%u\n", value, ups, downs);
}

#endif
