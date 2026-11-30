// SPDX-FileCopyrightText: 2026 Kebag Logic
// SPDX-License-Identifier: CERN-OHL-W-2.0
//
// plat_main_probe.c - the split image's main() run on the host, to its boot: the
// bus it hands ctrl_plat_boot() printed, so the platform arm's bus-map check
// (plat_arms.arm_platmap, M6) grades the image's own wiring of the generated map
// (#1032 THE SPEEDS: CTRL_PLAT_MAC_100 reaches the PHY poll only through it).
//
// ctrl_plat_main.c is compiled with its main renamed ctrl_plat_image_main and its
// map header from the csr.csv under test. The image's other calls are stood in
// for here: the boot records the environment and returns to this main through
// longjmp, so the endless loop after it never runs.

#include <setjmp.h>
#include <stdio.h>

#include "ctrl_plat.h"
#include "nvm_flash_litespi.h"

int ctrl_plat_image_main(void);

const struct nvm_flash nvm_flash_litespi;

static jmp_buf booted;
static struct ctrl_plat_phy_bus handed;

void ctrl_plat_generated_image(struct ctrl_plat_env *env)
{
	(void)env;
}

void nvm_flash_litespi_power_on(void)
{
}

enum ctrl_plat_stage ctrl_plat_boot(const struct ctrl_plat_env *env)
{
	handed = env->phy;
	longjmp(booted, 1);
}

void ctrl_plat_step(void)
{
}

int main(void)
{
	if (setjmp(booted) == 0) {
		(void)ctrl_plat_image_main();
		puts("PHY_BUS none: the image's main returned before its boot");
		return 1;
	}
	printf("PHY_BUS mdio_w=0x%08lx mdio_r=0x%08lx link_status=0x%08lx mac_100=%lu\n",
	       (unsigned long)handed.mdio_w, (unsigned long)handed.mdio_r, (unsigned long)handed.link_status,
	       (unsigned long)handed.mac_100);
	return 0;
}
