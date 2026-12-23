# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""host_ingress_mutants.py - planted defects in the host mailbox model's own
ingress budget (host/mbx_model.c): a host's rates set with mbx_model_set_rate
and kept across a reset, their clamp, the held record committed once across a
rate change, the held record's due time and the ring-room query
(mbx_model_rx_full), each caught by test_maap_mbx.cpp.
ctrl_mutants.py appends this table to its own, right after its last table.
"""

from __future__ import annotations

from ctrl_mutant import Mutant

MUTANTS = (
    Mutant("model-host-rate-lost-at-reset", "host/mbx_model.c",
           "bool host_rates = m->rate_set == MBX_MODEL_RATE_SET;", "bool host_rates = false;",
           "maap", "MaapHost.ModelHostRateRaisesTheBucketAndSurvivesReset", "a reset keeps a host's rates"),
    Mutant("model-host-rate-unclamped", "host/mbx_model.c",
           "(uint16_t)(burst_tokens < 1u ? 1u : burst_tokens > 255u ? 255u : burst_tokens);",
           "(uint16_t)burst_tokens;",
           "maap", "MaapHost.ModelHostRateClampsItsFigures", "zero tokens clamp to one"),
    Mutant("model-held-overwritten-at-rate-change", "host/mbx_model.c",
           "\t\trx_commit_held(&m->ch[ch]);\n\t\tm->ch[ch].tokens--;\n",
           "\t\t(void)rx_commit_held;\n",
           "maap", "MaapHost.ModelHostRateChangeCommitsTheHeldRecordOnce", "the rate change commits B"),
    Mutant("model-held-due-a-ms-late", "host/mbx_model.c",
           "\t\tint32_t remaining_refill_ms = (int32_t)refill_of(m, c) - (int32_t)ch->refill;",
           "\t\tint32_t remaining_refill_ms = (int32_t)refill_of(m, c) - (int32_t)ch->refill + 1;",
           "maap", "MaapHost.ModelHostHeldRecordIsDueAtTheNextRefill", "due at the next refill"),
    Mutant("model-rx-never-full", "host/mbx_model.c",
           "\treturn MBX_RX_HDR_WORDS + (len + 3u) / 4u > rx_free_words(m, (unsigned)found);", "\treturn false;",
           "maap", "MaapHost.ModelHostRxFullOnlyForAnAdmissibleFrameWithoutRoom",
           "the ring takes every frame rx_full admits"),
)
