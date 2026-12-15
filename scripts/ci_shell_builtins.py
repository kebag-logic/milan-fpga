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
from ci_syntax import ASSOCIATIVE_KEY, SENSITIVE, exact_use, literal_word

MISSING = object()
NAME = re.compile(r'[A-Za-z_][A-Za-z_0-9]*')
#: One element of an array, `name[key]`.
ELEMENT = re.compile(r'([A-Za-z_][A-Za-z_0-9]*)\[([^]]*)\]')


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
                option = literal_word(item['Value'])
                self.value(item['Value'], directory)
                if option not in ('-a', '-A', '-gA', '-Ag'):
                    raise Refusal(f'unsupported shell declaration option at {where}')
                options.append(option)
        flags = ''.join(options)
        if len(options) > 1 or (variant == 'export' and flags) or (variant == 'local' and 'g' in flags):
            raise Refusal(f'unsupported shell declaration options at {where}')
        scoped = variant == 'local' or (variant == 'declare' and 'g' not in flags)
        if scoped and not self.locals:
            if variant == 'local':
                raise Refusal(f'uncensused shell local outside a function at {where}')
            scoped = False
        self.shape(f'declaration.{variant}' + ('-global' if variant == 'declare' and not scoped else ''), node)
        # Bash expands every word of a declaration before the builtin runs: each initializer sees the
        # variables as they stood before it, never a local this declaration creates.
        items = [item for item in node.get('Args', []) if item.get('Name')]
        array = 'a' in flags or 'A' in flags
        if not items or (variant == 'declare' and not array):
            raise Refusal(f'ambiguous shell declaration at {where}')
        for item in items:
            if (item.get('Index') or array != ('Array' in item)
                    or ('A' in flags and item['Array'].get('Elems'))
                    or any('Index' in e for e in item.get('Array', {}).get('Elems', []))):
                raise Refusal(f'ambiguous shell declaration at {where}')
        values = [(item['Name']['Value'], self.declared_value(item, directory)) for item in items]
        for name, value in values:
            new_local = scoped and name not in self.locals[-1]
            if variant == 'export':
                if any(name in scope for scope in self.locals):
                    raise Refusal(f'export of local {name!r} at {where}')
                if name in self.associative:
                    raise Refusal(f'ambiguous shell declaration at {where}')
                self.exported.add(name)
            elif not new_local and (scoped or name in self.env or name in self.exported):
                raise Refusal(f'ambiguous shell declaration of {name!r} at {where}')
            if new_local:
                # A new local hides the visible value; without an initializer it is unset.
                self.locals[-1][name] = (self.env.get(name, MISSING), name in self.associative)
                self.associative.discard(name)
                self.env[name] = ''
            if 'g' in flags and any(name in scope for scope in self.locals):
                raise Refusal(f'uncensused global declaration behind a local at {where}')
            if 'A' in flags:
                self.associative.add(name)
            elif 'a' in flags:
                self.associative.discard(name)
            if value is not None:
                self.env[name] = value
            if name == 'LD_PRELOAD' and value is not None:
                self.audit.residue.add(f'{self.location(node)}: declared runtime loader selection')
        return directory

    def declared_value(self, item: dict, directory: Path) -> str | None:
        """Expand an initializer before the declaration creates any local variables."""
        if item.get('Append'):
            raise Refusal(f'unmodelled appending declaration at {self.location(item)}')
        if item.get('Value'):
            self.shape('assignment', item)
            return self.assignment_value(item['Value'], directory)
        if 'Array' in item:
            self.shape('assignment.array', item)
            for element in item['Array'].get('Elems', []):
                if element.get('Value'):
                    self.value(element['Value'], directory)
            return Runtime('${RUNTIME}')
        if item.get('Naked'):
            return None
        self.shape('assignment', item)
        return ''

    def check_index(self, name: str, index: dict, where: str, *, expansion: bool = False) -> None:
        """Check one element index against the variable's proven type."""
        key = literal_word(index)
        if expansion and key in ('@', '*') and index['Parts'][0].get('Type') == 'Lit':
            return  # Expansion of the full array.
        pattern = ASSOCIATIVE_KEY if name in self.associative else re.compile(r'[0-9]+')
        if key is None or not pattern.fullmatch(key):
            raise Refusal(f'uncensused array subscript at {where}')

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
        words = node.get('Args', [])[1:]
        if len(words) != len(operands):
            raise Refusal(f'uncensused unset operand at {where}')
        for (operand, element), source in zip(operands, words):
            if literal_word(source) != operand:
                raise Refusal(f'uncensused unset subscript or operand at {where}')
            if element:
                self.unset_element(element[1], element[2], node, where)
            elif NAME.fullmatch(operand):
                self.associative.discard(operand)
                self.env.pop(operand, None)
                self.exported.discard(operand)
            else:
                raise Refusal(f'uncensused unset operand at {where}')

    def unset_element(self, name: str, key: str, node: dict, where: str) -> None:
        """Accept a literal key only for a proven associative array, or digits for an indexed array."""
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
