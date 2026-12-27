# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""saved_state_mutants.py - planted defects in F_NVM as the datapath holds it (#1197).

test_plat_boot.cpp B29 to B32 hold the word to docs/design/SAVED_STATE_FASTCONNECT.md 9.1 to 9.3: a held writer or an
abandoned change that reads backed, an alarm a later save forgives, and an open save that hides its change.
plat_mutants.py adds this table to the platform's.
"""

from __future__ import annotations

from ctrl_mutant import Mutant

APP = "app/ctrl_app_aecp.c"
BACKED = "mbx_place(writer && s->abandoned == 0u ?"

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
)
