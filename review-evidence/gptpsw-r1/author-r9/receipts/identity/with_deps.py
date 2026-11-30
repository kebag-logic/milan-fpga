#!/usr/bin/env python3
"""with_deps.py SCRIPT ARGS...: run a firmware image builder (ctrl_plat_image.py or ctrl_srp_image.py) unchanged,
but with every object compile ([cc, ..., '-c', SRC, '-o', OBJ.o]) given -MD -MF OBJ.d, so the compiler writes the
dependency closure of each object beside it. -MD changes no object code; the caller checks that by comparing the
ELF with the one the unwrapped builder links."""
import runpy
import sys
from pathlib import Path

script = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(script.parent))
import ctrl_srp_image  # noqa: E402

real = ctrl_srp_image.checked


def checked(argv):
    if '-c' in argv and '-o' in argv and argv[argv.index('-o') + 1].endswith('.o'):
        obj = argv[argv.index('-o') + 1]
        argv = [*argv[:argv.index('-o')], '-MD', '-MF', obj[:-2] + '.d', *argv[argv.index('-o'):]]
    return real(argv)


ctrl_srp_image.checked = checked
sys.argv = [str(script), *sys.argv[2:]]
runpy.run_path(str(script), run_name='__main__')
