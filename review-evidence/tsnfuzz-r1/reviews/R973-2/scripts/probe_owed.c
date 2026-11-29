// SPDX-License-Identifier: MIT
//
// Scenario-count probe for the owed-bound ACMP seed (make_seeds.c).
//
// Usage: probe_owed SEED_FILE
// Plays one fuzz_acmp seed through the harness's own fake (acmp_fake.c) and
// prints, for every received frame, whether acmp_rx() accepted it and the
// owed count after it, then the number of declined frames. The seed's comment
// says the two binds after half of ACMP_OWED_MAX are declined.
// Build: cc -I fuzz -I include probe_owed.c fuzz/acmp_fake.c src/acmp.c

#include <stdio.h>
#include <stdlib.h>

#include "acmp.h"
#include "acmp_fake.h"
#include "fuzz_record.h"

static unsigned frames;
static unsigned declined;

static void receive(struct acmp *a, struct acmp_fake *fake, unsigned interface, const struct fuzz_record *r)
{
	(void)fake;
	bool accepted = acmp_rx(a, interface, r->payload, r->len);
	frames++;
	declined += accepted ? 0u : 1u;
	printf("frame %u interface %u accepted %d owed %u\n", frames, interface, accepted, a->owed_count);
}

int main(int argc, char **argv)
{
	static uint8_t data[1 << 16];
	FILE *f = argc == 2 ? fopen(argv[1], "rb") : NULL;
	if (f == NULL) {
		fprintf(stderr, "usage: probe_owed SEED_FILE\n");
		return 2;
	}
	size_t size = fread(data, 1, sizeof data, f);
	fclose(f);
	struct acmp a;
	struct acmp_fake fake;
	acmp_fake_start(&a, &fake);
	struct fuzz_input in = { data, size };
	struct fuzz_record r;
	while (fuzz_next(&in, &r)) {
		acmp_fake_play(&a, &fake, &r, receive);
	}
	printf("frames %u declined %u owed at end %u (ACMP_OWED_MAX %u)\n", frames, declined, a.owed_count,
	       ACMP_OWED_MAX);
	return 0;
}
