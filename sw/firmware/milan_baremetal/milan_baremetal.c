/* SPDX-License-Identifier: (GPL-2.0 OR MIT) */

#include <stdint.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>

#include <generated/csr.h>
#include <generated/mem.h>
#include <generated/soc.h>

#include <hw/common.h>
#include <libbase/crc.h>
#include <system.h>

#include "command.h"
#include "init.h"

#define MILAN_ID             0x000u
#define MILAN_VERSION        0x004u
#define MILAN_MAC_CTRL       0x100u
#define MILAN_MAC_ADDR_LO    0x108u
#define MILAN_MAC_ADDR_HI    0x10cu
#define MILAN_PTP_CTRL       0x500u
#define MILAN_PTP_TOD_WR_LO  0x510u
#define MILAN_PTP_TOD_WR_HI  0x514u
#define MILAN_PTP_CMD        0x520u
#define MILAN_PTP_TOD_RD_LO  0x530u
#define MILAN_PTP_TOD_RD_HI  0x534u
#define MILAN_ADP_CTRL       0x600u
#define MILAN_ADP_EID_LO     0x604u
#define MILAN_ADP_EID_HI     0x608u
#define MILAN_ADP_MID_LO     0x60cu
#define MILAN_ADP_MID_HI     0x610u
#define MILAN_ADP_GM_LO      0x624u
#define MILAN_ADP_GM_HI      0x628u
#define MILAN_AAF_CTRL       0x654u
#define MILAN_LWSRP_CTRL     0x680u
#define MILAN_LWSRP_VID      0x684u
#define MILAN_MAAP_CTRL      0x6ccu
#define MILAN_TCAM_CTRL      0x700u
#define MILAN_GPTP_PDELAY    0x6e4u
#define MILAN_AS_PARENT_LO   0x730u
#define MILAN_AS_PARENT_HI   0x734u
#define MILAN_CRF_TX_CTRL    0x750u
#define MILAN_CLKV_STAT      0x77cu
#define MILAN_AS_PATH_CMD    0x7e4u
/* issue #358: the timestamp latency corrections the fabric gPTP plane
 * is applying, {ingress_ns[31:16], egress_ns[15:0]}. RO live, option
 * OFF reads zero. Published so a bench reading this console sees what
 * the gateware IS applying, rather than what a config file says. */
#define MILAN_GPTP_LAT       0x7f0u
#define MILAN_PP_CTRL        0x920u
#define MILAN_PP_STAT        0x924u

#define MILAN_ID_MAGIC       0x4d494c4eu
#define MILAN_PTP_LOAD       0x1u
#define MILAN_PTP_SNAPSHOT   0x4u

static int aem_loaded;

static inline volatile uint32_t *milan_reg(unsigned int offset)
{
	return (volatile uint32_t *)(MILAN_CSR_BASE + offset);
}

static inline uint32_t milan_read(unsigned int offset)
{
	return *milan_reg(offset);
}

static inline void milan_write(unsigned int offset, uint32_t value)
{
	*milan_reg(offset) = value;
	__asm__ volatile("fence iorw, iorw" ::: "memory");
}

static void print_tod(uint64_t ns)
{
	printf("TAI_NS=0x%08lx%08lx\n",
	       (unsigned long)(ns >> 32), (unsigned long)ns);
}

static uint64_t gettime_ns(void)
{
	uint32_t hi1;
	uint32_t hi2;
	uint32_t lo;

	milan_write(MILAN_PTP_CMD, MILAN_PTP_SNAPSHOT);
	cdelay(128);
	do {
		hi1 = milan_read(MILAN_PTP_TOD_RD_HI);
		lo = milan_read(MILAN_PTP_TOD_RD_LO);
		hi2 = milan_read(MILAN_PTP_TOD_RD_HI);
	} while (hi1 != hi2);
	return ((uint64_t)hi2 << 32) | lo;
}

static void settime_ns(uint64_t ns)
{
	milan_write(MILAN_PTP_TOD_WR_LO, (uint32_t)ns);
	milan_write(MILAN_PTP_TOD_WR_HI, (uint32_t)(ns >> 32));
	milan_write(MILAN_PTP_CMD, MILAN_PTP_LOAD);
}

static int parse_u64(const char *text, uint64_t *value)
{
	char *end;
	unsigned long long parsed;

	errno = 0;
	parsed = strtoull(text, &end, 0);
	if (errno == ERANGE || *text == '\0' || *end != '\0')
		return 0;
	*value = (uint64_t)parsed;
	return 1;
}

static int seconds_to_ns(uint64_t seconds, uint64_t nanoseconds,
			 uint64_t *value)
{
	if (nanoseconds >= 1000000000ull ||
	    seconds > (UINT64_MAX - nanoseconds) / 1000000000ull)
		return 0;
	*value = seconds * 1000000000ull + nanoseconds;
	return 1;
}

/*
 * ---- Saved state: the flash writer behind KL_nvm_backend (issue #70) ----
 *
 * The fabric keeps the persisted record image in main memory (design page
 * docs/design/SAVED_STATE_FASTCONNECT.md section 8) and this firmware owns
 * the media (section 3): at boot it validates the two journal slots through
 * the memory-mapped flash, stages the newer accepted KLJ2 container in the
 * reserved window, hands the backend the control tuple of section 8.2 and
 * starts the restore walk; afterwards it heartbeats from the console's idle
 * hook and, when the backend reports committed changes no slot holds, wraps
 * the record area into a container and promotes it into the slot that is
 * NOT authoritative (section 7). The container's header and trailer are the
 * firmware's; the record area is written in place by the processor through
 * the backend and copied verbatim, which is why a record the processor has
 * never written is its span of 0xFF (section 6.1, the erased-record rule).
 */
#define MILAN_PP_NVM_SEL     0x934u
#define MILAN_PP_NVM_DATA    0x938u
#define MILAN_PP_NVM_STAT    0x93cu

#define MILAN_PP_STAT_RESTORE_DONE (1u << 2)
#define MILAN_PP_STAT_RESTORE_FAIL (1u << 3)
#define MILAN_PP_STAT_NVM_BACKED   (1u << 6)
#define MILAN_PP_STAT_NVM_BLANK    (1u << 7)
/* The D3 walk's CLOSED terminal (processor pin d352bbaa): fail and never
 * done, with AECP held until reset; the restore could not prove the AEM
 * image. [17] is its roll-back to DEFAULTS, [20:18] its first abort cause
 * and [22:21] the binding walk's (docs/reference/REGISTER_MAP.md). */
#define MILAN_PP_STAT_RESTORE_CLOSED (1u << 16)

/* The backend's control words: PP_NVM_SEL indices (REGISTER_MAP.md 0x934). */
#define NVM_W_IMG_BASE   0u
#define NVM_W_IMG_LEN    1u
#define NVM_W_SEQ        2u
#define NVM_W_STAT       3u
#define NVM_W_MAP_IN     0x20u
#define NVM_W_MAP_OUT    0x30u
#define NVM_STAT_VALID   0x10u
#define NVM_STROBE_HB    0x1u
#define NVM_STROBE_ACK   0x2u
#define NVM_STROBE_START 0x4u
/* The snapshot-ownership contract (docs/design/SAVED_STATE_SNAPSHOT_OWNERSHIP.md
 * section 5.1): the capture strobes, the capture identity word and the eight
 * ownership words. */
#define NVM_STROBE_ARM     0x8u
#define NVM_STROBE_ATTEST  0x10u
#define NVM_STROBE_RELEASE 0x20u
#define NVM_STROBE_RELOAD  0x40u
#define NVM_W_CAPID        5u
#define NVM_W_OWN0         8u
#define NVM_OWN_WORDS      8u
/* The ownership vector is the record-id space, not a shape: 256 ids at 32
 * bits each. nvm_capture() unrolls its read with literal indices, so a
 * different count would silently read fewer words; this refuses it at
 * compile time without spending the one #error directive the builder gate
 * pins. */
typedef char nvm_own_words_is_eight[(NVM_OWN_WORDS == 8u) ? 1 : -1];
#define NVM_CAP_TAG        0xc3u
/* PP_NVM_STAT read bits. [3], [11] and [2] are the load bits: load pending
 * (a boot window load MAY STILL BE ACCEPTED -- read it as that, not as "no
 * RELOAD has been accepted"), the last RELOAD refused, and load accepted (a
 * RELOAD HAS been accepted since the backend's reset; while it is 0 the
 * backend arms no capture). */
#define NVM_RD_LOAD_ACC    (1u << 2)
#define NVM_RD_LOAD_PEND   (1u << 3)
#define NVM_RD_DEV_BUSY    (1u << 4)
#define NVM_RD_BACKED      (1u << 6)
#define NVM_RD_IMG_VALID   (1u << 7)
#define NVM_RD_DIRTY       (1u << 8)   /* committable image work */
#define NVM_RD_STALE       (1u << 9)
#define NVM_RD_COMMIT_BUSY (1u << 10)
#define NVM_RD_RELOAD_REF  (1u << 11)
#define NVM_RD_CAP_OPEN    (1u << 16)
#define NVM_RD_CAP_ATTEST  (1u << 19)
#define NVM_RD_ACK_REF     (1u << 20)
#define NVM_RD_ARM_REF     (1u << 21)
#define NVM_RD_PEND        (1u << 22)
#define NVM_RD_UNRES       (1u << 23)

/* The build-time refusal of section 14. A writer is compiled only against the
 * gateware contract it implements: the generator that emits contract 3
 * withdraws the older writer's image-base constant and publishes
 * MILAN_NVM_LIVE_BASE and MILAN_NVM_STAGE_BASE instead, so an older writer
 * does not compile against it, and this refusal keeps this writer from
 * compiling against an older generator. */
#if !defined(MILAN_NVM_CONTRACT) || MILAN_NVM_CONTRACT != 3
#error "saved-state writer implements contract 3; the gateware generator did not publish MILAN_NVM_CONTRACT 3"
#endif

/* KLJ2, design page section 6.1. */
#define KLJ2_MAGIC     0x324a4c4bu
#define KLJ2_FMT_VER   0x00020000u
#define KLJ2_HDR       40u
#define KLJ2_TRAILER   4u
#define REC_HDR        8u
#define REC_MAGIC      0x1722u
#define NVM_ERASED     0xffu
#define NVM_NAME_BYTES 64u
#define NVM_MAP_ENTRY  8u

/* Section 6.2 verdicts, then the writer's three transaction verdicts. */
#define VD_OK         0u
#define VD_MAGIC      1u
#define VD_VER        2u
#define VD_LEN        3u
#define VD_CRC        4u
#define VD_ENT        5u
#define VD_SHAPE      6u
#define VD_REC        7u
#define VD_STALE      8u
#define VD_BLANK      9u
#define VD_INCOMPLETE 10u
#define VD_ERASE      11u
#define VD_PROGRAM    12u
#define VD_VERIFY     13u
#define VD_COUNT      14u

/* The section 4.2 id blocks; the BINDING base is the donor's, generated. */
#define NVM_ID_CFG   0x00u
#define NVM_ID_SUID  0x01u
#define NVM_ID_RATE  0x02u
#define NVM_ID_CLKS  0x0au
#define NVM_ID_MCR   0x12u
#define NVM_ID_FMTI  0x30u
#define NVM_ID_FMTO  0x40u
#define NVM_ID_PTOF  0x50u
#define NVM_ID_MAPI  0x60u
#define NVM_ID_MAPO  0x70u
#define NVM_ID_NAME  0x80u
#define NVM_BLOCKS   12u

/* Fixed payload lengths, section 4.1. */
#define NVM_PL_CFG  2u
#define NVM_PL_SUID 8u
#define NVM_PL_RATE 4u
#define NVM_PL_CLKS 2u
#define NVM_PL_MCR  66u
#define NVM_PL_BIND 20u
#define NVM_PL_FMT  8u
#define NVM_PL_PTOF 4u

/*
 * The record area, sized from the generated counts alone so that every
 * store into the staged image is bounded by a constant. The compiler folds
 * these; the block table below walks the same set at run time and boot
 * refuses persistence if the two disagree.
 */
#define NVM_SZ(plen) (REC_HDR + (plen))
#define NVM_PORT_SZ(k, n, cl) (((k) < (n)) ? NVM_SZ(NVM_MAP_ENTRY * (cl)) : 0u)
#define NVM_MAPI_BYTES \
	(NVM_PORT_SZ(0u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_0) + \
	 NVM_PORT_SZ(1u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_1) + \
	 NVM_PORT_SZ(2u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_2) + \
	 NVM_PORT_SZ(3u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_3) + \
	 NVM_PORT_SZ(4u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_4) + \
	 NVM_PORT_SZ(5u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_5) + \
	 NVM_PORT_SZ(6u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_6) + \
	 NVM_PORT_SZ(7u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_7) + \
	 NVM_PORT_SZ(8u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_8) + \
	 NVM_PORT_SZ(9u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_9) + \
	 NVM_PORT_SZ(10u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_10) + \
	 NVM_PORT_SZ(11u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_11) + \
	 NVM_PORT_SZ(12u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_12) + \
	 NVM_PORT_SZ(13u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_13) + \
	 NVM_PORT_SZ(14u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_14) + \
	 NVM_PORT_SZ(15u, MILAN_NVM_N_SPORT_IN, MILAN_NVM_MAPIN_ENTRIES_15))
#define NVM_MAPO_BYTES \
	(NVM_PORT_SZ(0u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_0) + \
	 NVM_PORT_SZ(1u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_1) + \
	 NVM_PORT_SZ(2u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_2) + \
	 NVM_PORT_SZ(3u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_3) + \
	 NVM_PORT_SZ(4u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_4) + \
	 NVM_PORT_SZ(5u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_5) + \
	 NVM_PORT_SZ(6u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_6) + \
	 NVM_PORT_SZ(7u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_7) + \
	 NVM_PORT_SZ(8u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_8) + \
	 NVM_PORT_SZ(9u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_9) + \
	 NVM_PORT_SZ(10u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_10) + \
	 NVM_PORT_SZ(11u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_11) + \
	 NVM_PORT_SZ(12u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_12) + \
	 NVM_PORT_SZ(13u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_13) + \
	 NVM_PORT_SZ(14u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_14) + \
	 NVM_PORT_SZ(15u, MILAN_NVM_N_SPORT_OUT, MILAN_NVM_MAPOUT_ENTRIES_15))
#define NVM_FIXED_BYTES \
	(NVM_SZ(NVM_PL_CFG) + NVM_SZ(NVM_PL_SUID) + \
	 MILAN_NVM_N_AUDIO_UNIT * NVM_SZ(NVM_PL_RATE) + \
	 MILAN_NVM_N_CLK_DOM * (NVM_SZ(NVM_PL_CLKS) + NVM_SZ(NVM_PL_MCR)) + \
	 MILAN_NVM_N_STREAM_IN * (NVM_SZ(NVM_PL_BIND) + NVM_SZ(NVM_PL_FMT)) + \
	 MILAN_NVM_N_STREAM_OUT * (NVM_SZ(NVM_PL_FMT) + NVM_SZ(NVM_PL_PTOF)))
#define NVM_AREA_RAW (NVM_FIXED_BYTES + NVM_MAPI_BYTES + NVM_MAPO_BYTES + \
		      MILAN_NVM_N_NAME * NVM_SZ(NVM_NAME_BYTES))
#define NVM_AREA_LEN ((NVM_AREA_RAW + 3u) & ~3u)
#define NVM_PAD_LEN  (NVM_AREA_LEN - NVM_AREA_RAW)
#define NVM_IMG_LEN  (KLJ2_HDR + NVM_AREA_LEN + KLJ2_TRAILER)
#define NVM_N_REC    (2u + MILAN_NVM_N_AUDIO_UNIT + 2u * MILAN_NVM_N_CLK_DOM + \
		      2u * MILAN_NVM_N_STREAM_IN + 2u * MILAN_NVM_N_STREAM_OUT + \
		      MILAN_NVM_N_SPORT_IN + MILAN_NVM_N_SPORT_OUT + MILAN_NVM_N_NAME)

/* The media: two 64 KiB slots (section 5), one erase block each. */
#define NVM_SLOT_BYTES (MILAN_FLASH_JOURNAL_SIZE / 2u)
#define NVM_SLOT_A     MILAN_FLASH_JOURNAL_OFFSET
#define NVM_SLOT_B     (MILAN_FLASH_JOURNAL_OFFSET + NVM_SLOT_BYTES)
#define NVM_SLOT_NONE  0xffffffffu
#define NVM_FLASH_PAGE 256u
#define NVM_CMD_WREN   0x06u
#define NVM_CMD_RDSR   0x05u
#define NVM_CMD_SE     0xd8u
#define NVM_CMD_PP     0x02u
#define NVM_SR_WIP     0x01u

/*
 * Timing, generated (MILAN_NVM_*_MS, scripts/nvm_shape.py WRITER_TIMING_MS,
 * which cites the design-page section behind each). The heartbeat period is
 * half the section 9.4 maximum (500 ms), the erase timeout covers the
 * datasheet tSE maximum (3 s) inside the 8 s commit deadline, and the
 * debounce is the ruled DR2a 1,000 ms firmware first-dirty window, after the
 * processor's own 500 ms producer window (docs/design/
 * SAVED_STATE_MATERIALIZATION.md section 15.1): a power cut inside them
 * loses exactly the changes nvm_pend and nvm_dirty are reporting.
 */
#define NVM_MS(n)              ((uint64_t)(n) * 1000000ull)
#define NVM_HEARTBEAT_NS       NVM_MS(MILAN_NVM_HEARTBEAT_MS)
#define NVM_DEBOUNCE_NS        NVM_MS(MILAN_NVM_DEBOUNCE_MS)
#define NVM_ERASE_TIMEOUT_NS   NVM_MS(MILAN_NVM_ERASE_TIMEOUT_MS)
#define NVM_PROGRAM_TIMEOUT_NS NVM_MS(MILAN_NVM_PROGRAM_TIMEOUT_MS)
#define NVM_RESTORE_TIMEOUT_NS NVM_MS(MILAN_NVM_RESTORE_TIMEOUT_MS)
/* How many times the boot repeats a window load the backend refused. At a
 * cold boot no producer is enabled before the restore walk, so the first load
 * is accepted; a refusal means something outside that sequence wrote the
 * window, and each repeat re-bases and reloads from the start (section 5.3). */
#define NVM_LOAD_TRIES         4u
/* How many times the boot reads one slot before its verdict stands, and how
 * many times it re-stages the slot it picked (#671). The memory-mapped read
 * always returns bytes, so a media fault shows only as two reads of one slot
 * that return different bytes: the rule and the bound of
 * sw/firmware/ctrl_nvm/README.md, Boot items 3 and 9. */
#define NVM_READ_TRIES         3u

void set_idle_hook(void (*fptr)(void));
void bios_dispatch_hook_required(void);
void command_dispatch_hook(void);

struct nvm_block {
	uint8_t base;
	uint8_t count;
	uint8_t map_dir;   /* 0 fixed payload, 1 input channel map, 2 output */
	uint16_t plen;
};

/* One record of the shape, by value: `ok` is 0 when there is no such record. */
struct nvm_rec {
	unsigned int id;
	unsigned int plen;
	int ok;
};

/*
 * One capture, by value: `ok` is 0 when no capture was opened or the backend
 * did not attest the one that was, and `id` is the backend's capture identity
 * beside it. The identity CANNOT carry that answer itself: the backend
 * advances a plain wrapping counter (snapshot-ownership section 5.4), so one
 * capture in every 2**CAP_ID_W_P has the identity 0, and a writer reading 0
 * as "no capture" would defer a commit the backend had attested.
 */
struct nvm_cap {
	uint32_t id;
	int ok;
};

/*
 * One read of a journal slot into the private stage (#671): its section 6.2
 * verdict, the sequence it names when that verdict is VD_OK and 0 otherwise
 * (no generation is ever taken from bytes that failed validation), and for a
 * refusal the count of bytes the read delivered, a CRC-32 over all of them but
 * the last four, and those four whole. The verdict is judged on exactly those
 * bytes, so two reads that return the same bytes are judged alike, and two
 * that do not were not both read cleanly.
 */
struct nvm_read {
	unsigned int vd;
	uint32_t seq;
	uint32_t digest;
	uint32_t tail;
	uint32_t bytes;
};
/* A slot is read whole into the stage, so the stage must hold the longest
 * container rule 3 admits. */
typedef char nvm_slot_fits_stage[(NVM_SLOT_BYTES <= MILAN_NVM_IMAGE_MAX) ? 1 : -1];

static const uint8_t nvm_mapin_entries[16] = {
	MILAN_NVM_MAPIN_ENTRIES_0, MILAN_NVM_MAPIN_ENTRIES_1, MILAN_NVM_MAPIN_ENTRIES_2, MILAN_NVM_MAPIN_ENTRIES_3,
	MILAN_NVM_MAPIN_ENTRIES_4, MILAN_NVM_MAPIN_ENTRIES_5, MILAN_NVM_MAPIN_ENTRIES_6, MILAN_NVM_MAPIN_ENTRIES_7,
	MILAN_NVM_MAPIN_ENTRIES_8, MILAN_NVM_MAPIN_ENTRIES_9, MILAN_NVM_MAPIN_ENTRIES_10, MILAN_NVM_MAPIN_ENTRIES_11,
	MILAN_NVM_MAPIN_ENTRIES_12, MILAN_NVM_MAPIN_ENTRIES_13, MILAN_NVM_MAPIN_ENTRIES_14, MILAN_NVM_MAPIN_ENTRIES_15,
};
static const uint8_t nvm_mapout_entries[16] = {
	MILAN_NVM_MAPOUT_ENTRIES_0, MILAN_NVM_MAPOUT_ENTRIES_1, MILAN_NVM_MAPOUT_ENTRIES_2, MILAN_NVM_MAPOUT_ENTRIES_3,
	MILAN_NVM_MAPOUT_ENTRIES_4, MILAN_NVM_MAPOUT_ENTRIES_5, MILAN_NVM_MAPOUT_ENTRIES_6, MILAN_NVM_MAPOUT_ENTRIES_7,
	MILAN_NVM_MAPOUT_ENTRIES_8, MILAN_NVM_MAPOUT_ENTRIES_9, MILAN_NVM_MAPOUT_ENTRIES_10, MILAN_NVM_MAPOUT_ENTRIES_11,
	MILAN_NVM_MAPOUT_ENTRIES_12, MILAN_NVM_MAPOUT_ENTRIES_13, MILAN_NVM_MAPOUT_ENTRIES_14, MILAN_NVM_MAPOUT_ENTRIES_15,
};
static const struct nvm_block nvm_blocks[NVM_BLOCKS] = {
	{NVM_ID_CFG, 1, 0, NVM_PL_CFG},
	{NVM_ID_SUID, 1, 0, NVM_PL_SUID},
	{NVM_ID_RATE, MILAN_NVM_N_AUDIO_UNIT, 0, NVM_PL_RATE},
	{NVM_ID_CLKS, MILAN_NVM_N_CLK_DOM, 0, NVM_PL_CLKS},
	{NVM_ID_MCR, MILAN_NVM_N_CLK_DOM, 0, NVM_PL_MCR},
	{MILAN_NVM_BIND_BASE, MILAN_NVM_N_STREAM_IN, 0, NVM_PL_BIND},
	{NVM_ID_FMTI, MILAN_NVM_N_STREAM_IN, 0, NVM_PL_FMT},
	{NVM_ID_FMTO, MILAN_NVM_N_STREAM_OUT, 0, NVM_PL_FMT},
	{NVM_ID_PTOF, MILAN_NVM_N_STREAM_OUT, 0, NVM_PL_PTOF},
	{NVM_ID_MAPI, MILAN_NVM_N_SPORT_IN, 1, 0},
	{NVM_ID_MAPO, MILAN_NVM_N_SPORT_OUT, 2, 0},
	{NVM_ID_NAME, MILAN_NVM_N_NAME, 0, NVM_NAME_BYTES},
};
static const char *const nvm_verdict_name[VD_COUNT] = {
	"VD_OK", "VD_MAGIC", "VD_VER", "VD_LEN", "VD_CRC", "VD_ENT", "VD_SHAPE",
	"VD_REC", "VD_STALE", "VD_BLANK", "VD_INCOMPLETE", "VD_ERASE",
	"VD_PROGRAM", "VD_VERIFY",
};

/* Identity and shape must admit a writer before any service access. */
static int nvm_started;
static int nvm_ready;
/* This writer has disabled itself for the rest of this reset and will never
 * commit again. It stops answering the liveness deadline, so the fabric
 * revokes nvm_backed and a controller reads the state as what it is, a port
 * with no writer -- never as a commit that is merely in flight (section
 * 5.3, the terminal row). */
static int nvm_retired;
static int nvm_in_commit;
/* a RELEASE that waits for the flash to end a write that ran out of time */
static int nvm_release_due;
static uint32_t nvm_seq;
static uint32_t nvm_auth_slot = NVM_SLOT_NONE;
static unsigned int nvm_verdict_a;
static unsigned int nvm_verdict_b;
static unsigned int nvm_last_verdict;
static unsigned int nvm_commits_ok;
static unsigned int nvm_commits_failed;
static unsigned int nvm_captures_refused;
static unsigned int nvm_acks_refused;
static uint64_t nvm_hb_last;
static uint64_t nvm_dirty_since;
/* Slots that gave no standing verdict this boot, or that were picked and
 * never read back as they were judged (bit 0 A, bit 1 B). Their authority is
 * unknown, so a writer that would go live is HELD until reset instead (#671). */
static unsigned int nvm_unread;
/* Of those, the slots that were judged and picked and then did not read back
 * as judged, so the console names that cause and not a missing verdict. */
static unsigned int nvm_unstaged;
/* The writer is HELD (nvm_go_live()): it would have gone live with a slot
 * UNREAD. A boot that retires the writer for another cause may leave a slot
 * unread too, and the console then names that cause, not the slot. */
static int nvm_held;
/* Boot reads whose bytes differed from every earlier read of the slot, and
 * re-stages that did not read back as judged. A floor: a refused read that a
 * later read of the slot outvotes with VD_OK is not counted, as in
 * sw/firmware/ctrl_nvm. */
static unsigned int nvm_read_faults;

/*
 * The live window and the private stage. Macros rather than helpers on
 * purpose: every store into either is then a constant base plus a loop index
 * the compiler bounds, which is what lets the builder gate's compiled census
 * place each one. The backend reads and writes the LIVE window's record area
 * in place; nothing but this firmware ever touches the STAGE, which is why an
 * attested copy in it cannot move under the seal, the program or the
 * read-back.
 */
#define NVM_IMG ((volatile uint8_t *)MILAN_NVM_LIVE_BASE)
#define NVM_STG ((volatile uint8_t *)MILAN_NVM_STAGE_BASE)
typedef uint32_t nvm_word_t;

static void nvm_heartbeat_tick(void);

static const volatile uint8_t *nvm_slot(uint32_t offset)
{
	return (const volatile uint8_t *)(SPIFLASH_BASE + offset);
}

static uint32_t nvm_rd32(const volatile uint8_t *p)
{
	return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
	       ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* CRC-32/ISO-HDLC over the image bytes, the trailer's algorithm (6.1). */
static uint32_t nvm_crc32(const volatile uint8_t *p, uint32_t len)
{
	uint32_t crc = 0xffffffffu;
	uint32_t i;
	unsigned int bit;

	for (i = 0; i < len; ++i) {
		/* A slot CRC can exceed the service window on the largest shape.
		 * Boot validation precedes writer arming; runtime validation does not. */
		if (nvm_ready && (i & 255u) == 0)
			nvm_heartbeat_tick();
		crc ^= p[i];
		for (bit = 0; bit < 8; ++bit)
			crc = (crc >> 1) ^ (0xedb88320u & (0u - (crc & 1u)));
	}
	return ~crc;
}

/* CCITT-FALSE, the donor's F07.8 record digest, continued from `crc`. */
static uint16_t nvm_crc16(const volatile uint8_t *p, uint32_t len, uint16_t crc)
{
	uint32_t i;
	unsigned int bit;

	for (i = 0; i < len; ++i) {
		crc ^= (uint16_t)((uint16_t)p[i] << 8);
		for (bit = 0; bit < 8; ++bit)
			crc = (uint16_t)((crc & 0x8000u) ? ((crc << 1) ^ 0x1021u)
						  : ((unsigned int)crc << 1));
	}
	return crc;
}

static int nvm_all_erased(const volatile uint8_t *p, uint32_t len)
{
	uint32_t i;

	for (i = 0; i < len; ++i)
		if (p[i] != NVM_ERASED)
			return 0;
	return 1;
}

static unsigned int nvm_block_plen(const struct nvm_block *b, unsigned int index)
{
	if (b->map_dir == 1)
		return NVM_MAP_ENTRY * nvm_mapin_entries[index & 0xfu];
	if (b->map_dir == 2)
		return NVM_MAP_ENTRY * nvm_mapout_entries[index & 0xfu];
	return b->plen;
}

/* The next record this shape requires after id `last` (-1 for the first). */
static struct nvm_rec nvm_rec_after(int last)
{
	struct nvm_rec rec = {0x100u, 0, 0};
	const struct nvm_block *hit = 0;
	unsigned int i;

	for (i = 0; i < NVM_BLOCKS; ++i) {
		const struct nvm_block *b = &nvm_blocks[i];
		unsigned int first = (last + 1 > (int)b->base) ?
				     (unsigned int)(last + 1) : b->base;

		if (b->count && first < (unsigned int)b->base + b->count &&
		    first < rec.id) {
			rec.id = first;
			hit = b;
		}
	}
	if (hit) {
		rec.plen = nvm_block_plen(hit, rec.id - hit->base);
		rec.ok = 1;
	}
	return rec;
}

/* Whether `id` is a record of this shape, and its payload length if so. */
static struct nvm_rec nvm_rec_lookup(unsigned int id)
{
	struct nvm_rec rec = {id, 0, 0};
	unsigned int i;

	for (i = 0; i < NVM_BLOCKS; ++i) {
		const struct nvm_block *b = &nvm_blocks[i];

		if (id >= b->base && id < (unsigned int)b->base + b->count) {
			rec.plen = nvm_block_plen(b, id - b->base);
			rec.ok = 1;
		}
	}
	return rec;
}

/* The run-time walk and the compile-time sizes must describe one set. */
static int nvm_shape_consistent(void)
{
	unsigned int count = 0;
	unsigned int bytes = 0;
	struct nvm_rec rec = nvm_rec_after(-1);

	while (rec.ok) {
		count++;
		bytes += REC_HDR + rec.plen;
		rec = nvm_rec_after((int)rec.id);
	}
	return count == NVM_N_REC && bytes == NVM_AREA_RAW &&
	       NVM_IMG_LEN <= MILAN_NVM_IMAGE_MAX;
}

/* The framed record at `p`, if it is one of this shape's and its crc closes. */
static struct nvm_rec nvm_frame(const volatile uint8_t *p, uint32_t room)
{
	struct nvm_rec rec = {p[3], ((unsigned int)p[4] << 8) | p[5], 0};
	struct nvm_rec want;
	uint16_t crc;

	if ((((unsigned int)p[0] << 8) | p[1]) != REC_MAGIC ||
	    p[2] != MILAN_NVM_REC_LAYOUT || REC_HDR + rec.plen > room)
		return rec;
	crc = nvm_crc16(p + REC_HDR, rec.plen, nvm_crc16(p, 6, 0xffffu));
	if (crc != ((((unsigned int)p[6]) << 8) | p[7]))
		return rec;
	want = nvm_rec_lookup(rec.id);
	rec.ok = want.ok && want.plen == rec.plen;
	return rec;
}

/* Section 6.2 tests 1 to 3, which the 40 header bytes decide alone: VD_OK
 * when the container must be read on to be judged. */
static unsigned int nvm_validate_head(const volatile uint8_t *img)
{
	uint32_t img_len = nvm_rd32(img + 16);

	if (nvm_all_erased(img, KLJ2_HDR))
		return VD_BLANK;
	if (nvm_rd32(img) != KLJ2_MAGIC)
		return VD_MAGIC;
	if ((nvm_rd32(img + 4) >> 16) != (KLJ2_FMT_VER >> 16))
		return VD_VER;
	if (img_len < KLJ2_HDR + KLJ2_TRAILER || img_len > NVM_SLOT_BYTES)
		return VD_LEN;
	return VD_OK;
}

/*
 * The section 6.2 acceptance order over a container at `img`, read through
 * whatever face holds it (the flash mapping or the staged window). Zero
 * records are ever applied here: the verdict decides whether the container
 * may be offered to the backend at all. Mirrors scripts/nvm_klj2.py's
 * klj2_decode rule for rule, including the erased-record rule of 6.1.
 */
static unsigned int nvm_validate(const volatile uint8_t *img)
{
	uint32_t img_len = nvm_rd32(img + 16);
	uint32_t nrec;
	uint32_t pos;
	uint32_t end;
	uint32_t i;
	unsigned int seen = 0;
	unsigned int vd = nvm_validate_head(img);
	int last = -1;

	if (vd != VD_OK)
		return vd;
	if (nvm_crc32(img, img_len - KLJ2_TRAILER) !=
	    nvm_rd32(img + img_len - KLJ2_TRAILER))
		return VD_CRC;
	if (nvm_rd32(img + 20) != MILAN_ENTITY_ID_LO ||
	    nvm_rd32(img + 24) != MILAN_ENTITY_ID_HI)
		return VD_ENT;
	if (nvm_rd32(img + 28) != MILAN_MODEL_ID_LO ||
	    nvm_rd32(img + 32) != MILAN_MODEL_ID_HI)
		return VD_SHAPE;
	if (nvm_rd32(img + 36) != MILAN_NVM_REC_LAYOUT)
		return VD_REC;
	nrec = nvm_rd32(img + 12);
	pos = KLJ2_HDR;
	end = img_len - KLJ2_TRAILER;
	for (i = 0; i < nrec; ++i) {
		struct nvm_rec rec;

		/* Bound the record-validation walk independently of the slot CRC. */
		if (nvm_ready && (i & 15u) == 0)
			nvm_heartbeat_tick();
		if (pos + REC_HDR > end)
			return VD_LEN;
		if (nvm_all_erased(img + pos, REC_HDR)) {
			/* never written since the media was blank: the next
			 * required record, its whole span erased */
			rec = nvm_rec_after(last);
			if (!rec.ok)
				return VD_REC;
			if (pos + REC_HDR + rec.plen > end)
				return VD_LEN;
			if (!nvm_all_erased(img + pos + REC_HDR, rec.plen))
				return VD_REC;
		} else {
			rec = nvm_frame(img + pos, end - pos);
			if (!rec.ok || (int)rec.id <= last)
				return VD_REC;
		}
		last = (int)rec.id;
		pos += REC_HDR + rec.plen;
		seen++;
	}
	if (pos + ((4u - ((pos - KLJ2_HDR) & 3u)) & 3u) != end)
		return VD_LEN;
	if (seen != NVM_N_REC)
		return VD_INCOMPLETE;
	return VD_OK;
}

/* The accepted container's sequence word; meaningful after VD_OK only. */
static uint32_t nvm_seq_of(const volatile uint8_t *img)
{
	return nvm_rd32(img + 8);
}

/*
 * One read of the slot at `slot` into the private stage, judged there (#671).
 * The slot is read once, the header first and then, when the header does not
 * decide the verdict, the rest of the container, so the CRC, the records and
 * the sequence all come from the same bytes. The stage is free at boot, and
 * a capture refills it from the start (nvm_prefill_stage()).
 */
static struct nvm_read nvm_read_slot(uint32_t slot)
{
	struct nvm_read rd = {VD_LEN, 0u, 0u, 0u, KLJ2_HDR};
	const volatile uint8_t *src = nvm_slot(slot);
	uint32_t i;

	for (i = 0; i < KLJ2_HDR; ++i)
		NVM_STG[i] = src[i];
	rd.vd = nvm_validate_head(NVM_STG);
	if (rd.vd == VD_OK) {
		/* rule 3 bounds the length, and the stage holds a slot */
		rd.bytes = nvm_rd32(NVM_STG + 16);
		for (i = KLJ2_HDR; i < NVM_SLOT_BYTES; ++i) {
			if (i >= rd.bytes) {
				break;
			}
			NVM_STG[i] = src[i];
		}
		rd.vd = nvm_validate(NVM_STG);
	}
	if (rd.vd == VD_OK) {
		rd.seq = nvm_seq_of(NVM_STG);
	} else {
		/* Not one CRC-32 over every byte: over a container and the
		 * trailer that closes it, that is the same constant for every
		 * such container, however its bytes differ (R603-4-F1). */
		rd.digest = nvm_crc32(NVM_STG, rd.bytes - KLJ2_TRAILER);
		rd.tail = nvm_rd32(NVM_STG + rd.bytes - KLJ2_TRAILER);
	}
	return rd;
}

/* Whether two refused reads of one slot returned the same bytes: as many,
 * the same CRC-32 over all but the last four, and the same last four. */
static int nvm_reads_agree(struct nvm_read a, struct nvm_read b)
{
	return a.vd == b.vd && a.bytes == b.bytes && a.digest == b.digest &&
	       a.tail == b.tail;
}

/*
 * The slot's verdict, from at most NVM_READ_TRIES reads of it (#671; #665
 * decision 2 and round 4). OK stands on one read: its CRC-32 covers every
 * byte, the sequence included. Any other verdict, BLANK included, stands
 * only when two reads return the same bytes. A read that went wrong looks
 * like a refusal or a blank slot, and taking it for one would let the next
 * commit restart the sequence below a container a later clean boot prefers.
 * Two reads whose bytes differ are a media fault, and the slot is read
 * again. A slot with no standing verdict is UNREAD: VD_LEN (rule 4, it did
 * not deliver its bytes), no sequence, and the writer is held.
 */
static struct nvm_read nvm_judge_slot(uint32_t slot)
{
	struct nvm_read first = {VD_LEN, 0u, 0u, 0u, 0u};
	struct nvm_read second = first;
	struct nvm_read rd;
	unsigned int n;

	for (n = 0; n < NVM_READ_TRIES; ++n) {
		rd = nvm_read_slot(slot);
		if (rd.vd == VD_OK || (n >= 1u && nvm_reads_agree(first, rd)) ||
		    (n >= 2u && nvm_reads_agree(second, rd)))
			return rd;
		if (n == 0u) {
			first = rd;
		} else {
			/* other bytes than every earlier read */
			nvm_read_faults++;
			second = rd;
		}
	}
	nvm_unread |= (slot == NVM_SLOT_A) ? 1u : 2u;
	rd.vd = VD_LEN;
	rd.seq = 0u;
	return rd;
}

/*
 * The picked slot into the stage again, judged again with its CRC, under the
 * sequence it was picked by (#671): what is loaded and published is what was
 * proven. A re-stage that is refused or names another sequence is a media
 * fault and is tried again, NVM_READ_TRIES in all. 1 when one passes.
 */
static int nvm_restage(uint32_t slot, uint32_t seq)
{
	struct nvm_read rd;
	unsigned int n;

	for (n = 0; n < NVM_READ_TRIES; ++n) {
		rd = nvm_read_slot(slot);
		if (rd.vd == VD_OK && rd.seq == seq)
			return 1;
		nvm_read_faults++;
	}
	return 0;
}

/* The ten little-endian header words of section 6.1, word 2 (the sequence)
 * excepted: a table rather than a switch, so no jump table is emitted and
 * the firmware transfers control through no register. */
static const uint32_t nvm_hdr_const[10] = {
	KLJ2_MAGIC, KLJ2_FMT_VER, 0, NVM_N_REC, NVM_IMG_LEN,
	MILAN_ENTITY_ID_LO, MILAN_ENTITY_ID_HI, MILAN_MODEL_ID_LO,
	MILAN_MODEL_ID_HI, MILAN_NVM_REC_LAYOUT,
};

static uint32_t nvm_hdr_word(unsigned int k, uint32_t seq)
{
	return (k == 2u) ? seq : nvm_hdr_const[k % 10u];
}

/* The header, for sequence `seq`, into the private stage. */
static void nvm_write_header(uint32_t seq)
{
	unsigned int i;

	for (i = 0; i < KLJ2_HDR; ++i)
		NVM_STG[i] = (uint8_t)(nvm_hdr_word(i >> 2, seq) >> (8u * (i & 3u)));
}

/* The trailer: CRC-32 over every preceding byte of the private stage. */
static void nvm_seal(void)
{
	uint32_t crc = nvm_crc32(NVM_STG, NVM_IMG_LEN - KLJ2_TRAILER);
	unsigned int i;

	for (i = 0; i < KLJ2_TRAILER; ++i)
		NVM_STG[NVM_IMG_LEN - KLJ2_TRAILER + i] = (uint8_t)(crc >> (8u * i));
}

/* Blank media behind a validated image: every record erased, the section
 * 6.1 alignment pad zero, sequence 0, into the stage. Two plain loops rather
 * than one with a conditional value, so the census can bound each store by
 * its loop. */
static void nvm_stage_blank_image(void)
{
	unsigned int i;

	for (i = 0; i < NVM_IMG_LEN; ++i)
		NVM_STG[i] = NVM_ERASED;
	for (i = 0; i < NVM_PAD_LEN; ++i)
		NVM_STG[KLJ2_HDR + NVM_AREA_RAW + i] = 0u;
	nvm_write_header(0);
	nvm_seal();
}

static void nvm_csr_write(unsigned int word, uint32_t value)
{
	milan_write(MILAN_PP_NVM_SEL, word);
	milan_write(MILAN_PP_NVM_DATA, value);
}

/*
 * The control tuple of section 8.2, in two steps. The RE-BASE: where the
 * record area is, how long it is, the per-port channel-map tables (framed
 * length and running prefix inside the group, direction distinct). Each of
 * these writes makes every record read open and arms the backend's load flag,
 * so it comes BEFORE the window load (snapshot-ownership section 5.3).
 */
static void nvm_rebase_backend(void)
{
	unsigned int dir;

	nvm_csr_write(NVM_W_IMG_BASE, MILAN_NVM_LIVE_BASE + KLJ2_HDR);
	nvm_csr_write(NVM_W_IMG_LEN, NVM_AREA_LEN);
	for (dir = 0; dir < 2; ++dir) {
		unsigned int n = dir ? MILAN_NVM_N_SPORT_OUT : MILAN_NVM_N_SPORT_IN;
		unsigned int word = dir ? NVM_W_MAP_OUT : NVM_W_MAP_IN;
		unsigned int prefix = 0;
		unsigned int k;

		for (k = 0; k < n && k < 16u; ++k) {
			unsigned int entries = dir ? nvm_mapout_entries[k] :
						nvm_mapin_entries[k];
			unsigned int flen = REC_HDR + NVM_MAP_ENTRY * entries;

			nvm_csr_write(word | k, (flen << 16) | prefix);
			prefix += flen;
		}
	}
}

/* The PUBLISH: the sequence and the verdict with the validity bit. Validity
 * is asserted only here, after nvm_validate and after the backend accepted
 * the load. */
static void nvm_publish(unsigned int verdict)
{
	nvm_csr_write(NVM_W_SEQ, nvm_seq);
	nvm_csr_write(NVM_W_STAT, NVM_STAT_VALID | (verdict & 0xfu));
}

/* The generated accessors are also declared for reduced-header validation
 * builds. Product csr.h supplies their static inline definitions first. */
void milan_mac_phy_mdio_w_write(uint32_t value);
uint32_t milan_mac_phy_mdio_r_read(void);
void milan_mac_link_status_write(uint32_t value);

/* Half the 250 ms service allowance schedules PHY work; the other half
 * accommodates a pending duty and the bounded Clause-22 transactions. */
#define PHY_POLL_NS (NVM_HEARTBEAT_NS / 2u)
#define PHY_MDC 1u
#define PHY_OE  2u
#define PHY_OUT 4u
#define PHY_BMSR_LINK 4u
#define PHY_BMSR_AN_DONE 0x20u
#define PHY_BMSR_EXTENDED 0x100u
#define PHY_BMCR_AN_ENABLE 0x1000u
#define PHY_BMCR_RESET 0x8000u
#define PHY_BMCR_ISOLATE 0x0400u
#define PHY_BMCR_AN_RESTART 0x0200u
/* IEEE 802.3-2022 Table 28B-1: register 4 bits 5 to 9 advertise 10BASE-T,
 * 10BASE-T full duplex, 100BASE-TX, 100BASE-TX full duplex and 100BASE-T4.
 * Bit 14 is reserved and written as zero (Table 28-2). */
#define PHY_ANAR_BELOW_GIGABIT 0x03e0u
#define PHY_ANAR_RESERVED 0x4000u
/* Table 28B-1: register 4 bit 8, 100BASE-TX full duplex. */
#define PHY_ANAR_100_FULL 0x0100u
/* Table 40-3: register 9 keeps its MASTER-SLAVE bits 12 to 10, advertises
 * 1000BASE-T full duplex in bit 9, and leaves half duplex (bit 8), the test
 * mode (bits 15 to 13) and the reserved bits 7 to 0 at zero. */
#define PHY_GBCR_MASTER_SLAVE 0x1c00u
#define PHY_GBCR_1000_FULL 0x0200u
/* 22.2.4.4.3: register 15 bit 13, the PHY's 1000BASE-T full duplex ability. */
#define PHY_ESTATUS_1000_FULL 0x2000u
/* THE RESOLUTION's PHY families, by PHYID1 (22.2.4.3.1): the RTL8211E's
 * PHYSR (register 17) holds the speed in bits 15:14 (2 1000, 1 100 Mb/s),
 * full duplex in 13, speed and duplex resolved in 11 and the link in 10; the
 * DP83848's PHYSTS (register 16) the link in bit 0, 10 Mb/s in 1 and full
 * duplex in 2. */
#define PHY_ID1_REALTEK 0x001c
#define PHY_ID1_TI 0x2000
#define PHY_RTL_PHYSR 17u
#define PHY_RTL_RESOLVED_FULL 0x2c00u
#define PHY_TI_PHYSTS 16u
#define PHY_TI_100_FULL 5u

/* The fabric passed its identity check and was configured: nvm_boot() sets
 * this first, so the PHY link is published on every boot path from there,
 * persistence disabled included (#70). After a CSR identity mismatch
 * nothing touches the MDIO pins. */
static int phy_live;

#ifdef CSR_MILAN_MAC_PHY_MDIO_W_ADDR
static unsigned int phy_address;
static int phy_found;
static int phy_id1;
static int phy_advertised;
static uint32_t phy_published;
static uint64_t phy_last_poll;

/* At least 32 CPU delay cycles per half-period, even at 100 MHz.
 * IEEE 802.3 22.3.4: the PHY advances its output after each rising edge.
 * Sample with MDC low before that edge, as LiteX libliteeth/mdio.c does.
 * Inlined into both frame loops: the cacheless core refetches over the bus
 * after every taken branch, so a call and return per bit doubled the cost of
 * each transaction and of the 250 ms PHY publication charge (#840). */
static inline __attribute__((always_inline))
unsigned int phy_mdio_bit(unsigned int drive, unsigned int bit)
{
	uint32_t pins = (drive ? PHY_OE : 0u) | (bit ? PHY_OUT : 0u);
	unsigned int value;

	milan_mac_phy_mdio_w_write(pins);
	cdelay(32);
	value = milan_mac_phy_mdio_r_read() & 1u;
	milan_mac_phy_mdio_w_write(pins | PHY_MDC);
	cdelay(32);
	milan_mac_phy_mdio_w_write(pins);
	return value;
}

/* An absent turnaround acknowledgement is an error, never link-up. */
static int phy_mdio_read(unsigned int reg)
{
	uint32_t command = (6u << 10) | (phy_address << 5) | reg;
	unsigned int i;
	unsigned int ack;
	unsigned int value = 0;

	for (i = 0; i < 32u; ++i)
		phy_mdio_bit(1, 1);
	for (i = 0; i < 14u; ++i)
		phy_mdio_bit(1, (command >> (13u - i)) & 1u);
	phy_mdio_bit(0, 0);
	ack = phy_mdio_bit(0, 0);
	for (i = 0; i < 16u; ++i)
		value = (value << 1) | phy_mdio_bit(0, 0);
	milan_mac_phy_mdio_w_write(0);
	return ack ? -1 : (int)value;
}

/* IEEE 802.3 22.2.4.5: ST 01, OP 01, the PHY and register addresses, TA 10
 * and the data, every bit driven by the station. A write has no reply. */
static void phy_mdio_write(unsigned int reg, unsigned int value)
{
	uint32_t frame = (5u << 28) | (phy_address << 23) | (reg << 18) |
			 (2u << 16) | (value & 0xffffu);
	unsigned int i;

	for (i = 0; i < 32u; ++i)
		phy_mdio_bit(1, 1);
	for (i = 0; i < 32u; ++i)
		phy_mdio_bit(1, (frame >> (31u - i)) & 1u);
	milan_mac_phy_mdio_w_write(0);
}

/* THE ADVERTISEMENT's read-back (#1135): register `reg` holds `want` in the
 * bits `mask` names, or the write is logged as not verified. Logged alone:
 * the link the poll publishes is THE RESOLUTION's, never what was written. */
static void phy_verify(unsigned int reg, unsigned int mask, unsigned int want)
{
	const int value = phy_mdio_read(reg);

	if (value < 0 || ((unsigned int)value & mask) != want)
		printf("Milan PHY: register %u reads 0x%04x, not its advertisement 0x%04x in 0x%04x\n", reg,
		       (unsigned int)value & 0xffffu, want, mask);
}

/* THE RATE FLOOR (#1135): no AVB below 100 Mb/s
 * (docs/limitations/LINK_RATE_FLOOR.md). The 10/100 PHY of an MII build,
 * the Arty's, whose MAC runs at 10 and 100 Mb/s, advertises 100BASE-TX full
 * duplex alone in register 4 (Table 28B-1), the pause bits and selector as
 * read, then restarts auto-negotiation as the gigabit init does
 * (28.2.4.1.3); register 9 is not its own. Returns 0, so the next poll
 * retries, when a read is not acknowledged. */
static int phy_advertise_100_full_only(void)
{
	const int advertisement = phy_mdio_read(4);
	const int control = phy_mdio_read(0);

	if (advertisement < 0 || control < 0)
		return 0;
	phy_mdio_write(4, ((unsigned int)advertisement & ~(PHY_ANAR_BELOW_GIGABIT | PHY_ANAR_RESERVED)) |
		       PHY_ANAR_100_FULL);
	phy_mdio_write(0, ((unsigned int)control & ~(PHY_BMCR_RESET | PHY_BMCR_ISOLATE)) | PHY_BMCR_AN_ENABLE |
		       PHY_BMCR_AN_RESTART);
	phy_verify(4, PHY_ANAR_BELOW_GIGABIT, PHY_ANAR_100_FULL);
	return 1;
}

/* The PHY init (#840). The MAC runs at 1 Gb/s only, so the PHY advertises
 * 1000BASE-T full duplex alone (IEEE 802.3-2022 28.2.4.1.3, Table 40-3)
 * and then restarts auto-negotiation (22.2.4.1.7), as 28.2.4.1.3 asks
 * after a change. A partner without 1000BASE-T then gets no link, published
 * as down, rather than a 100 Mb/s link on which the MAC stays silent.
 * A PHY without 1000BASE-T full duplex ability (22.2.4.2.16, 22.2.4.4.3) is
 * the 10/100 PHY of an MII build: THE RATE FLOOR's init above. `bmsr` is the
 * poll's own status read, so a latched link loss (22.2.4.2.13) stays the
 * poll's to publish. Returns 0, so the next poll retries, when a read is not
 * acknowledged. */
static int phy_advertise_gigabit_only(unsigned int bmsr)
{
	int extended;
	int advertisement;
	int gigabit;
	int control;

	if (!(bmsr & PHY_BMSR_EXTENDED))
		return phy_advertise_100_full_only();
	extended = phy_mdio_read(15);
	if (extended < 0)
		return 0;
	if (!(extended & PHY_ESTATUS_1000_FULL))
		return phy_advertise_100_full_only();
	advertisement = phy_mdio_read(4);
	gigabit = phy_mdio_read(9);
	control = phy_mdio_read(0);
	if (advertisement < 0 || gigabit < 0 || control < 0)
		return 0;
	phy_mdio_write(9, ((unsigned int)gigabit & PHY_GBCR_MASTER_SLAVE) |
		       PHY_GBCR_1000_FULL);
	phy_mdio_write(4, (unsigned int)advertisement &
		       ~(PHY_ANAR_BELOW_GIGABIT | PHY_ANAR_RESERVED));
	phy_mdio_write(0, ((unsigned int)control | PHY_BMCR_AN_ENABLE |
			   PHY_BMCR_AN_RESTART) &
		       ~(PHY_BMCR_RESET | PHY_BMCR_ISOLATE));
	phy_verify(9, PHY_GBCR_1000_FULL | 0x0100u, PHY_GBCR_1000_FULL);
	phy_verify(4, PHY_ANAR_BELOW_GIGABIT, 0u);
	return 1;
}

/* THE RESOLUTION (#1135): the link the PHY itself resolved, read from its
 * vendor status register on every poll, by the PHYID1 the probe read:
 * 1000BASE-T or 100BASE-TX full duplex is its word (13, 11); any other
 * resolution, an unacknowledged read or another PHY family is link down. */
static uint32_t phy_vendor_resolved(void)
{
	int status;

	if (phy_id1 == PHY_ID1_REALTEK) {
		status = phy_mdio_read(PHY_RTL_PHYSR);
		if (status < 0 || ((unsigned int)status & PHY_RTL_RESOLVED_FULL) != PHY_RTL_RESOLVED_FULL)
			return 0;
		return ((unsigned int)status >> 14) == 2u ? 13u : ((unsigned int)status >> 14) == 1u ? 11u : 0u;
	}
	if (phy_id1 == PHY_ID1_TI) {
		status = phy_mdio_read(PHY_TI_PHYSTS);
		return status >= 0 && ((unsigned int)status & 7u) == PHY_TI_100_FULL ? 11u : 0u;
	}
	return 0;
}

/* The word published (#1135): THE RESOLUTION's, on a link whose negotiation
 * is complete, checked against the PHY's capability as this poll reads it.
 * A PHY with 1000BASE-T full duplex ability (22.2.4.2.16, 22.2.4.4.3) is the
 * gigabit build's, whose MAC runs at 1 Gb/s only: 1000BASE-T full duplex is
 * its one word. Any other PHY is the 10/100 PHY of an MII build: 100BASE-TX
 * full duplex is its one word. A forced mode, an incomplete negotiation, an
 * unacknowledged read and any other resolution stay down (THE FULL DUPLEX
 * RULE, THE RATE FLOOR). The pages are never read here: what was advertised,
 * and whether its write or restart took, does not decide the link. */
static uint32_t phy_resolved_status(unsigned int bmsr)
{
	const int control = phy_mdio_read(0);
	int extended = 0;
	uint32_t able;

	if (control < 0 || !(control & PHY_BMCR_AN_ENABLE) || !(bmsr & PHY_BMSR_AN_DONE))
		return 0;
	if (bmsr & PHY_BMSR_EXTENDED) {
		extended = phy_mdio_read(15);
		if (extended < 0)
			return 0;
	}
	able = (extended & PHY_ESTATUS_1000_FULL) ? 13u : 11u;
	return phy_vendor_resolved() == able ? able : 0u;
}

static void phy_link_tick(uint64_t now)
{
	int bmsr;
	uint32_t status = 0;

	if (phy_last_poll && now >= phy_last_poll &&
	    now - phy_last_poll < PHY_POLL_NS)
		return;
	phy_last_poll = now;
	if (!phy_found) {
		int id = phy_mdio_read(2);

		/* Probe one address per opportunity, with no blocking scan. */
		if (id <= 0 || id == 0xffff) {
			phy_address = (phy_address + 1u) & 31u;
			phy_last_poll = 0;
			milan_mac_link_status_write(0);
			return;
		}
		phy_found = 1;
		phy_id1 = id;
	}
	bmsr = phy_mdio_read(1);
	if (!phy_advertised && bmsr >= 0)
		phy_advertised = phy_advertise_gigabit_only((unsigned int)bmsr);
	/* Preserve a latched loss, then resolve current state in this poll.
	 * The second MDIO read separates the publications across the CDC. */
	if (bmsr >= 0 && !(bmsr & PHY_BMSR_LINK) && (phy_published & 1u)) {
		milan_mac_link_status_write(0);
		phy_published = 0;
	}
	if (bmsr >= 0 && !(phy_published & 1u))
		bmsr = phy_mdio_read(1);
	if (bmsr >= 0 && bmsr != 0xffff && (bmsr & PHY_BMSR_LINK))
		status = phy_resolved_status((unsigned int)bmsr);
	milan_mac_link_status_write(status);
	phy_published = status;
}
#else
static void phy_link_tick(uint64_t now)
{
	(void)now;
}
#endif

/* Re-arm T-NVM-WRITER-ALIVE at most every NVM_HEARTBEAT_NS; the first
 * call answers at once, so the restore walk runs behind a live writer.
 * The PHY poll rides on the same opportunities but is not the writer's:
 * with no writer admitted it still runs on every path that reached
 * nvm_boot() (#70), and nothing else does. */
static void nvm_heartbeat_tick(void)
{
	uint64_t now;

	if (!nvm_started) {
		if (phy_live)
			phy_link_tick(gettime_ns());
		return;
	}
	now = gettime_ns();

	phy_link_tick(now);
	/* a retired writer answers no more: nvm_backed must fall */
	if (nvm_retired)
		return;
	if (nvm_hb_last == 0 || now < nvm_hb_last ||
	    now - nvm_hb_last >= NVM_HEARTBEAT_NS) {
		milan_write(MILAN_PP_NVM_STAT, NVM_STROBE_HB);
		nvm_hb_last = now;
	}
}

/* The product BIOS calls this before every line, including built-ins,
 * unknown commands and empty lines. Do not start an idle auto-commit here. */
void command_dispatch_hook(void)
{
	nvm_heartbeat_tick();
}

/* ---- the LiteSPI command master, one byte at a time, 1x mode ---------- */
static void nvm_spi_open(void)
{
	while (spiflash_master_status_read() &
	       (1u << CSR_SPIFLASH_MASTER_STATUS_RX_READY_OFFSET))
		spiflash_master_rxtx_read();
	spiflash_master_phyconfig_write(
		(8u << CSR_SPIFLASH_MASTER_PHYCONFIG_LEN_OFFSET) |
		(1u << CSR_SPIFLASH_MASTER_PHYCONFIG_WIDTH_OFFSET) |
		(1u << CSR_SPIFLASH_MASTER_PHYCONFIG_MASK_OFFSET));
	spiflash_master_cs_write(1);
}

static uint8_t nvm_spi_xfer(uint8_t out)
{
	while (!(spiflash_master_status_read() &
		 (1u << CSR_SPIFLASH_MASTER_STATUS_TX_READY_OFFSET)))
		;
	spiflash_master_rxtx_write(out);
	while (!(spiflash_master_status_read() &
		 (1u << CSR_SPIFLASH_MASTER_STATUS_RX_READY_OFFSET)))
		;
	return (uint8_t)spiflash_master_rxtx_read();
}

static void nvm_spi_close(void)
{
	spiflash_master_cs_write(0);
}

static uint8_t nvm_flash_status(void)
{
	uint8_t status;

	nvm_spi_open();
	nvm_spi_xfer(NVM_CMD_RDSR);
	nvm_spi_xfer(0);
	nvm_spi_xfer(0);
	status = nvm_spi_xfer(0);
	nvm_spi_close();
	return status;
}

static void nvm_flash_write_enable(void)
{
	nvm_spi_open();
	nvm_spi_xfer(NVM_CMD_WREN);
	nvm_spi_close();
}

/* Opens a command with a 24-bit address; the caller continues or closes. */
static void nvm_flash_command(uint8_t cmd, uint32_t addr)
{
	nvm_spi_open();
	nvm_spi_xfer(cmd);
	nvm_spi_xfer((uint8_t)(addr >> 16));
	nvm_spi_xfer((uint8_t)(addr >> 8));
	nvm_spi_xfer((uint8_t)addr);
}

/*
 * Poll write-in-progress until the device is ready or `timeout_ns` passes.
 * The heartbeat is serviced from this loop, which is what lets the liveness
 * deadline stay shorter than an erase (section 9.4). The clock is the PHC,
 * so a time step during the wait can end it early as a transaction failure;
 * the commit is then retried after the bracket lapses, nothing is lost.
 */
static int nvm_flash_wait(uint64_t timeout_ns)
{
	uint64_t start = gettime_ns();

	for (;;) {
		if (!(nvm_flash_status() & NVM_SR_WIP))
			return 1;
		nvm_heartbeat_tick();
		if (gettime_ns() - start > timeout_ns)
			return 0;
	}
}

static int nvm_slot_erase(uint32_t slot)
{
	const volatile uint8_t *back = nvm_slot(slot);
	unsigned int i;

	nvm_flash_write_enable();
	nvm_flash_command(NVM_CMD_SE, slot);
	nvm_spi_close();
	if (!nvm_flash_wait(NVM_ERASE_TIMEOUT_NS))
		return 0;
	for (i = 0; i < NVM_IMG_LEN; ++i)
		if (back[i] != NVM_ERASED)
			return 0;
	return 1;
}

static int nvm_slot_program(uint32_t slot)
{
	unsigned int off;

	for (off = 0; off < NVM_IMG_LEN; off += NVM_FLASH_PAGE) {
		unsigned int n = NVM_IMG_LEN - off;
		unsigned int i;

		if (n > NVM_FLASH_PAGE)
			n = NVM_FLASH_PAGE;
		nvm_flash_write_enable();
		nvm_flash_command(NVM_CMD_PP, slot + off);
		for (i = 0; i < n; ++i)
			nvm_spi_xfer(NVM_STG[off + i]);
		nvm_spi_close();
		if (!nvm_flash_wait(NVM_PROGRAM_TIMEOUT_NS))
			return 0;
		nvm_heartbeat_tick();
	}
	return 1;
}

static int nvm_slot_matches(uint32_t slot)
{
	const volatile uint8_t *back = nvm_slot(slot);
	unsigned int i;

	for (i = 0; i < NVM_IMG_LEN; ++i)
		if (back[i] != NVM_STG[i])
			return 0;
	return 1;
}

static char nvm_slot_letter(uint32_t slot)
{
	if (slot == NVM_SLOT_A)
		return 'A';
	return (slot == NVM_SLOT_B) ? 'B' : '-';
}

/*
 * End a capture whose write failed. The open capture is what keeps a REBOOT
 * from reloading the FPGA out of the flash (REBOOT_RESET.md section 4), so
 * while the flash still works on an erase or a program that ran out of time
 * the RELEASE stays due, and nvm_service() asks again.
 */
static void nvm_release(void)
{
	nvm_release_due = (nvm_flash_status() & NVM_SR_WIP) != 0;
	if (!nvm_release_due)
		milan_write(MILAN_PP_NVM_STAT, NVM_STROBE_RELEASE);
}

static uint32_t nvm_word_read(unsigned int word)
{
	milan_write(MILAN_PP_NVM_SEL, word);
	return milan_read(MILAN_PP_NVM_DATA);
}

/* The stage starts every capture as the last VERIFIED container: the
 * authoritative slot, or the blank image when no slot was ever accepted. A
 * record the backend reports open keeps exactly these bytes. */
static void nvm_prefill_stage(void)
{
	unsigned int i;

	if (nvm_auth_slot == NVM_SLOT_NONE) {
		nvm_stage_blank_image();
		return;
	}
	for (i = 0; i < NVM_IMG_LEN; ++i)
		NVM_STG[i] = nvm_slot(nvm_auth_slot)[i];
}

/*
 * The capture (snapshot-ownership sections 4 and 7 step 3). Everything
 * between the arm and the attest runs under the backend's grant hold: a WRITE
 * or ERASE the producer requests now is deferred, never refused. Only records
 * the backend reports as completed are copied; an open record keeps its last
 * verified bytes. The attestation is the backend's, latched in hardware: it
 * is false if any mutating operation was granted after the arm, which can
 * only happen once the hold lapsed, and a copy it does not attest never
 * reaches flash.
 */
static struct nvm_cap nvm_capture(void)
{
	struct nvm_cap cap = {0u, 0};
	uint32_t own[NVM_OWN_WORDS];
	uint32_t stat;
	unsigned int i;
	unsigned int next;
	unsigned int off = 0;
	int copy;
	struct nvm_rec rec;

	nvm_prefill_stage();
	milan_write(MILAN_PP_NVM_STAT, NVM_STROBE_ARM);
	stat = milan_read(MILAN_PP_NVM_STAT);
	if (!(stat & NVM_RD_CAP_OPEN) || (stat & NVM_RD_ARM_REF)) {
		/* not armed, or a capture an unfinished attempt left open:
		 * close it, so the next service call arms afresh */
		milan_write(MILAN_PP_NVM_STAT, NVM_STROBE_RELEASE);
		return cap;
	}
	/* The result is RETURNED, never written through a pointer: the
	 * builder gate's compiled census places a store by computing its
	 * address, and a store through an out-parameter is one it refuses
	 * rather than omits. It carries the identity BESIDE a separate
	 * success word, because the backend's identity is a plain wrapping
	 * counter (section 5.4) and one capture in every 2**CAP_ID_W_P
	 * therefore has the identity 0: "no capture" cannot be spelled in
	 * the identity's own value domain without reading that capture --
	 * attested, and holding real work -- as a refusal. */
	/* THE WHOLE OWNERSHIP VECTOR, read BEFORE the copy and not during it
	 * (section 7 step 3.3): the vector is exact between the arm and the
	 * attestation, and sampling it per record instead would read a bit the
	 * hold's lapse had already moved -- a capture that quietly skipped a
	 * record it had been told to copy, rather than one the attestation
	 * refuses. UNROLLED with literal indices because the builder gate's
	 * compiled census places a store by computing its address, and a store
	 * into an array at a variable index is one it refuses rather than
	 * places. Eight words is the record-id space (256 ids, 32 bits each)
	 * and not a shape, and the typedef above refuses any other count.
	 *
	 * The comment sits HERE, above a statement that is not one of the
	 * pinned stores, because that gate takes a statement back to the last
	 * ';', '{' or '}' and would otherwise read this text as part of the
	 * first store's spelling. */
	cap.id = nvm_word_read(NVM_W_CAPID);
	own[0] = nvm_word_read(NVM_W_OWN0 + 0u);
	own[1] = nvm_word_read(NVM_W_OWN0 + 1u);
	own[2] = nvm_word_read(NVM_W_OWN0 + 2u);
	own[3] = nvm_word_read(NVM_W_OWN0 + 3u);
	own[4] = nvm_word_read(NVM_W_OWN0 + 4u);
	own[5] = nvm_word_read(NVM_W_OWN0 + 5u);
	own[6] = nvm_word_read(NVM_W_OWN0 + 6u);
	own[7] = nvm_word_read(NVM_W_OWN0 + 7u);
	/* The copy, record by record, with the STORE ITSELF guarded by the
	 * generated constant NVM_AREA_RAW. That guard is what the builder
	 * gate's compiled census reads: it places a store by the branch that
	 * dominates it, so the index is a bounded range inside the stage and
	 * not a running offset it would have to refuse. The guard is not
	 * decoration either -- nvm_rec_after() walks the live window, and a
	 * record area that disagreed with the generated length would otherwise
	 * write past the stage.
	 *
	 * BRACED on purpose: the gate's pinned-store rule takes a statement
	 * back to the last ';', '{' or '}', so a store behind a brace-less
	 * `if` reads as part of the condition and the rule never sees it.
	 * Every store in this file is to be visible to it. */
	rec = nvm_rec_after(-1);
	while (rec.ok) {
		copy = !((own[rec.id >> 5] >> (rec.id & 31u)) & 1u);
		next = off + REC_HDR + rec.plen;
		if (copy) {
			for (i = off; i < NVM_AREA_RAW;) {
				if (i >= next) {
					break;
				}
				/* Both windows and the header are word aligned. Never
				 * cross a record edge: its neighbour may be open. */
				if ((i & 3u) == 0 && next - i >= 4u &&
				    i <= NVM_AREA_RAW - 4u) {
					*(volatile nvm_word_t *)(MILAN_NVM_STAGE_BASE + KLJ2_HDR + i) =
						*(const volatile nvm_word_t *)(MILAN_NVM_LIVE_BASE + KLJ2_HDR + i);
					i += 4u;
				} else {
					if (i < NVM_AREA_RAW) {
						NVM_STG[KLJ2_HDR + i] = NVM_IMG[KLJ2_HDR + i];
					}
					++i;
				}
			}
		}
		off = next;
		rec = nvm_rec_after((int)rec.id);
	}
	/* the copy's loads complete before the attest strobe leaves */
	__asm__ volatile("fence rw, rw" ::: "memory");
	milan_write(MILAN_PP_NVM_STAT, NVM_STROBE_ATTEST);
	if (!(milan_read(MILAN_PP_NVM_STAT) & NVM_RD_CAP_ATTEST)) {
		milan_write(MILAN_PP_NVM_STAT, NVM_STROBE_RELEASE);
		return cap;
	}
	cap.ok = 1;
	return cap;
}

/*
 * The A/B promotion of section 7, over an ATTESTED capture: seal the private
 * stage under the next sequence, then erase, program and read back the slot
 * that is NOT authoritative. The slot can only ever hold attested content, so
 * it is promoted as soon as it verifies, whatever the acknowledgement is told
 * afterwards; the acknowledgement quotes the capture identity and retires
 * only the work that capture holds. A transaction failure publishes its
 * verdict, which revokes nvm_backed in the backend (section 9.2), and
 * releases the capture, which hands its work back to the dirty state.
 */
static int nvm_commit(const char *why)
{
	uint32_t next = nvm_seq + 1u;
	uint32_t target = (nvm_auth_slot == NVM_SLOT_A) ? NVM_SLOT_B : NVM_SLOT_A;
	struct nvm_cap cap;
	unsigned int vd;

	if (nvm_release_due) {
		printf("Milan NVM: commit (%s) deferred, the flash is still busy.\n",
		       why);
		return 0;
	}
	nvm_in_commit = 1;
	cap = nvm_capture();
	if (!cap.ok) {
		printf("Milan NVM: commit (%s) deferred, the capture was not attested.\n",
		       why);
		nvm_captures_refused++;
		nvm_dirty_since = 0;
		nvm_in_commit = 0;
		return 0;
	}
	nvm_write_header(next);
	nvm_seal();
	vd = nvm_validate(NVM_STG);
	if (vd != VD_OK) {
		milan_write(MILAN_PP_NVM_STAT, NVM_STROBE_RELEASE);
		printf("Milan NVM: commit (%s) deferred, the attested capture reads %s.\n",
		       why, nvm_verdict_name[vd]);
		nvm_dirty_since = 0;
		nvm_in_commit = 0;
		return 0;
	}
	milan_write(MILAN_PP_NVM_STAT, NVM_STROBE_START);
	if (!nvm_slot_erase(target))
		vd = VD_ERASE;
	else if (!nvm_slot_program(target))
		vd = VD_PROGRAM;
	else if (nvm_validate(nvm_slot(target)) != VD_OK ||
		 nvm_seq_of(nvm_slot(target)) != next || !nvm_slot_matches(target))
		vd = VD_VERIFY;
	nvm_last_verdict = vd;
	nvm_dirty_since = 0;
	nvm_in_commit = 0;
	if (vd != VD_OK) {
		nvm_csr_write(NVM_W_STAT, NVM_STAT_VALID | vd);
		nvm_release();
		nvm_commits_failed++;
		printf("Milan NVM: commit (%s) seq %lu to slot %c FAILED: %s; %s, not acknowledged.\n",
		       why, (unsigned long)next, nvm_slot_letter(target),
		       nvm_verdict_name[vd],
		       nvm_release_due ? "the flash is still busy" : "released");
		return 0;
	}
	nvm_seq = next;
	nvm_auth_slot = target;
	nvm_csr_write(NVM_W_SEQ, next);
	nvm_csr_write(NVM_W_STAT, NVM_STAT_VALID | VD_OK);
	milan_write(MILAN_PP_NVM_STAT, NVM_STROBE_ACK | (cap.id << 16));
	if (milan_read(MILAN_PP_NVM_STAT) & NVM_RD_ACK_REF) {
		nvm_acks_refused++;
		printf("Milan NVM: commit (%s) seq %lu -> slot %c, %u B, verified; acknowledgement REFUSED, the captured work stays owned.\n",
		       why, (unsigned long)next, nvm_slot_letter(target),
		       (unsigned int)NVM_IMG_LEN);
		return 0;
	}
	nvm_commits_ok++;
	printf("Milan NVM: commit (%s) seq %lu -> slot %c, %u B, capture %lu acknowledged.\n",
	       why, (unsigned long)next, nvm_slot_letter(target),
	       (unsigned int)NVM_IMG_LEN, (unsigned long)cap.id);
	return 1;
}

/*
 * The console's idle hook: heartbeat, then commit once the backend has
 * reported committable work for the whole debounce window with no commit
 * bracket in flight. A record operation in flight does NOT block a commit:
 * its record is open and the capture keeps that record's last verified bytes,
 * so a wedged producer cannot stop every other record from being saved
 * (snapshot-ownership section 7 step 2).
 */
static void nvm_service(void)
{
	uint32_t stat;
	uint64_t now;

	nvm_heartbeat_tick();
	if (nvm_release_due)
		nvm_release();
	if (nvm_release_due || !nvm_ready || nvm_in_commit)
		return;
	stat = milan_read(MILAN_PP_NVM_STAT);
	if (!(stat & NVM_RD_DIRTY)) {
		nvm_dirty_since = 0;
		return;
	}
	if (stat & NVM_RD_COMMIT_BUSY)
		return;
	now = gettime_ns();
	if (nvm_dirty_since == 0 || now < nvm_dirty_since) {
		nvm_dirty_since = now;
		return;
	}
	if (now - nvm_dirty_since >= NVM_DEBOUNCE_NS)
		nvm_commit("dirty");
}

static uint32_t nvm_pick_slot(unsigned int vd_a, uint32_t seq_a,
			      unsigned int vd_b, uint32_t seq_b)
{
	if (vd_a == VD_OK && vd_b == VD_OK)
		return ((int32_t)(seq_a - seq_b) >= 0) ? NVM_SLOT_A : NVM_SLOT_B;
	if (vd_a == VD_OK)
		return NVM_SLOT_A;
	return (vd_b == VD_OK) ? NVM_SLOT_B : NVM_SLOT_NONE;
}

/* Wait, bounded, for the device face to go idle, heartbeating. A window load
 * repeated while an operation is still in flight would meet the same refusal
 * every time; one that is merely slow converges here (section 5.3). */
static void nvm_wait_dev_idle(void)
{
	uint64_t start = gettime_ns();

	while (milan_read(MILAN_PP_NVM_STAT) & NVM_RD_DEV_BUSY) {
		nvm_heartbeat_tick();
		if (gettime_ns() - start > NVM_RESTORE_TIMEOUT_NS) {
			printf("Milan NVM: the device face did not go idle before the repeated window load.\n");
			return;
		}
	}
}

/* The restore reached a terminal: COMPLETE or DEFAULTS (done), or CLOSED
 * (fail, never done). Waiting on done alone would spend the whole timeout on
 * a CLOSED restore, which never raises it. */
static int nvm_restore_ended(void)
{
	return (milan_read(MILAN_PP_STAT) &
		(MILAN_PP_STAT_RESTORE_DONE | MILAN_PP_STAT_RESTORE_CLOSED)) != 0;
}

/* Start the boot restore walk and wait for its terminal, heartbeating. The
 * wait is bounded and decides nothing: the fabric holds the entity enable
 * until the restore releases it, so at the timeout it reports exactly that
 * (docs/design/SAVED_STATE_MATERIALIZATION.md section 5.3, change 3). */
static void nvm_restore_walk(void)
{
	uint64_t start = gettime_ns();

	/* PP_CTRL[1] only: the entity enable, bit 0, is the choke point's. */
	milan_write(MILAN_PP_CTRL, milan_read(MILAN_PP_CTRL) | 0x2u);
	while (!nvm_restore_ended()) {
		nvm_heartbeat_tick();
		if (gettime_ns() - start > NVM_RESTORE_TIMEOUT_NS) {
			printf("Milan NVM: the restore walk has not reached its terminal; the fabric holds the entity enable until it does.\n");
			break;
		}
	}
	milan_write(MILAN_PP_CTRL, milan_read(MILAN_PP_CTRL) & ~0x2u);
}

/* The live window becomes the chosen slot as it was proven, the bytes
 * nvm_restage() left in the stage, or the blank image when no slot was
 * accepted. Never a fresh read of the slot: what is loaded is what was
 * judged (#671). */
static void nvm_fill_window(uint32_t chosen)
{
	unsigned int i;

	if (chosen == NVM_SLOT_NONE)
		nvm_stage_blank_image();
	for (i = 0; i < NVM_IMG_LEN; ++i)
		NVM_IMG[i] = NVM_STG[i];
}

/*
 * One window load (section 5.3): re-base, load, RELOAD, in that order, and
 * the backend's answer. The backend accepts the RELOAD only if no mutating
 * operation was granted after the re-base and none was in flight at it, so
 * nothing but this load wrote the window in between; it refuses it, and
 * changes nothing, otherwise. Returns 1 when accepted.
 */
static int nvm_load_window(uint32_t chosen)
{
	nvm_rebase_backend();
	nvm_fill_window(chosen);
	/* the load's stores complete before the RELOAD strobe leaves */
	__asm__ volatile("fence rw, rw" ::: "memory");
	milan_write(MILAN_PP_NVM_STAT, NVM_STROBE_RELOAD);
	return !(milan_read(MILAN_PP_NVM_STAT) & NVM_RD_RELOAD_REF);
}

/* Each UNREAD slot and why, for the console: no standing verdict in its
 * judgement's reads, or judged and then not read back as judged in its
 * re-stage's. */
static void nvm_print_unread(void)
{
	unsigned int bit;

	for (bit = 1u; bit <= 2u; bit <<= 1) {
		if (nvm_unread & bit)
			printf("%sslot %c %s in %u reads", (bit == 2u && (nvm_unread & 1u)) ? " and " : "",
			       (bit == 1u) ? 'A' : 'B', (nvm_unstaged & bit) ?
			       "did not read back as it was judged" : "gave no standing verdict",
			       NVM_READ_TRIES);
	}
}

/*
 * The writer goes live, unless a slot is UNREAD (#671, #665 decision 2): its
 * authority is unknown, it may hold a newer container than any slot that was
 * read, and a commit could restart the sequence below one a later clean boot
 * prefers. Then the writer is HELD until reset, as a retired writer is: it
 * captures, erases and writes nothing of its own (the operator's explicit
 * `milan_nvm wipe` still erases both slots), the console's commit is
 * refused, and it stops answering the liveness deadline, so nvm_backed never
 * claims the changes it will not keep. The next reset reads every slot again.
 */
static void nvm_go_live(void)
{
	if (!nvm_unread) {
		nvm_ready = 1;
		return;
	}
	nvm_retired = 1;
	nvm_held = 1;
	printf("Milan NVM: ");
	nvm_print_unread();
	printf("; its authority is unknown, so the writer is HELD until reset and nothing is persisted.\n");
}

/*
 * Boot: read both slots, offer the newer accepted one, or blank media
 * behind a validated all-erased image when neither is accepted; then the
 * restore walk, then the idle hook. Runs after the AEM image is in place and
 * before the entity is advertised, the order Milan 5.5.3.5.2 requires.
 *
 * The backend says which boot this is (section 7 step 1). Load pending (the
 * boot load may still be accepted) with no restore walk sequenced yet is a
 * cold boot: re-base, load, RELOAD, publish, restore walk. Load pending with
 * the walk ALREADY sequenced is neither: the window is live and unvalidated,
 * and this writer stays disabled rather than reload over a producer. Load NOT
 * pending is a WRITER RESTART WITHOUT A FABRIC RESET, split on the second bit
 * the backend publishes:
 *
 *   [3] 0 with [2] LOAD ACCEPTED 1: the backend has kept ownership since a
 *   window load it accepted, so the writer RE-ATTACHES: it never re-bases,
 *   loads or RELOADs (the backend would refuse the RELOAD anyway), releases
 *   whatever capture the previous run left open, which hands the captured
 *   work back, and publishes the sequence the media holds. A slot UNREAD in
 *   that re-derivation HOLDS it, as on a cold boot (#671).
 *
 *   [3] 0 with [2] 0: no window load was ever accepted in this boot, so
 *   nothing in it may be captured or committed (the backend arms no capture
 *   while [2] is 0, which is rule 9). The writer does NOT re-attach and does
 *   not validate a window no load vouches for: it stays retired until the
 *   next reset.
 */
static void nvm_boot(void)
{
	struct nvm_read rd_a;
	struct nvm_read rd_b;
	uint32_t seq_a;
	uint32_t seq_b;
	uint32_t chosen;
	uint32_t stat;
	unsigned int verdict;
	unsigned int tries = 0;
	int loaded = 0;
	int live = 0;			/* the window went live */

	/* Patch 0006 supplies this symbol; an older BIOS must fail to link. */
	bios_dispatch_hook_required();
	phy_live = 1;
	if (!nvm_shape_consistent()) {
		printf("Milan NVM: the record set does not match the generated shape; persistence disabled.\n");
		/* The console still services the PHY link on this path; the
		 * writer behind the hook is never admitted (nvm_started 0). */
		set_idle_hook(nvm_service);
		/* The restore walk still runs, blind, as it does after a refused
		 * window: the processor holds its ACMP listener and AECP from reset
		 * until the walk reaches its terminal, so a boot that never starts
		 * it leaves the entity deaf and uncontrollable. No image stands
		 * behind the device face, so the entity comes up on its defaults
		 * and the status says so (restore fail 1). */
		if (!nvm_restore_ended())
			nvm_restore_walk();
		return;
	}
	nvm_started = 1;
	rd_a = nvm_judge_slot(NVM_SLOT_A);
	rd_b = nvm_judge_slot(NVM_SLOT_B);
	nvm_verdict_a = rd_a.vd;
	nvm_verdict_b = rd_b.vd;
	seq_a = rd_a.seq;
	seq_b = rd_b.seq;
	chosen = nvm_pick_slot(nvm_verdict_a, seq_a, nvm_verdict_b, seq_b);
	/* section 7: offer the newer; a slot that does not read back as it was
	 * judged is UNREAD, and the other is offered */
	while (chosen != NVM_SLOT_NONE &&
	       !nvm_restage(chosen, (chosen == NVM_SLOT_A) ? seq_a : seq_b)) {
		nvm_unstaged |= (chosen == NVM_SLOT_A) ? 1u : 2u;
		nvm_unread |= (chosen == NVM_SLOT_A) ? 1u : 2u;
		if (chosen == NVM_SLOT_A) {
			nvm_verdict_a = VD_LEN;
			seq_a = 0;
		} else {
			nvm_verdict_b = VD_LEN;
			seq_b = 0;
		}
		chosen = nvm_pick_slot(nvm_verdict_a, seq_a, nvm_verdict_b, seq_b);
	}
	if (chosen != NVM_SLOT_NONE) {
		nvm_seq = (chosen == NVM_SLOT_A) ? seq_a : seq_b;
		verdict = VD_OK;
	} else {
		nvm_seq = 0;
		verdict = (nvm_verdict_a != VD_BLANK) ? nvm_verdict_a : nvm_verdict_b;
	}
	nvm_auth_slot = chosen;
	nvm_last_verdict = verdict;
	stat = milan_read(MILAN_PP_NVM_STAT);
	if ((stat >> 24) != NVM_CAP_TAG) {
		/* the runtime cross-check of the build-time refusal (section
		 * 14): a writer of contract 3 never acknowledges under an older
		 * rule; the window is still loaded and published for the walk */
		nvm_fill_window(chosen);
		nvm_rebase_backend();
		nvm_publish(verdict);
		printf("Milan NVM: the backend does not carry saved-state contract 3 (tag %02lx); the writer is disabled.\n",
		       (unsigned long)(stat >> 24));
	} else if (!(stat & NVM_RD_LOAD_PEND) && !(stat & NVM_RD_LOAD_ACC)) {
		/* the boot load is OVER and no load was ever accepted, so this
		 * boot may capture nothing. A re-attach could commit nothing; it
		 * would only publish a validity bit over a window no accepted
		 * load vouches for. The writer stays retired: it never commits
		 * and stops answering the liveness deadline. */
		nvm_retired = 1;
		printf("Milan NVM: no window load was accepted in this boot; the writer stays retired until the next reset.\n");
	} else if (!(stat & NVM_RD_LOAD_PEND)) {
		milan_write(MILAN_PP_NVM_STAT, NVM_STROBE_RELEASE);
		nvm_publish(verdict);
		nvm_go_live();
		printf("Milan NVM: writer restarted on a live backend; %s, the window is not reloaded.\n",
		       nvm_held ? "re-attached and HELD" : "re-attached");
	} else if (milan_read(MILAN_PP_STAT) & MILAN_PP_STAT_RESTORE_DONE) {
		/* the writer rule that goes with the backend's window-live term:
		 * load pending 1 with the restore walk ALREADY SEQUENCED is not a
		 * cold boot. The producer has been able to write the window since
		 * the fabric's reset and nothing would re-derive the entity's
		 * state from a load, so this writer never takes the cold-boot
		 * path over it: it stays disabled until the next reset. (The
		 * backend refuses that RELOAD anyway: the window went live at the
		 * walk's first read.) */
		nvm_retired = 1;
		printf("Milan NVM: the window went live without a validated load; the writer stays disabled until the next reset.\n");
	} else {
		while (!loaded && tries < NVM_LOAD_TRIES) {
			loaded = nvm_load_window(chosen);
			tries++;
			/* read [3] after a refusal. Load pending 0 without an
			 * accepted load is the window having GONE LIVE: no later
			 * RELOAD can be accepted, and a repeat would only re-base
			 * and refill a window the producer owns. Stop here. */
			if (!loaded && !(milan_read(MILAN_PP_NVM_STAT) & NVM_RD_LOAD_PEND)) {
				live = 1;
				break;
			}
			/* an operation that is merely SLOW must not spend every
			 * attempt in flight. Wait, bounded, for the device face
			 * to go idle before repeating. */
			if (!loaded && tries < NVM_LOAD_TRIES)
				nvm_wait_dev_idle();
		}
		if (loaded) {
			/* the window now holds a validated container: every
			 * record in it is a completed record, owned by the last
			 * verified state */
			nvm_publish(verdict);
			nvm_go_live();
			if (tries > 1)
				printf("Milan NVM: the backend refused %u window load(s); accepted at attempt %u.\n",
				       tries - 1u, tries);
		} else {
			/* this writer will never commit again, so it stops
			 * answering the liveness deadline and the fabric revokes
			 * nvm_backed. The restore walk below still runs, blind,
			 * and the entity comes up on defaults; the status says so
			 * (img_valid 0, restore fail 1, pending 1, backed 0). */
			nvm_retired = 1;
			if (live)
				printf("Milan NVM: the backend refused %u window load(s) and the window then went live; the writer is disabled until the next reset.\n",
				       tries);
			else
				printf("Milan NVM: the backend refused %u window loads; the window is not validated and the writer is disabled until the next reset.\n",
				       tries);
		}
	}
	/* a restore walk the fabric already ended since its reset is not run
	 * again: a re-attached writer finds the entity live */
	if (!nvm_restore_ended())
		nvm_restore_walk();
	stat = milan_read(MILAN_PP_STAT);
	printf("Milan NVM: slot A %s seq %lu, slot B %s seq %lu; offered %c seq %lu (%s), %u B at 0x%08x; walk done=%lu fail=%lu blank=%lu backed=%lu closed=%lu rolled_back=%lu cause=%lu/%lu; read faults=%u unread=%u.\n",
	       nvm_verdict_name[nvm_verdict_a], (unsigned long)seq_a,
	       nvm_verdict_name[nvm_verdict_b], (unsigned long)seq_b,
	       nvm_slot_letter(chosen), (unsigned long)nvm_seq,
	       nvm_verdict_name[verdict], (unsigned int)NVM_IMG_LEN,
	       (unsigned int)MILAN_NVM_LIVE_BASE,
	       (unsigned long)((stat >> 2) & 1u), (unsigned long)((stat >> 3) & 1u),
	       (unsigned long)((stat >> 7) & 1u), (unsigned long)((stat >> 6) & 1u),
	       (unsigned long)((stat >> 16) & 1u), (unsigned long)((stat >> 17) & 1u),
	       (unsigned long)((stat >> 18) & 7u), (unsigned long)((stat >> 21) & 3u),
	       nvm_read_faults, nvm_unread);
	set_idle_hook(nvm_service);
}

static void configure_fabric(void)
{
	/* Identity and MAC come from the same generated model as aem_desc.bin. */
	milan_write(MILAN_ADP_CTRL, milan_read(MILAN_ADP_CTRL) & ~1u);
	milan_write(MILAN_PP_CTRL, milan_read(MILAN_PP_CTRL) & ~1u);
	milan_write(MILAN_ADP_EID_LO, MILAN_ENTITY_ID_LO);
	milan_write(MILAN_ADP_EID_HI, MILAN_ENTITY_ID_HI);
	milan_write(MILAN_ADP_MID_LO, MILAN_MODEL_ID_LO);
	milan_write(MILAN_ADP_MID_HI, MILAN_MODEL_ID_HI);
	milan_write(MILAN_MAC_ADDR_LO, MILAN_STATION_MAC_LO);
	milan_write(MILAN_MAC_ADDR_HI, MILAN_STATION_MAC_HI);
	/* Existing promiscuous posture: bypass station selection on TCAM misses. */
	milan_write(MILAN_MAC_CTRL, milan_read(MILAN_MAC_CTRL) | MILAN_MAC_CTRL_SET);
	milan_write(MILAN_TCAM_CTRL, MILAN_TCAM_CTRL_BOOT);

	/* Fabric owns media/control. Firmware only provides the generated policy. */
	milan_write(MILAN_AAF_CTRL, MILAN_AAF_CTRL_BOOT);
	milan_write(MILAN_LWSRP_VID, MILAN_SR_VID);
	milan_write(MILAN_LWSRP_CTRL, MILAN_LWSRP_CTRL_RESET | 3u);
	milan_write(MILAN_MAAP_CTRL, MILAN_MAAP_CTRL_BOOT);
	/* clocking.crf_output.enabled: talker enable + class-A declare, or 0. */
	milan_write(MILAN_CRF_TX_CTRL, MILAN_CRF_TX_CTRL_BOOT);
}

/*
 * The ONLY place either compatibility enable bit is set.  The boot
 * contract is a data-flow property -- no value reaches PP_CTRL[0] or
 * ADP_CTRL[0] unless the AEM verifier's verdict says the image it checked
 * matched -- and a single choke point is what lets that be measured by
 * data flow instead of by refusing constructs across the whole file.
 *
 * The two writes REQUEST the enable; the fabric holds it until the restore
 * walk releases it at COMPLETE or DEFAULTS, and a CLOSED restore holds it
 * until reset. So the line reports the request, never an enabled entity
 * (docs/design/SAVED_STATE_MATERIALIZATION.md section 5.3, change 3).
 */
static void entity_advertise(int verified)
{
	if (!verified)
		return;
	milan_write(MILAN_PP_CTRL, milan_read(MILAN_PP_CTRL) | 1u);
	milan_write(MILAN_ADP_CTRL, milan_read(MILAN_ADP_CTRL) | 1u);
	printf("Milan baremetal: fabric entity enable requested; the fabric holds it until the restore releases it; UART diagnostics ready.\n");
}

static int load_aem_image(void)
{
#if defined(SPIFLASH_BASE) && defined(MILAN_AEM_FLASH_OFFSET)
	const volatile uint8_t *src =
		(const volatile uint8_t *)(SPIFLASH_BASE + MILAN_AEM_FLASH_OFFSET);
	volatile uint8_t *dst = (volatile uint8_t *)MILAN_AEM_DESC_BASE;
	unsigned int i;
	uint32_t got;

	if (src[0] != 'A' || src[1] != 'E' || src[2] != 'M' || src[3] != 'I') {
		printf("Milan baremetal: AEM image missing at QSPI +0x%08x; entity disabled.\n",
		       MILAN_AEM_FLASH_OFFSET);
		return 0;
	}
	for (i = 0; i < MILAN_AEM_IMAGE_BYTES; ++i)
		dst[i] = src[i];
	__asm__ volatile("fence rw, rw" ::: "memory");
	got = crc32((const unsigned char *)MILAN_AEM_DESC_BASE,
	            MILAN_AEM_IMAGE_BYTES);
	if (got != MILAN_AEM_IMAGE_CRC32) {
		printf("Milan baremetal: AEM CRC failed (expected %08lx, got %08lx); entity disabled.\n",
		       (unsigned long)MILAN_AEM_IMAGE_CRC32, (unsigned long)got);
		return 0;
	}
	printf("Milan baremetal: AEM %u B copied QSPI +0x%08x -> 0x%08x, CRC %08lx.\n",
	       MILAN_AEM_IMAGE_BYTES, MILAN_AEM_FLASH_OFFSET,
	       MILAN_AEM_DESC_BASE, (unsigned long)got);
	return 1;
#else
	printf("Milan baremetal: no QSPI AEM slot; entity disabled.\n");
	return 0;
#endif
}

static void milan_init(void)
{
	uint32_t id = milan_read(MILAN_ID);

	printf("Milan baremetal: CSR ID=%08lx VERSION=%08lx, RV32I machine mode, no MMU/cache.\n",
	       (unsigned long)id, (unsigned long)milan_read(MILAN_VERSION));
	if (id != MILAN_ID_MAGIC) {
		printf("Milan baremetal: CSR identity mismatch; fabric remains disabled.\n");
		return;
	}
	/* PHC and fabric gPTP are live from reset, independent of the AEM gate. */
	configure_fabric();
	/* The AEM image is loaded and CRC-checked BEFORE the saved state is
	 * restored (docs/design/SAVED_STATE_MATERIALIZATION.md section 5.3): the
	 * restore judges every value against the image, and one started
	 * without it cannot prove the image and ends CLOSED, holding AECP until
	 * reset. nvm_boot() starts the walk on every path, a failed image
	 * included (the binding walk still releases the listener), and the
	 * verifier's verdict then flows straight into the choke point. */
	aem_loaded = load_aem_image();
	nvm_boot();
	entity_advertise(aem_loaded);
}

define_init_func(milan_init);

static void milan_status_handler(int nb_params, char **params)
{
	uint32_t gm_lo;
	uint32_t gm_hi;
	uint32_t parent_lo;
	uint32_t parent_hi;
	uint32_t pdelay_ns;
	uint32_t as_path;
	uint32_t clkv_stat;
	uint32_t gptp_lat;

	(void)nb_params;
	(void)params;
	/* The first half read snapshots each complete live 64-bit identity. */
	gm_lo = milan_read(MILAN_ADP_GM_LO);
	gm_hi = milan_read(MILAN_ADP_GM_HI);
	parent_lo = milan_read(MILAN_AS_PARENT_LO);
	parent_hi = milan_read(MILAN_AS_PARENT_HI);
	pdelay_ns = milan_read(MILAN_GPTP_PDELAY);
	as_path = milan_read(MILAN_AS_PATH_CMD);
	clkv_stat = milan_read(MILAN_CLKV_STAT);
	gptp_lat = milan_read(MILAN_GPTP_LAT);
	printf("ID=%08lx VERSION=%08lx PTP_CTRL=%08lx ADP_CTRL=%08lx PP_CTRL=%08lx PP_STAT=%08lx AEM=%s\n",
	       (unsigned long)milan_read(MILAN_ID),
	       (unsigned long)milan_read(MILAN_VERSION),
	       (unsigned long)milan_read(MILAN_PTP_CTRL),
	       (unsigned long)milan_read(MILAN_ADP_CTRL),
	       (unsigned long)milan_read(MILAN_PP_CTRL),
	       (unsigned long)milan_read(MILAN_PP_STAT),
	       aem_loaded ? "loaded" : "disabled");
	printf("GPTP_GM=%08lx%08lx GPTP_PARENT=%08lx%08lx PDELAY_NS=%lu AS_PATH_COUNT=%lu AS_PATH_GEN=%lu CLKV_STAT=%08lx SYNC=%lu ASCAPABLE=%lu TU=%lu GPTP_LAT=%08lx\n",
	       (unsigned long)gm_hi, (unsigned long)gm_lo,
	       (unsigned long)parent_hi, (unsigned long)parent_lo,
	       (unsigned long)pdelay_ns,
	       (unsigned long)(as_path & 0xfu),
	       (unsigned long)((as_path >> 4) & 0xfu),
	       (unsigned long)clkv_stat,
	       (unsigned long)((clkv_stat >> 1) & 1u),
	       (unsigned long)((clkv_stat >> 16) & 1u),
	       (unsigned long)(clkv_stat & 1u),
	       (unsigned long)gptp_lat);
	print_tod(gettime_ns());
}

define_command(milan_status, milan_status_handler,
	       "Show fabric, gPTP publication, entity-image and PHC status", SYSTEM_CMDS);

static int nvm_arg_is(const char *arg, const char *word)
{
	while (*arg && *arg == *word) {
		++arg;
		++word;
	}
	return *arg == '\0' && *word == '\0';
}

static void nvm_print_status(void)
{
	unsigned int vd_a = nvm_validate(nvm_slot(NVM_SLOT_A));
	unsigned int vd_b = nvm_validate(nvm_slot(NVM_SLOT_B));
	uint32_t seq_a = (vd_a == VD_OK) ? nvm_seq_of(nvm_slot(NVM_SLOT_A)) : 0;
	uint32_t seq_b = (vd_b == VD_OK) ? nvm_seq_of(nvm_slot(NVM_SLOT_B)) : 0;
	uint32_t stat = milan_read(MILAN_PP_NVM_STAT);

	printf("NVM: slot A %s seq %lu, slot B %s seq %lu, authoritative %c, image seq %lu, %u records, %u B at 0x%08x, %s\n",
	       nvm_verdict_name[vd_a], (unsigned long)seq_a,
	       nvm_verdict_name[vd_b], (unsigned long)seq_b,
	       nvm_slot_letter(nvm_auth_slot), (unsigned long)nvm_seq,
	       (unsigned int)NVM_N_REC, (unsigned int)NVM_IMG_LEN,
	       (unsigned int)MILAN_NVM_LIVE_BASE,
	       nvm_ready ? "writer live" : (nvm_held ? "writer HELD, a slot unread at boot" :
				    (nvm_retired ? "writer retired" : "writer disabled")));
	printf("NVM: PP_NVM_STAT=%08lx backed=%lu dirty=%lu stale=%lu valid=%lu commit_busy=%lu dev_busy=%lu pend=%lu unres=%lu load_pend=%lu load_acc=%lu reload_ref=%lu verdict=%s; commits ok=%u failed=%u captures refused=%u acks refused=%u last=%s\n",
	       (unsigned long)stat,
	       (unsigned long)((stat >> 6) & 1u), (unsigned long)((stat >> 8) & 1u),
	       (unsigned long)((stat >> 9) & 1u), (unsigned long)((stat >> 7) & 1u),
	       (unsigned long)((stat >> 10) & 1u), (unsigned long)((stat >> 4) & 1u),
	       (unsigned long)((stat >> 22) & 1u), (unsigned long)((stat >> 23) & 1u),
	       (unsigned long)((stat >> 3) & 1u), (unsigned long)((stat >> 2) & 1u),
	       (unsigned long)((stat >> 11) & 1u),
	       nvm_verdict_name[(stat >> 12) & 0xfu], nvm_commits_ok,
	       nvm_commits_failed, nvm_captures_refused, nvm_acks_refused,
	       nvm_verdict_name[nvm_last_verdict]);
	/* Section 16, option A: the controller reads one summary bit and the
	 * per-record detail stays here, on the backend's own face. */
	if (stat & NVM_RD_UNRES) {
		unsigned int w;

		printf("NVM: unresolved records, their last verified bytes stand:");
		for (w = 0; w < NVM_OWN_WORDS; ++w) {
			uint32_t bits = nvm_word_read(NVM_W_OWN0 + w);
			unsigned int b;

			for (b = 0; b < 32u; ++b)
				if ((bits >> b) & 1u)
					printf(" 0x%02x", w * 32u + b);
		}
		printf("\n");
	}
}

static void milan_nvm_handler(int nb_params, char **params)
{
	if (nb_params == 0) {
		nvm_print_status();
		return;
	}
	if (nb_params == 1 && nvm_arg_is(params[0], "commit")) {
		if (nvm_held) {
			printf("NVM: refused; ");
			nvm_print_unread();
			printf(" at boot, the writer is HELD until reset.\n");
		} else if (!nvm_ready) {
			printf("NVM: the writer is disabled on this build.\n");
		} else {
			nvm_commit("console");
		}
		return;
	}
	if (nb_params == 1 && nvm_arg_is(params[0], "wipe")) {
		int a = nvm_slot_erase(NVM_SLOT_A);
		int b;

		/* Two no-WIP verification walks otherwise chain past the PHY allowance. */
		nvm_heartbeat_tick();
		b = nvm_slot_erase(NVM_SLOT_B);

		nvm_auth_slot = NVM_SLOT_NONE;
		printf("NVM: slot A %s, slot B %s; the staged image is unchanged, reboot to observe a blank boot.\n",
		       a ? "erased" : "ERASE FAILED", b ? "erased" : "ERASE FAILED");
		return;
	}
	printf("milan_nvm [commit|wipe]\n");
}

define_command(milan_nvm, milan_nvm_handler,
	       "Show the saved-state slots and backing store; commit or wipe them", SYSTEM_CMDS);

static void milan_gettime_handler(int nb_params, char **params)
{
	(void)nb_params;
	(void)params;
	print_tod(gettime_ns());
}

define_command(milan_gettime, milan_gettime_handler,
	       "Snapshot the fabric PHC (TAI nanoseconds)", SYSTEM_CMDS);

static void milan_settime_handler(int nb_params, char **params)
{
	uint64_t seconds;
	uint64_t nanoseconds = 0;
	uint64_t value;

	if (nb_params < 1 || nb_params > 2 ||
	    !parse_u64(params[0], &seconds) ||
	    (nb_params == 2 && !parse_u64(params[1], &nanoseconds)) ||
	    !seconds_to_ns(seconds, nanoseconds, &value)) {
		printf("milan_settime <tai-seconds> [nanoseconds]\n");
		return;
	}
	settime_ns(value);
	print_tod(gettime_ns());
}

define_command(milan_settime, milan_settime_handler,
	       "Set fabric PHC from TAI seconds and nanoseconds", SYSTEM_CMDS);

static void milan_utc_handler(int nb_params, char **params)
{
	uint64_t utc;
	uint64_t nanoseconds;
	uint64_t tai_minus_utc;
	uint64_t tai;
	uint64_t value;

	if (nb_params != 3 || !parse_u64(params[0], &utc) ||
	    !parse_u64(params[1], &nanoseconds) ||
	    !parse_u64(params[2], &tai_minus_utc) ||
	    tai_minus_utc > UINT64_MAX - utc ||
	    (tai = utc + tai_minus_utc,
	     !seconds_to_ns(tai, nanoseconds, &value))) {
		printf("milan_utc <utc-seconds> <nanoseconds> <tai-minus-utc>\n");
		return;
	}
	settime_ns(value);
	printf("UTC applied with TAI-UTC=%lu s; ", (unsigned long)tai_minus_utc);
	print_tod(gettime_ns());
}

define_command(milan_utc, milan_utc_handler,
	       "Set PHC from UTC plus the explicit TAI-UTC offset", SYSTEM_CMDS);
