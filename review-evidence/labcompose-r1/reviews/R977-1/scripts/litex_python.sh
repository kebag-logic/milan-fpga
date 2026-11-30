#!/bin/sh
# SPDX-License-Identifier: CERN-OHL-W-2.0
# litex_python.sh - run python3 with the user-level LiteX checkout on the module path, writing no bytecode.
# Review probe for PR #1036: the product's LiteX stack is read from $LITEX_ROOT (default $HOME/litex-milan),
# never installed or modified. Usage: litex_python.sh SCRIPT [ARGS...]
LITEX_ROOT=${LITEX_ROOT:-$HOME/litex-milan}
PYTHONPATH="$LITEX_ROOT/migen:$LITEX_ROOT/litex:$LITEX_ROOT/liteeth:$LITEX_ROOT/litedram:$LITEX_ROOT/litespi:$LITEX_ROOT/liteiclink:$LITEX_ROOT/litescope${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONPATH
exec python3 -B "$@"
