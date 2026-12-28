# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""saved_state_mutants.py - planted defects in F_NVM as the datapath holds it (#1197).

test_plat_boot.cpp B29 to B38 hold the word to docs/design/SAVED_STATE_FASTCONNECT.md 9.1 to 9.3: a held writer or an
abandoned change that reads backed, an alarm a later save forgives, an open save that hides its change, a binding
published a pass late, and a word one interface alone receives; and F_NVM.OWED to docs/design/REBOOT_RESET.md section 4:
the reload of a REBOOT waits for its saves, which get their steps, for a retry and for the flash, and for nothing that
will not come.
plat_mutants.py adds this table to the platform's.
"""

from __future__ import annotations

from ctrl_mutant import Mutant

APP = "app/ctrl_app_aecp.c"
BACKED = "mbx_place(writer && s->abandoned == 0u ?"
OWED = "bool owed = writer && (s->phase != NVM_P_IDLE || s->dirty != 0 || (s->pending != 0 && s->exhausted == 0));"
MARK = "\t\t\tc->bindings &= ~(1u << n);\n\t\t\tnvm_store_changed(NVM_G_BIND, n);\n"

MUTANTS = (
    Mutant("store-held-writer-backed", APP, BACKED, "mbx_place((writer || true) && s->abandoned == 0u ?",
           "platboot1", "Boot.B32AHeldWriterIsNotBackedAndARebootDoesNotWait", "B32 a held writer backs nothing"),
    Mutant("store-abandoned-reads-backed", APP, BACKED, "mbx_place(writer ?",
           "platboot1", "Boot.B30ARebootDoesNotWaitForAnAbandonedChange",
           "B30 no save will come, so the drain does not wait"),
    Mutant("store-alarm-forgiven", APP, "s->stale != 0 || s->abandoned != 0u ?", "s->stale != 0 ?",
           "platboot1", "Boot.B31TheAlarmHoldsTheLossUntilReset",
           "B31 the slot holds everything, and the loss still stands"),
    Mutant("store-open-save-hides-its-change", APP, "*dirty = s->dirty != 0 || s->pending != 0;",
           "*dirty = s->dirty != 0;",
           "platboot1", "Boot.B29TheSavedStateFollowsASave", "B29 the open save still holds the change"),
    Mutant("store-binding-marked-a-pass-late", APP, MARK,
           "\t\t\tstatic uint32_t seen;\n\t\t\tseen ^= 1u << n;\n"
           "\t\t\tif ((seen & (1u << n)) == 0u) {\n" + MARK + "\t\t\t}\n",
           "platboot1", "Boot.B29TheSavedStateFollowsASave", "B29 a binding is open from the pass that accepted it"),
    Mutant("store-status-on-one-interface", "aecp/aecp_face.c", "shown && moved && i < f->core->cfg.interfaces;",
           "shown && moved && i < 1u;",
           "platboot2", "Boot.B29TheSavedStateFollowsASave", "every interface holds the same status"),
    Mutant("store-stops-in-the-hold", "plat/ctrl_plat.c", "if ((uint32_t)(now - p->quiet_ms) >= 10u) {",
           "if (nvm_store_status()->abandoned == 0u && (uint32_t)(now - p->quiet_ms) >= 10u) {",
           "platboot1", "Boot.B33TheReloadFindsAnIdleFlash", "B33 the change is in a slot"),
    Mutant("store-owes-no-retry", APP, OWED, "bool owed = writer && s->phase != NVM_P_IDLE;",
           "platboot1", "Boot.B34TheReloadWaitsForARetry", "B34 the last attempt's change is in a slot",
           also=(("platboot1", "Boot.B38TheLimitCutsTheThirdAttemptOfAFailingFlash",
                  "B38 the hold runs to its limit"),)),
    Mutant("store-owes-a-change-given-up", APP, OWED, OWED.replace(" && s->exhausted == 0", ""),
           "platboot1", "Boot.B33TheReloadFindsAnIdleFlash", "B33 the hold ends before its limit"),
    Mutant("store-held-writer-owes", APP, OWED, OWED.replace("writer && ", ""),
           "platboot1", "Boot.B32AHeldWriterIsNotBackedAndARebootDoesNotWait", "B32 nor does the PHY hold"),
    Mutant("store-owed-without-the-flash", "plat/ctrl_plat.c", "if (p->env->flash->busy(p->env->flash->ctx) != 0) {",
           "if (p->env->flash->busy(p->env->flash->ctx) != 0 && false) {",
           "platboot1", "Boot.B35TheReloadWaitsForTheFlashItselfUpToTheLimit", "B35 the flash at the reload"),
    Mutant("store-one-step-a-centisecond-in-the-hold", "plat/ctrl_plat.c",
           "\t\tnvm_store_tick();\n\t}\n"
           "\t(void)nvm_store_step(NULL, nvm_store_clock(NULL) + 2u * NVM_STEP_US);\n",
           "\t\tnvm_store_service();\n\t}\n",
           "platboot8", "Boot.B36TwoSavesEndBeforeTheHoldsLimit", "B36 the second change is in a slot"),
    Mutant("store-unread-flash-is-idle", "plat/ctrl_plat.c", "if (p->env->flash->busy(p->env->flash->ctx) != 0) {",
           "if (p->env->flash->busy(p->env->flash->ctx) > 0) {",
           "platboot1", "Boot.B37AFlashThatDoesNotAnswerHoldsTheReloadToTheLimit", "B37 the hold runs to its limit"),
)
