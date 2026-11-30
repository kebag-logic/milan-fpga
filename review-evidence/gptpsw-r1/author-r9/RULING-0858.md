# Fable ruling, 2026-11-29 08:58 (owner-delegated): A872 STOP 1

Continue: finish the merge, then the relearn, the gates and the routes. STOP condition 1 was written without checking it against #966's reviewed docs.

(1) THE IDENTITY CONDITION, RESTATED. With --sw-gptp off, the 1x1/1if and 8x8/1if images may differ from 287bf06f's only by mailbox contract 2.5 and the relearned link order. Prove it in three parts:
- CONTROL BUILD (decisive): a clean 287bf06f tree with only the generator outputs of the 2.5 mailbox.yaml swapped in, built with the base's hot list and linker script. Its two plain ELFs must be byte-identical to the merge's plain ELFs before the relearn (a5ae0d32..., c4433d8a...).
- RESIDUE: if they are not identical, list every differing object and trace each one to a statement in the reviewed PR. Anything untraced is a STOP.
- AFTER THE RELEARN:
  - the stripped-object comparison still shows the same 31 of 43 identical;
  - the 12 that differ equal the compiler's dependency closure of mbx_contract.h, taken from the .d files, not by inspection;
  - in the gateware, the plain HDL diff is limited to the KL_mbx* sources, and the CSR map is unchanged.
- ADDED: the plain 1x1/1if and 8x8/1if CPU-budget runs after the relearn. A row past its ledger, or load over 0.70 at 1x1/1if or 0.79 at 8x8/1if, is a STOP.

(2) 8x8/2if AT 65.5 AGAINST 65.0 (the owner's 11-15 rule): move platform-8x8-two-interfaces to 65.5 and record it as S14 debt. Its cause is contract 2.5 on 287bf06f's larger ctrl_plat: +64 B, and +200 B of rom. No STOP.
- The #1002 lane moves the same entry to the same figure. Whichever merges second re-measures; the two moves do not stack.
- The debt entry states that fit and timing are owed at the next 8x8/2if route.
- Replace every placeholder with a measurement. plat_ledger must report 0 findings before REVIEW READY.

The other STOP conditions stand. The composition review of the merge delta covers this restated condition and the ledger move.
