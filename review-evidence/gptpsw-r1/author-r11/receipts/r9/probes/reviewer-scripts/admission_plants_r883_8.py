#!/usr/bin/env python3
"""admission_plants_r883_8.py - reviewer probe: THE ADMISSION's planted defects at the head, the table's and the
reviewer's own, each graded by the repository's own plant and grade helpers.

Usage: python3 -I admission_plants_r883_8.py TREE SCRATCH [NAME...]
  TREE     a git checkout of the head under review (its sw/firmware/ctrl/test is imported)
  SCRATCH  an empty directory for planted copies and builds
  NAME     run only the reviewer plants so named (no unplanted arm, no table mutant)
First the port, portable and gptp arms unplanted (each must exit 0), then every mutant of
loop_admission_mutants.py, then the reviewer's plants below, each written into a copy by ctrl_mutants.plant and run
on the arm it names. A table mutant must be caught by ctrl_mutants.caught (its named test failing on its words). A
reviewer plant prints CAUGHT, with the failing lines, or SURVIVED: a survivor is a finding to judge, not a gate
failure. Exit 0 when every arm passed unplanted and every table mutant was caught; 1 otherwise.
"""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if len(sys.argv) < 3:
    sys.exit(__doc__)
TREE, SCRATCH = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
ONLY = set(sys.argv[3:])
TEST = TREE / 'sw/firmware/ctrl/test'
if not (TEST / 'loop_admission_mutants.py').is_file():
    sys.exit(f'{TREE} holds no loop_admission_mutants.py')
sys.path[:0] = [str(TEST), str(TREE / 'sw/firmware/gtest')]
import ctrl_arms  # noqa: E402
import ctrl_mutants  # noqa: E402
import fw_gtest  # noqa: E402
import gptp_arms  # noqa: E402
import loop_admission_mutants  # noqa: E402
from ctrl_build import CTRL, Tree  # noqa: E402
from ctrl_mutant import Mutant  # noqa: E402

assert CTRL.resolve() == (TREE / 'sw/firmware/ctrl').resolve(), CTRL
LOOP_C = 'loop/ctrl_loop.c'
TAKE = loop_admission_mutants.TAKE
LAST = loop_admission_mutants.LAST
ARMS = {'port': ctrl_arms.arm_port, 'portable': ctrl_arms.arm_portable, 'gptp': gptp_arms.arm_gptp}

#: The reviewer's plants: (name, path, old, new, arm, what a catch would show).
OWN = (
    # the stated take's stop changed: with `most` equal to rx_cap the take never reads it (an equivalence probe)
    ('own-take-stop-zero', LOOP_C, TAKE, TAKE.replace('l->deadline', '0u'), 'port',
     'the stop argument of the stated take is read'),
    # the cap restored to the stated channel's due, not to what the rotation left (an equivalence probe)
    ('own-cap-restored-to-due', LOOP_C, '\t\tl->rx_cap = cap;\n\t}\n#endif\n',
     '\t\t(void)cap;\n\t\tl->rx_cap = due;\n\t}\n#endif\n',
     'port', 'the restore is observable'),
    # stated() answers no channel, so the stated channel is served in the rotation and never last
    ('own-stated-none', LOOP_C, '\treturn l->rx[ch].cost_us != 0u;\n', '\t(void)l;\n\t(void)ch;\n\treturn false;\n', 'port',
     'the stated channel served last'),
    # the admission's boundary: a record whose cost exactly fills the remaining share waits
    ('own-admission-boundary', LOOP_C, '(int32_t)(l->deadline - now - l->rx[ch].cost_us) < 0',
     '(int32_t)(l->deadline - now - l->rx[ch].cost_us) <= 0', 'port', 'a cost equal to the share left starts'),
    # the stated block skips the contract's last channel (gptp is channel 5 of 6)
    ('own-last-skips-top-channel', LOOP_C, LAST, LAST.replace('stated(l, ch) &&', 'stated(l, ch) && ch + 1u < MBX_N_CH &&'),
     'port', 'a stated channel at the top of the table is served'),
    # the divide one bit short
    ('own-udiv-short', 'gptp/gptp.c', '\tfor (int i = 0; i < 64; i++) {\n\t\tr = (r << 1) | (n >> 63);',
     '\tfor (int i = 0; i < 63; i++) {\n\t\tr = (r << 1) | (n >> 63);', 'gptp', 'the divide is the host\'s'),
)


def tree(src: Path, tag: str) -> Tree:
    return Tree(src, SCRATCH / f'gt/{tag}', SCRATCH / f'gt/{tag}-r', fw_gtest.Build(jobs=2))


def fails(log: str) -> list[str]:
    return [ln.strip() for ln in log.splitlines() if '[FAIL]' in ln][:3]


def unplanted(arm: str) -> tuple[bool, str]:
    o = ARMS[arm](tree(CTRL, 'unplanted-' + arm))
    passed = [ln for ln in o.log.splitlines() if '[  PASSED  ]' in ln][:1]
    return o.rc == 0, f'unplanted {arm} rc={o.rc} {passed} {fails(o.log)}'


def table(m: Mutant) -> tuple[bool, str]:
    """A table mutant: it must be caught by its named test on its words."""
    try:
        copy, _ = ctrl_mutants.plant(m, SCRATCH / f'plant/{m.name}')
        o = ctrl_arms.arm_port(tree(copy, 'p-' + m.name))
    except Exception as exc:  # noqa: BLE001 - a mutant that cannot run fails the campaign by name
        return False, f'table {m.name} REFUSED {type(exc).__name__}: {str(exc).splitlines()[0][:200]}'
    ok = ctrl_mutants.caught(m.test, m.needle, o)
    return ok, f"table {m.name} {'CAUGHT' if ok else 'ESCAPED'} rc={o.rc} {fails(o.log)}"


def own(row: tuple) -> tuple[bool, str]:
    """A reviewer plant: reported CAUGHT, SURVIVED or REFUSED (its text not found once, or the copy not building)."""
    name, path, old, new, arm, what = row
    m = Mutant(name, path, old, new, arm, 'none', 'none')
    try:
        copy, _ = ctrl_mutants.plant(m, SCRATCH / f'plant/{name}')
        o = ARMS[arm](tree(copy, 'p-' + name))
    except Exception as exc:  # noqa: BLE001 - a plant that cannot run is reported, never dropped
        return True, f'own {name} [{what}] REFUSED {type(exc).__name__}: {str(exc).splitlines()[0][:200]}'
    verdict = 'CAUGHT' if o.rc == 1 and fails(o.log) else f'SURVIVED (rc={o.rc})'
    return True, f'own {name} [{what}] {verdict} {fails(o.log)}'


with ThreadPoolExecutor(8) as pool:
    if ONLY:
        results = list(pool.map(own, [row for row in OWN if row[0] in ONLY]))
    else:
        results = list(pool.map(unplanted, ARMS))
        results += pool.map(table, loop_admission_mutants.mutants(Mutant))
        results += pool.map(own, OWN)
for _, line in results:
    print(line, flush=True)
bad = sum(not ok for ok, _ in results)
print(f'RESULT: {"PASS" if not bad else "FAIL"} ({bad} unplanted failure(s) or table escape(s))')
sys.exit(1 if bad else 0)
