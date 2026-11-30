#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The data builtins the shell walker resolves itself: `read`, `unset` and `shift`.

ci_shell_walk.Shell inherits these; each changes only the walked shell's variables, and
none runs a command. The differential harness proves each against bash in the CI image
(scripts/ci_differential.py, the census shapes `bash:read`, `bash:unset`,
`bash:unset.element` and `bash:shift`). Not run on its own.
"""

from __future__ import annotations

import re

from ci_command_table import Refusal, Runtime
from ci_syntax import SENSITIVE, exact_use

NAME = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
#: One element of an array, `name[key]`.
ELEMENT = re.compile(r'([A-Za-z_][A-Za-z_0-9]*)\[([^]]*)\]')
#: Subscript text bash replaces by a command's output or an arithmetic result.
SUBSTITUTION = re.compile(r'\$\(|`|\$\[')


class DataBuiltins:
    """`read`, `unset` and `shift` over the walked shell's `env` and `exported` names."""

    def read_builtin(self, args: list[str], node: dict) -> None:
        """What `read` stores is runtime data, read at an exact, reviewed source."""
        exact_use(self.audit, node, self.where, 'read')
        self.shape('read', node)
        for operand in args[1:]:
            if NAME.fullmatch(operand):
                self.env[operand] = Runtime('${RUNTIME}')

    def unset_builtin(self, args: list[str], node: dict, where: str) -> None:
        """`unset` of names, and of array elements (#838). An element of a sensitive name is held as the name
        is: element 0 of a scalar is the scalar, so `unset 'PATH[0]'` unsets PATH."""
        operands = [(operand, ELEMENT.fullmatch(operand)) for operand in args[1:]]
        if any(operand in SENSITIVE or (element and element[1] in SENSITIVE) for operand, element in operands):
            exact_use(self.audit, node, self.where, 'unset')
        self.shape('unset', node)
        for operand, element in operands:
            if element:
                self.unset_element(element[1], element[2], node, where)
            elif NAME.fullmatch(operand):
                self.env.pop(operand, None)
                self.exported.discard(operand)
            else:
                raise Refusal(f'uncensused unset operand at {where}')

    def unset_element(self, name: str, key: str, node: dict, where: str) -> None:
        """One array element; the array's contents are runtime after it, as after an indexed assignment.

        Bash expands an associative array's key once, so a parameter in it is inert data, while a command or
        arithmetic substitution runs. It evaluates an indexed array's key arithmetically, and a name there is
        evaluated again, so only digits are inert. A key that may run something is refused."""
        inert = (SUBSTITUTION.search(key) is None) if name in self.associative else key.isdigit()
        if not inert:
            raise Refusal(f'uncensused unset subscript at {where}')
        self.shape('unset.element', node)
        if name in self.env:
            self.env[name] = Runtime('${RUNTIME}')

    def shift_builtin(self, args: list[str], node: dict, where: str) -> None:
        """`shift` with no operand or one count renumbers the positional parameters."""
        if len(args) > 2 or (len(args) == 2 and not args[1].isdigit()):
            raise Refusal(f'uncensused shift operand at {where}')
        self.shape('shift', node)
        count = int(args[1]) if len(args) == 2 else 1
        positional = {int(k): v for k, v in self.env.items() if k.isdigit() and k != '0'}
        for key in positional:
            self.env.pop(str(key))
        self.env.update({str(k - count): v for k, v in positional.items() if k > count})
