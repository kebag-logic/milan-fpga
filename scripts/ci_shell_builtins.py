#!/usr/bin/env python3
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""Resolve shell declarations and the data builtins that read, unset and shift variables.

ci_shell_walk.Shell inherits these; each changes only the walked shell's variables, and
none runs a command. The differential harness proves each against bash in the CI image
(scripts/ci_differential.py, the census shapes `bash:read`, `bash:unset`,
`bash:unset.element` and `bash:shift`). Run locally in the reference image with
python3 scripts/ci_differential.py --run --image "$IMAGE_DIGEST" --only bash-unset-element --receipt /tmp/row.json.
"""

from __future__ import annotations

from pathlib import Path
import re

from ci_command_table import Refusal, Runtime
from ci_syntax import SENSITIVE, exact_use

MISSING = object()
NAME = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
#: One element of an array, `name[key]`.
ELEMENT = re.compile(r'([A-Za-z_][A-Za-z_0-9]*)\[([^]]*)\]')
#: A literal key or one ordinary parameter expansion with no operators.
ASSOCIATIVE_KEY = re.compile(r'[A-Za-z0-9_.-]*|\$(?:[A-Za-z_][A-Za-z_0-9]*|\{[A-Za-z_][A-Za-z_0-9]*\})')


class DataBuiltins:
    """Shell builtins that change variables, their attributes and positional parameters."""

    def declaration(self, node: dict, directory: Path, where: str) -> Path:
        """`local`, `declare` and `export`; inside a function `declare` is local, as in bash."""
        variant = node.get('Variant', {}).get('Value')
        if any(a.get('Name', {}).get('Value') in SENSITIVE for a in node.get('Args', [])):
            exact_use(self.audit, node, self.where, 'assignment')
        if variant not in ('local', 'declare', 'export'):
            raise Refusal(f'unsupported shell declaration at {where}')
        options = []
        for item in node.get('Args', []):
            if not item.get('Name') and item.get('Value'):
                option = self.value(item['Value'], directory)
                if option not in ('-a', '-A', '-gA', '-Ag', '-rA', '-Ar'):
                    raise Refusal(f'unsupported shell declaration option at {where}')
                options.append(option)
        flags = ''.join(options)
        if (variant == 'export' and flags) or ('a' in flags and 'A' in flags):
            raise Refusal(f'unsupported shell declaration options at {where}')
        scoped = variant == 'local' or (variant == 'declare' and 'g' not in flags)
        if scoped and not self.locals:
            if variant == 'local':
                raise Refusal(f'uncensused shell local outside a function at {where}')
            scoped = False
        self.shape(f'declaration.{variant}' + ('-global' if variant == 'declare' and not scoped else ''), node)
        # Bash expands every word of a declaration before the builtin runs: each initializer sees the
        # variables as they stood before it, never a local this declaration creates.
        values = [(item['Name']['Value'], self.declared_value(item, directory))
                  for item in node.get('Args', []) if item.get('Name')]
        for name, value in values:
            if variant == 'export':
                self.exported.add(name)
            new_local = scoped and name not in self.locals[-1]
            if new_local:
                # A new local hides the visible value; without an initializer it is unset.
                self.locals[-1][name] = (self.env.get(name, MISSING), name in self.associative)
                self.associative.discard(name)
                self.env[name] = ''
            if 'g' in flags and any(name in scope for scope in self.locals):
                raise Refusal(f'uncensused global declaration behind a local at {where}')
            # Bash can reject conversion of an existing indexed array. Grant the key rule
            # only to a fresh declaration, or keep it if the visible variable already had it.
            if 'A' in flags and (new_local or name not in self.env):
                self.associative.add(name)
            elif 'a' in flags:
                self.associative.discard(name)
            if value is not None:
                self.env[name] = value
            if name == 'LD_PRELOAD' and value is not None:
                self.audit.residue.add(f'{self.location(node)}: declared runtime loader selection')
        return directory

    def declared_value(self, item: dict, directory: Path) -> str | None:
        """One declaration item's initializer, expanded now; None when it has none, which leaves a
        local this function already declared unchanged."""
        if item.get('Append'):
            raise Refusal(f'unmodelled appending declaration at {self.location(item)}')
        if item.get('Value') and item.get('Index'):
            self.shape('assignment.index', item)
            self.value(item['Index'], directory) if item['Index'].get('Parts') else None
            self.assignment_value(item['Value'], directory)
            return Runtime('${RUNTIME}')
        if item.get('Value'):
            self.shape('assignment', item)
            return self.assignment_value(item['Value'], directory)
        if item.get('Array'):
            self.shape('assignment.array', item)
            for element in item['Array'].get('Elems', []):
                if element.get('Value'):
                    self.value(element['Value'], directory)
            return Runtime('${RUNTIME}')
        if item.get('Naked'):
            return None
        self.shape('assignment', item)
        return ''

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
                self.associative.discard(operand)
                self.env.pop(operand, None)
                self.exported.discard(operand)
            else:
                raise Refusal(f'uncensused unset operand at {where}')

    def unset_element(self, name: str, key: str, node: dict, where: str) -> None:
        """One array element; the array's contents are runtime after it, as after an indexed assignment.

        Bash expands an associative array's key once, so a parameter in it is inert data, while a command or
        arithmetic substitution runs. It evaluates an indexed array's key arithmetically, and a name there is
        evaluated again, so only digits are inert. A key that may run something is refused."""
        inert = ASSOCIATIVE_KEY.fullmatch(key) if name in self.associative else re.fullmatch(r'[0-9]+', key)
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
