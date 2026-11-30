#!/usr/bin/env python3
"""deps_check.py LEDGER_LOG POINT_DIR BASE_POINT_DIR OUT: RULING-0858 item 1, after the relearn. Re-runs the
ctrl_plat_image.py command plat_ledger.py ran for POINT_DIR (its COMMAND line in LEDGER_LOG) through with_deps.py
into OUT, so every object has the compiler's dependency file; requires OUT's ELF to be POINT_DIR's byte for byte;
then compares every object (objcopy --strip-debug -R .comment) with BASE_POINT_DIR's (287bf06f) and requires the set
that differs to be exactly the set whose dependency file names sw/firmware/ctrl/mbx/mbx_contract.h."""
import hashlib, shlex, subprocess, sys
from pathlib import Path
log, point, base, out = Path(sys.argv[1]), Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve(), Path(sys.argv[4]).resolve()
cmd = next(l for l in log.read_text().splitlines()
           if l.startswith('COMMAND ') and 'ctrl_plat_image.py' in l and f'--output {point}' in l + ' ')
argv = shlex.split(cmd[len('COMMAND '):])
i = argv.index('--output'); argv[i + 1] = str(out)
script = next(a for a in argv if a.endswith('ctrl_plat_image.py'))
argv = [argv[0], '-B', '$VALIDATION_STORAGE/gptpsw-int/tools/with_deps.py', script, *argv[argv.index(script) + 1:]]
r = subprocess.run(argv, capture_output=True, text=True)
if r.returncode:
    sys.exit(f'relink failed: {r.stdout[-400:]}{r.stderr[-400:]}')
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
same_elf = sha(out / 'ctrl_app.elf') == sha(point / 'ctrl_app.elf')
print(f'ELF with -MD {sha(out / "ctrl_app.elf")[:16]} vs plat_ledger {sha(point / "ctrl_app.elf")[:16]}: '
      f'{"identical" if same_elf else "DIFFERENT"}')
def stripped(o):
    t = out / (o.name + '.s'); subprocess.run(['riscv64-elf-objcopy', '--strip-debug', '-R', '.comment', str(o), str(t)], check=True)
    return t.read_bytes()
objs = sorted(point.glob('*.o'))
differ = {o.name for o in objs if stripped(o) != stripped(base / o.name)}
closure = {d.name[:-2] + '.o' for d in out.glob('*.d') if 'sw/firmware/ctrl/mbx/mbx_contract.h' in d.read_text()}
deps = {d.name[:-2] + '.o' for d in out.glob('*.d')}
print(f'objects {len(objs)}; identical to 287bf06f {len(objs) - len(differ)}; differing {len(differ)}')
print(f'dependency files {len(deps)}; naming mbx_contract.h {len(closure)}')
print('differing:', ' '.join(sorted(differ)))
print('closure:  ', ' '.join(sorted(closure)))
ok = same_elf and differ == closure and deps == {o.name for o in objs}
print('RESULT: ' + ('PASS: the differing objects are exactly mbx_contract.h\'s dependency closure' if ok else
                    f'FAIL: differ-closure {sorted(differ - closure)} closure-differ {sorted(closure - differ)}'))
sys.exit(0 if ok else 1)
