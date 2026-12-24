#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Kebag Logic
# SPDX-License-Identifier: CERN-OHL-W-2.0
"""The tracked tree is bare-metal only: zero retired-stack references (#259).

WHY THIS EXISTS. #259 (USER directive 2026-08-25) removes the retired host
software stack from the product AND from the tracked checkout: no kernel,
rootfs, Buildroot, OpenSBI, device-tree boot, ALSA host plane, linuxptp
daemon, or host-service path may appear in first-party sources, docs,
generated artifacts or test fixtures. Git history keeps the story; the
checkout does not. This gate REPLACES the transitional
check_baremetal_scope.py, whose anchored retired-history allowance #259
retires: an anchor excused prose, and #259 wants the terms gone.

INVENTORY BY DISCOVERY. The content scan set is ``git ls-files`` minus
submodule gitlinks, ``third_party/``, binary file extensions and this gate
itself (its term table and self-test fixtures must be free to name
what they refuse). Path policy runs before the binary-content exclusions.
Nothing else is excluded: docs, configs, RTL, testbenches, test suites,
generated .svg/.drawio text and archive pages are all scanned. A symlink's
stored link text is scanned without following it. Thus neither a generator,
fixture nor link target can reintroduce a term this gate cannot see. A failed
or EMPTY content inventory is rc 2, never a zero count, and an unreadable
inventory file is a finding, never a skip.

POLICY CLASSES (each finding names its class). EVERY class is judged on
every line: one line can carry two findings, because a `continue` between
them would mean a correct scrub REVEALS a new finding and the gate could
never be driven green in one pass.

T. retired-stack TERM, anywhere, any context: the appearance itself is the
   finding. Comments, prose, strings, fixture data and generated text all
   count; there is no prose anchor allowance. Two suppressions exist. One is
   the cross-toolchain TRIPLET allowlist below (issue #259 non-goal: host-side
   development tooling is not the product target, and the RV32 cross
   compiler's triplet names its libc and the pinned sv2v release asset's
   file name names the host OS its binary runs on, not a product path). The
   other is class A's rule text, in its three files only.
A. the ANCHORED hosted-control rule, NFR-SCOUT-02 as amended on 2026-12-23:
   no SoC FPGA image instantiates VexiiRiscv, every soft core runs bare
   metal, and only the hard ARM core of a qualified SoC FPGA may run the
   hosted control host, whose code stays outside this repository.
   ``HOSTED_RULE`` holds its three paragraphs, and ``HOSTED_RULE_FORMS``
   the form each rule file states them in: the changelog's quoted lines, the
   requirements' list items, and the start of the register's NFR-SCOUT-02
   cell. Each file must state its form as written, as whole lines (the
   register: as the start of its row), together, in order, at the start of a
   Markdown block, and live on the page: outside fenced code, an HTML
   comment and any element that hides or strikes it. A file that does not is
   the finding, and so is a deleted file. Only inside the matched text is the
   one term two sentences need masked. A sentence negated, reworded, glued,
   quoted, struck or re-cased in place breaks the form; such a sentence on
   another line, a second term on a rule line, the rule in any other file
   and the protected product page are judged as before. This class checks
   words, not designs: the builder's control-host inventory refuses a soft
   core in an SoC FPGA build (``sw/builder/endstation_builder.py``).
P. protected product documentation: even an embedded ``linux`` substring is
   forbidden. Host-tooling masks never apply there. Deleting the protected
   document is also a failure, preventing removal from bypassing this class.
   File-pinned masks (``TERM_MASKS``) cover the one generic
   container-image name in dev's CI-contract fixture, #504's selected
   host SDK identity/relocation literals and, in their exact code contexts,
   the act runner's replay-slot unit executable and cgroup-driver value
   (#532); like the class-R
   masks each is bound to its file and cannot launder the same term on
   another line or in another file.
R. retired target RUNTIME/service surface: the former helper services and
   target-OS interfaces are forbidden even when a line avoids the broader
   class-T vocabulary. This includes exact absolute pseudo-filesystem/device
   paths; similar words such as ``/procedure`` are not matches. The one
   read-only workstation PHC probe and the yosys loader test's ``/etc/hosts``
   example are masked only in their exact host-tool files. The act runner's
   host process inventory and its policy paragraph have literal, file-pinned
   masks under #376's recorded host-tooling decision, and so does the
   runner's one build-host cgroup-mount root (#532). #744's build-host memory
   reads (the runner's mount table and fixtures, the census budget step in its
   generator, generated workflow and self-test) are declared as whole lines in
   ``HOST_MEMORY_READS``, each masked only inside its exact line and file.
P. retired PRODUCT PATH: a tracked first-party path itself cannot retain an
   OS tree, target service, host-audio plane or retired target-driver-tree
   name while carrying clean (or binary) contents. Path scanning uses the
   same narrow host-tooling mask as content scanning, and still excludes
   submodules and ``third_party/``.
K. retired stack BUILD-CONFIGURATION vocabulary: a kernel or Buildroot
   defconfig is a target-Linux artifact whose own text need not name the
   stack at all, so ``CONFIG_<SYM>=y|m|n``, a ``# CONFIG_<SYM> is not set``
   line, ``BR2_<SYM>`` and the word ``defconfig`` are each the finding, on
   any path. ``defconfig`` is a path token too, so the name alone fails even
   when the contents are clean or binary. Case-sensitive on the symbol
   namespaces: Kconfig symbols are upper-case by construction, so an
   ordinary ``config_word = y`` assignment is a clean near-miss.
O. retired launcher option token: ``--sound-card``, ``--flashboot full``,
   ``--flashboot kernel`` (any run of spaces/tabs or ``=`` between them);
   and ``--no-fabric-gptp`` anywhere but its one code home,
   ``sw/litex/milan_soc.py`` (the verification-only door), and the
   launch-recipe gate that proves recipes never carry it.
Y. a false-like ``fabric_gptp`` value in any tracked YAML or JSON config -
   ``.yaml``/``.yml``/``.json`` and their ``.in`` templates, the suffix
   compared case-insensitively - found by PARSING the file
   (yaml.safe_load, falling back to the structure-only BaseLoader for a
   custom application tag, full mapping walk), so spacing and case in the
   KEY as well as the value cannot hide it and a substring is never the
   check. A tag safe_load refuses is retried, never certified clean.
S. retired sound/host-media surface: the exact parameters, ports, modules,
   configuration keys and prose phrase that once kept the target sound-card
   lane buildable are forbidden. The gPTP option-OFF exception does not
   extend to a dormant PCM capture/playback ring.
H. retired HOST-PLANE surface: exact target-driver, memory-ring, descriptor-
   tree and launch/config carriers are forbidden. Generic ``driver`` and
   ``DMA`` words remain legal because verification drivers and unrelated bus
   engines exist; the semantic names of the removed product plane do not.

``--selftest`` builds pristine scratch git trees (with the git environment
scrubbed, so a hook's GIT_DIR cannot redirect the fixtures at the real
repository) and proves: every term in the table is caught on its own; a term
planted in a generated .svg is caught (generated outputs are scanned); the
protected product document rejects embedded and host-tooling spellings;
deleting that document fails; each option token bites, including the
aligned-spaces and tab spellings; the
parsed YAML arm bites through key case, a custom tag and a self-referential
anchor; the host-tooling allowlist suppresses the WHOLE triplet family in
either case and still cannot launder a second term on the same line; the
door is exempt at its home and caught away from it; a missing/unreadable
inventory fails rather than counting zero; and the clean control stays clean.
The anchored rule stands clean in each file's form, and each dropped,
reworded or reordered sentence and each deleted rule file fails. Each
sentence negated, glued, quoted, emphasised, struck, re-cased or prefixed
with an allowlisted triplet in place fails, and so does the rule in a
comment, a fence or a hiding element, or in a quote joined to the paragraph
above it. A soft core put on an SoC FPGA in the rule's own words, a respelled
sentence on another line and a second term on a rule line are each caught;
the sentences in another file, in code, in a generated .svg and in the
protected product page are caught; and a separated ``linux`` path token is
caught while a word that merely embeds it stays clean. Further, a term
planted in a generated .svg is caught (generated outputs are scanned); every
runtime token and exact target-OS path is caught; every build-configuration
symbol namespace is caught, on a neutral path and on the file name alone,
while a lower-case assignment stays clean; the container-image fixture is
masked at its own file and nowhere else; the exact workstation PHC
probe stays legal but cannot launder another target path; every retired
sound- and host-plane-surface token is caught; every retired product-path
class bites even with clean or binary contents, while near-miss and
host-tooling paths stay clean; each option token bites, including the
aligned-spaces and tab spellings; the parsed config arm bites through key
case, a custom tag, a self-referential anchor, an upper-case or templated
suffix and a JSON file; the host-tooling allowlist suppresses the WHOLE
triplet family in either case and still cannot launder a second term on the
same line or a term glued to the triplet; the door is exempt at its home and
caught away from it; a missing, EMPTY, all-excluded or unreadable inventory
fails rather than counting zero; and the clean control stays clean.
"""
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from typing import Any

try:
    import yaml
except ImportError:  # the YAML class is load-bearing; refuse to run blind
    yaml = None

ROOT = pathlib.Path(__file__).resolve().parent.parent
#: Derived, never mirrored: renaming or moving this file must not silently
#: stop excluding it (its policy tables would then find this gate itself).
SELF = pathlib.Path(__file__).resolve().relative_to(ROOT).as_posix()

#: The verification-only door's one code home, plus the gate that proves
#: launch recipes never carry it.
OPTION_HOMES = ("sw/litex/milan_soc.py", "sw/builder/test_builder.py")

#: Product-facing architecture must never imply another runtime. This class
#: intentionally uses substring matching. It catches names such as vmlinux,
#: and it does not inherit host-tooling exemptions.
PRODUCT_DOCS = ("docs/overview/FULL_FPGA_SOLUTION.md",)
PRODUCT_TERM_RE = re.compile("linux", re.IGNORECASE)

#: Class A: NFR-SCOUT-02 as the owner amended it on 2026-12-23, in its three
#: paragraphs. Each image has one control host, and only the hard ARM core of
#: a qualified SoC FPGA may run an operating system. Two of the sentences must
#: name that system, so the gate anchors the rule's whole text, not the word.
HOSTED_RULE = (
    ("No SoC FPGA image may instantiate VexiiRiscv.",
     "Every soft core and MCU-class host MUST run bare metal.",
     "FPGA-only products permit only bare-metal control."),
    ("Only a hard ARM application processor on a qualified SoC FPGA may run "
     "the Linux control host.",
     "Hosted code MUST stay outside this repository."),
    ("Zynq's sole control host MUST be the Linux control host (milan-ctrld on "
     "the hard Cortex-A9 via CHI/UIO).",
     "Missed timing blocks release."),
)
#: The one term the rule's sentences may carry, and only where they stand.
HOSTED_RULE_TERM = "Linux"
RULE_SENTENCES = tuple(sentence for paragraph in HOSTED_RULE for sentence in paragraph)
TERM_SENTENCES = tuple(sentence for sentence in RULE_SENTENCES if HOSTED_RULE_TERM in sentence)

#: The fixed words around the rule in two of its files.
REQUIREMENTS_LEAD = "Each image has one control host (NFR-SCOUT-02, owner decision of 2026-12-23)."
REGISTER_ROW = "| NFR-SCOUT-02 | "
REGISTER_TAIL = "These seven sentences are the owner's decision of 2026-12-23."


def hosted_rule_forms(paragraphs: tuple[tuple[str, ...], ...]) -> dict[str, tuple[tuple[str, ...], bool]]:
    """How each rule file states `paragraphs`: its lines, in order, and whether
    each is a whole line (True) or the start of one (False, the register row).

    CHANGELOG.md quotes each paragraph, one sentence a line. REQUIREMENTS.md
    makes each a list item, the first after the lead sentence. The register
    opens the NFR-SCOUT-02 row's cell with all seven, then its tail.
    """
    quote = []
    for paragraph in paragraphs:
        quote += ([""] if quote else []) + ["> " + sentence for sentence in paragraph]
    items = ((REQUIREMENTS_LEAD,) + paragraphs[0],) + paragraphs[1:]
    listed = [("  " if index else "- ") + sentence
              for item in items for index, sentence in enumerate(item)]
    row = REGISTER_ROW + " ".join([s for p in paragraphs for s in p] + [REGISTER_TAIL])
    return {"CHANGELOG.md": (tuple(quote), True),
            "REQUIREMENTS.md": (tuple(listed), True),
            "docs/reference/FR_NFR.md": ((row,), False)}


HOSTED_RULE_FORMS = hosted_rule_forms(HOSTED_RULE)
HOSTED_RULE_FILES = tuple(HOSTED_RULE_FORMS)

#: A fence line opens or closes fenced code.
FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
#: Raw HTML that hides or strikes what it encloses.
HIDING_TAG_RE = re.compile(r"<(/?)(?:s|del|strike|details)\b[^>]*>", re.IGNORECASE)


def live_lines(lines: list[str]) -> list[bool]:
    """Per line, whether the page shows it as plain live text: outside fenced
    code, an HTML comment and any element that hides or strikes it. A line
    that opens or closes one of them is not live either."""
    live, fence, comment, hidden = [], "", False, 0
    for line in lines:
        mark = FENCE_RE.match(line)
        if fence:
            live.append(False)
            if mark and mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence):
                fence = ""
            continue
        opens = "<!--" in line
        tags = HIDING_TAG_RE.findall(line)
        live.append(not (mark or comment or opens or hidden or tags))
        fence = mark.group(1) if mark else ""
        if comment or opens:
            comment = "-->" not in (line.rsplit("<!--", 1)[1] if opens else line)
        hidden = max(0, hidden + sum(-1 if close else 1 for close in tags))
    return live


def opens_block(lines: list[str], index: int, first: str) -> bool:
    """Whether the rule at line `index` starts its own Markdown block, so that
    no emphasis or strike opened on an earlier line can reach into it."""
    before = lines[index - 1] if index else ""
    return (not before.strip() or first.startswith("- ")
            or (first.startswith("|") and before.startswith("|")))


def hosted_rule_spans(path: str, text: str) -> dict[int, int] | None:
    """Where the rule file `path` states the rule in its form, live on the
    page: each line index of the first such statement, mapped to the length
    of the rule's text from the line start. None when no statement is."""
    declared, whole = HOSTED_RULE_FORMS[path]
    lines = text.splitlines()
    live = live_lines(lines)
    for start in range(len(lines) - len(declared) + 1):
        rows = list(zip(range(start, start + len(declared)), declared))
        if (all(states(lines[n], want, whole) and (live[n] or not want) for n, want in rows)
                and opens_block(lines, start, declared[0])):
            return {n: len(want) for n, want in rows if want}
    return None


def states(line: str, want: str, whole: bool) -> bool:
    """Whether `line` states the declared line `want`: all of it, or its start."""
    return line.rstrip() == want if whole else line.startswith(want)


def mask_hosted_rule(line: str, span: int) -> str:
    """`line` with the rule's term removed from its first `span` characters,
    the rule's own text there. The rest of the line stays in the probe."""
    return line[:span].replace(HOSTED_RULE_TERM, "") + line[span:]


def hosted_rule_findings(path: str, text: str, spans: dict[int, int] | None) -> list[str]:
    """Class A: the rule file `path` does not state the rule in its form."""
    if spans is not None:
        return []
    return [f"{path}: [A] approved NFR-SCOUT-02 rule missing, reworded, hidden "
            f"or out of place: {first_unstated(path, text)} (the rule is "
            f"anchored; change it in this gate's HOSTED_RULE with the owner's "
            f"approval)"]


def first_unstated(path: str, text: str) -> str:
    """The first declared line `path` does not state live, for the finding."""
    declared, whole = HOSTED_RULE_FORMS[path]
    lines = text.splitlines()
    live = live_lines(lines)
    for want in filter(None, declared):
        if not any(live[n] and states(line, want, whole) for n, line in enumerate(lines)):
            return f"no live line states {want!r}"
    return "every line is stated, but not together, in order and at a block start"


#: Binary payloads: nothing greppable lives here. Generated TEXT formats
#: (.svg, .drawio) are deliberately NOT in this set.
SKIP_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".pdf",
    ".bit", ".bin", ".fbi", ".hex", ".xz", ".gz", ".zip",
    ".tar", ".7z", ".woff", ".woff2", ".ttf", ".otf", ".eot", ".vcd",
    ".fst", ".wav", ".mp3", ".mp4", ".dcp",
}

#: Class T: the retired stack, one token per row. Word-bounded and
#: case-insensitive; the appearance is the finding.
TERMS = (
    "linux", "linuxptp", "ptp4l", "phc2sys", "rootfs", "initramfs",
    "buildroot", "opensbi", "alsa", "pipewire", "aplay", "systemd",
    "udev", "devicetree", "dtb", "dtc", "dts", "dtsi", "jffs2", "mtd",
    # the same stack's boot loader, kernel images, init ramdisk, userland
    # image, flattened device-tree spellings and pseudo-filesystems
    "u-boot", "uboot", "vmlinux", "vmlinuz", "zimage", "uimage", "initrd",
    "dtbo", "fdt", "sysfs", "procfs", "busybox",
)
# Underscore is a separator for policy tokens. A word-bound expression would
# miss spellings such as an ALSA-prefixed identifier because Python treats
# `_` as a word character.
TERM_RE = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(
    re.escape(term) for term in sorted(TERMS, key=len, reverse=True))
    + r")(?![A-Za-z0-9])", re.IGNORECASE)
#: multi-word spellings the word-bound row above cannot carry
PHRASE_RE = re.compile(r"device.?tree", re.IGNORECASE)

#: Class R: target-only runtime/service names and OS surfaces which do not
#: all belong in the older stack vocabulary above. Keep the service names
#: explicit: ``statd`` catches a standalone legacy spelling, while the
#: longer spelling makes ``milan-statd`` an independently self-tested policy
#: token rather than an accidental substring consequence.
RUNTIME_TERMS = (
    "gptp2csr", "milan-statd", "statd", "kernel", "napi", "skb",
    "ethtool", "devmem", "arecord", "userspace", "user-space",
    "userland", "user-land", "kernelspace", "insmod", "modprobe", "dmesg",
    "netlink", "milan.service",
    "target shell", "target filesystem", "background service",
    "target background process", "software gPTP owner",
    "retired software owner", "retired software agents",
    "host boot profile", "host boot chain", "host boot chains",
    "software process", "shared-service", "bulk/timing service path",
    "target-side process", "software packet service",
    "secondary management socket",
    "retired software", "retired software clock-owner", "software fallback owner",
    "retired software-owner test", "software media owner",
    "software pairing race", "retired host-media", "retired host route",
    "old software", "retired CLKV", "tu lease",
    "lease was taken or lapsed", "AS_PATH software-publication",
)
RUNTIME_RE = re.compile(
    r"(?<![A-Za-z0-9])(" + "|".join(re.escape(term) for term in
                       sorted(RUNTIME_TERMS, key=len, reverse=True))
    + r")(?![A-Za-z0-9])", re.IGNORECASE)
# A shell into the target's OS is the retired runtime whatever it then runs:
# ``devmem`` alone caught ``ssh root@board devmem ...`` and let
# ``ssh root@board cat x`` through. Options and their values between ``ssh``
# and the login (``-p 2222``) are the same spelling.
REMOTE_ROOT_SHELL_RE = re.compile(
    r"(?<![A-Za-z0-9])ssh\s+(?:[^@\s]+\s+)*?root@", re.IGNORECASE)

#: Class S: exact remnants of the retired target-audio lane. These are
#: semantic carriers rather than a generic ban on audio words: fabric AAF
#: receive/render, I2S/TDM and sample processing remain product functionality.
#: Every PCM ring in this tree belonged to the removed host capture/playback
#: surface, so that phrase is part of the policy too.
RETIRED_SOUND_SURFACES = (
    "SOUND_CARD_P", "sound_card", "AAF_PLAYBACK_P", "AAF_PB_STREAMS_P",
    "--pcm-ring", "--aaf-playback", "KL_pcm_tx", "KL_pcm_ring_bram",
    "m_axis_pcm", "playback_rings", "PCMRingNxN", "PCM ring", "PCM-ring",
    "pcm_ring", "sound-card",
    "host audio", "audio-host", "host PCM", "host-capture", "host capture",
    "host-playback", "host playback",
    # the retired target sound-card driver module, both spellings
    "snd-kl-milan", "snd_kl_milan",
)
SOUND_SURFACE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:" + "|".join(
        re.escape(term) for term in
        sorted(RETIRED_SOUND_SURFACES, key=len, reverse=True))
    + r")(?![A-Za-z0-9])",
    re.IGNORECASE)
#: Pseudo-filesystem, configuration and module roots of the retired target OS.
#: ``/sys`` is the whole tree, not only ``/sys/class/net``: an attribute under
#: any other bus is the same target surface, and so is any ``/etc`` entry.
TARGET_OS_PATHS = ("/proc", "/sys", "/etc", "/lib/modules", "/dev/mem",
                   "/dev/ptp")
# A pseudo-filesystem/device root is a path COMPONENT, never a prefix of a
# repository name. The delimiter lookahead admits a child slash, end of line,
# or punctuation surrounding a literal path, while refusing `/processor` and
# `scripts/processor_*`.
_PATH_COMPONENT_END = r"(?=/|$|[\s'\"`<>(){}\[\],;:.!?=#|])"
TARGET_OS_PATH_RE = re.compile(
    "(" + "|".join(re.escape(path) + _PATH_COMPONENT_END
                   for path in TARGET_OS_PATHS)
    + ")", re.IGNORECASE)
TARGET_OS_DEVICE_RE = re.compile(
    r"/dev/ptp(?:N|[0-9]+)" + _PATH_COMPONENT_END, re.IGNORECASE)

# A developer workstation may compare captured CRF to its own PHC, and the
# yosys allocator test names the workstation's own ``/etc/hosts`` as the
# non-library file a loader once accepted. Both are #259's explicit
# host-tooling non-goal, not a product runtime. Mask only the literal spelling
# in its one tracked tool; a second target path on the same line must still
# fail.
# dev's CI contract self-test names a generic container image in ONE synthetic
# job fixture (#293, scripts/ci_events.py). That is a placeholder registry tag,
# not a retired userland: mask the exact fixture spelling in its one file so
# the term stays banned everywhere else, including a bare `busybox` elsewhere
# in that same file. Renaming the fixture image on dev retires this entry.
# #504 selects this SDK as a verification tool under #259's host-tooling
# non-goal. These literals identify that tool and its relocation receipt.
# Only the two installer files may carry them; no global triplet expansion,
# whole-line exemption or product-document allowance follows from this mask.
SDK_IDENTITY_MASK = (
    r"(?<![A-Za-z0-9_./-])(?:riscv32-buildroot-linux-gnu|"
    r"share/buildroot/sdk-location)(?![A-Za-z0-9_./-])"
)
# #532, under #376's host-tooling decision: the act runner's isolated replay
# slots run their dockerd and NAT uplink as transient units of the BUILD
# HOST's service manager and place containers through its cgroup driver. The
# runner must name that host executable and dockerd option value, and its
# self-test pins both argvs. Mask each literal only on its exact source line
# in the runner (text before, literal, text after); its prose, any other
# context or file and the product documents still refuse the term.
ACT_SLOT_TERM_CONTEXTS = (
    ('    "dockerd", "ip", "nft", "nsenter", "pasta", "systemctl", "',
     "systemd-run", '", "touch",'),
    ('        require_tool("', "systemd-run", '"),'),
    ('        if tool == "', "systemd-run", '":'),
    ('            "/usr/bin/', "systemd-run",
     '", "--unit=milan-act-slot-2-net.service", "--collect",'),
    ('            "/usr/bin/', "systemd-run",
     '", "--unit=milan-act-slot-2-dockerd.service", "--collect",'),
    ('        "native.cgroupdriver=', "systemd", '",'),
    ('            "--exec-opt", "native.cgroupdriver=', "systemd", '",'),
)
ACT_SLOT_TERM_MASK = re.compile("|".join(
    f"(?<=^{re.escape(before)}){re.escape(literal)}(?={re.escape(after)}$)"
    for before, literal, after in ACT_SLOT_TERM_CONTEXTS))
# #737 round 2: exact public host package identities in the two image locks.
# Quoted values are literal and file-pinned; product prose stays unmasked.
CI_IMAGE_LOCK_LITERALS = (
    '"binutils-x86-64-linux-gnu"',
    '"binutils-x86-64-linux-gnu_2.42-4ubuntu2.10_amd64.deb"',
    '"cpp-13-x86-64-linux-gnu"',
    '"cpp-13-x86-64-linux-gnu_13.3.0-6ubuntu2~24.04.1_amd64.deb"',
    '"cpp-x86-64-linux-gnu"',
    '"cpp-x86-64-linux-gnu_4%3a13.2.0-7ubuntu1_amd64.deb"',
    '"g++-13-x86-64-linux-gnu"',
    '"g++-13-x86-64-linux-gnu_13.3.0-6ubuntu2~24.04.1_amd64.deb"',
    '"g++-x86-64-linux-gnu"',
    '"g++-x86-64-linux-gnu_4%3a13.2.0-7ubuntu1_amd64.deb"',
    '"gcc-13-x86-64-linux-gnu"',
    '"gcc-13-x86-64-linux-gnu_13.3.0-6ubuntu2~24.04.1_amd64.deb"',
    '"gcc-x86-64-linux-gnu"',
    '"gcc-x86-64-linux-gnu_4%3a13.2.0-7ubuntu1_amd64.deb"',
    (
        '"https://archive.ubuntu.com/ubuntu/pool/main/b/binutils/binutils-x86-64-linux-gnu_2.42-4ub'
        'untu2.10_amd64.deb"'
    ),
    (
        '"https://archive.ubuntu.com/ubuntu/pool/main/g/gcc-13/cpp-13-x86-64-linux-gnu_13.3.0-6ubun'
        'tu2~24.04.1_amd64.deb"'
    ),
    (
        '"https://archive.ubuntu.com/ubuntu/pool/main/g/gcc-13/g++-13-x86-64-linux-gnu_13.3.0-6ubun'
        'tu2~24.04.1_amd64.deb"'
    ),
    (
        '"https://archive.ubuntu.com/ubuntu/pool/main/g/gcc-13/gcc-13-x86-64-linux-gnu_13.3.0-6ubun'
        'tu2~24.04.1_amd64.deb"'
    ),
    (
        '"https://archive.ubuntu.com/ubuntu/pool/main/g/gcc-defaults/cpp-x86-64-linux-gnu_13.2.0-7u'
        'buntu1_amd64.deb"'
    ),
    (
        '"https://archive.ubuntu.com/ubuntu/pool/main/g/gcc-defaults/g++-x86-64-linux-gnu_13.2.0-7u'
        'buntu1_amd64.deb"'
    ),
    (
        '"https://archive.ubuntu.com/ubuntu/pool/main/g/gcc-defaults/gcc-x86-64-linux-gnu_13.2.0-7u'
        'buntu1_amd64.deb"'
    ),
    '"https://archive.ubuntu.com/ubuntu/pool/main/l/linux/linux-libc-dev_6.8.0-147.147_amd64.deb"',
    '"https://archive.ubuntu.com/ubuntu/pool/main/u/util-linux/uuid-dev_2.39.3-9ubuntu6.6_amd64.deb"',
    '"https://github.com/cli/cli/releases/download/v2.102.0/gh_2.102.0_linux_amd64.tar.gz"',
    '"https://github.com/zachjs/sv2v/releases/download/v0.0.12/sv2v-Linux.zip"',
    '"https://nodejs.org/dist/v22.23.3/node-v22.23.3-linux-x64.tar.xz"',
    '"linux-libc-dev"',
    '"linux-libc-dev_6.8.0-147.147_amd64.deb"',
    '"linux/amd64"',
    '"util-linux"',
    '"sources/gh_2.102.0_linux_amd64.tar.gz"',
    '"sources/node-v22.23.3-linux-x64.tar.xz"',
    # #737 round 3: retained package URLs and the pinned host parser.
    (
        '"https://snapshot.ubuntu.com/ubuntu/20261014T000000Z/pool/main/b/binutils/binutils-x86'
        '-64-linux-gnu_2.42-4ubuntu2.10_amd64.deb"'
    ),
    (
        '"https://snapshot.ubuntu.com/ubuntu/20261014T000000Z/pool/main/g/gcc-13/cpp-13-x86-64-'
        'linux-gnu_13.3.0-6ubuntu2~24.04.1_amd64.deb"'
    ),
    (
        '"https://snapshot.ubuntu.com/ubuntu/20261014T000000Z/pool/main/g/gcc-defaults/cpp-x86-'
        '64-linux-gnu_13.2.0-7ubuntu1_amd64.deb"'
    ),
    (
        '"https://snapshot.ubuntu.com/ubuntu/20261014T000000Z/pool/main/g/gcc-13/g++-13-x86-64-'
        'linux-gnu_13.3.0-6ubuntu2~24.04.1_amd64.deb"'
    ),
    (
        '"https://snapshot.ubuntu.com/ubuntu/20261014T000000Z/pool/main/g/gcc-defaults/g++-x86-'
        '64-linux-gnu_13.2.0-7ubuntu1_amd64.deb"'
    ),
    (
        '"https://snapshot.ubuntu.com/ubuntu/20261014T000000Z/pool/main/g/gcc-13/gcc-13-x86-64-'
        'linux-gnu_13.3.0-6ubuntu2~24.04.1_amd64.deb"'
    ),
    (
        '"https://snapshot.ubuntu.com/ubuntu/20261014T000000Z/pool/main/g/gcc-defaults/gcc-x86-'
        '64-linux-gnu_13.2.0-7ubuntu1_amd64.deb"'
    ),
    (
        '"https://snapshot.ubuntu.com/ubuntu/20261014T000000Z/pool/main/l/linux/linux-libc-dev_'
        '6.8.0-147.147_amd64.deb"'
    ),
    '"https://github.com/mvdan/sh/releases/download/v3.11.0/shfmt_v3.11.0_linux_amd64"',
)
CI_IMAGE_LOCK_MASK = re.compile("|".join(re.escape(value) for value in CI_IMAGE_LOCK_LITERALS))
CI_IMAGE_CLIENT_URL = ('"https://download.docker.com/linux/ubuntu/dists/noble/pool/stable/amd64/'
                       'docker-ce-cli_28.0.4-1~ubuntu.24.04~noble_amd64.deb"')
TERM_MASKS = {
    "ci/image/sources.lock.json": re.compile(CI_IMAGE_LOCK_MASK.pattern + "|" + re.escape(CI_IMAGE_CLIENT_URL)),
    "ci/image/image.lock.json": CI_IMAGE_LOCK_MASK,
    # #738 comment 6163057631: OCI fields and certificate normalization.
    # Literal masks apply only to these infrastructure source files.
    "ci/image/image_archive.py": re.compile(re.escape('"rootfs"')),
    "ci/image/normalize.py": re.compile(r'"/etc/ssl/certs/java/cacerts"|"/etc"'),
    "ci/image/privacy_selftest.py": re.compile(r'"linux/amd64"|"linux"|"rootfs"'),
    "docs/testing/CI_IMAGE.md": re.compile(
        r"(?<=Use )Linux(?= x86-64, Docker, BuildKit and Python 3\.12\.)"),
    "scripts/act_ci.py": ACT_SLOT_TERM_MASK,
    "scripts/ci_events.py": re.compile(r'"image":\s*"busybox"'),
    "scripts/ci_rv32_sdk.py": re.compile(
        SDK_IDENTITY_MASK + r'|\("Linux", "x86_64"\)'),
    "scripts/ci_rv32_sdk_selftest.py": re.compile(SDK_IDENTITY_MASK),
    # #517's host-tool decision: only the suite runner's workstation
    # subreaper contract, platform check and refusal, in their code homes.
    # Mask the token, never a whole line: appended policy text stays visible.
    "tb/verilator/milan_dp/sim_pool.py": re.compile(
        r'(?<=Every leg is its own session and process group, reading /dev/null\. )Linux(?![A-Za-z0-9])'
        r'|(?<=""")Linux(?= subreaper: orphaned grandchildren stay ours to kill and reap\.)'
        r'|(?<=if not sys\.platform\.startswith\(")linux(?="\):)'
        r'|(?<=raise OSError\("sim_pool requires )Linux(?= child-subreaper support"\))'),
    "tb/verilator/milan_dp/test_sim_pool.py": re.compile(
        r'(?<=than a leg takes to start, at every such check, to go unseen\. )Linux(?= only: the)'
        r'|(?<=print\("\[FAIL\] these arms need )Linux'
        r'(?= /proc and os\.pidfd_open; nothing was run"\))'),
    "tb/verilator/milan_dp/README.md": re.compile(
        r'^Linux(?= subreaper support is required before any child starts\.)'),
}

HOST_RUNTIME_MASKS = {
    "tb/tools/crf_vs_phc.py": re.compile(r"/dev/ptp(?:N|[0-9]+)\b",
                                         re.IGNORECASE),
    "syn/yosys/malloc.sh": re.compile(r"/etc/hosts\b"),
    # #376 decision 1: the runner inspects build-host processes, never the
    # product target. Allow only its inventory root and the stat-state
    # spelling in the runner policy paragraph, not other target paths.
    # #532: slot teardown proves the slice left the build host's cgroup
    # mount; only that one root declaration is masked, not other /sys paths.
    "scripts/act_ci.py": re.compile(
        r'(?<=Path\(")/proc(?="\))'
        r'|(?<=^CGROUP_ROOT = pathlib\.Path\(")/sys(?=/fs/cgroup"\)$)'),
    # #523: exact workstation process-inventory declarations only. The
    # cancellation owner and independent fixture oracle need stable identities.
    "scripts/owned_process.py": re.compile(r'(?<=^PROC = Path\(")/proc(?="\)$)'),
    "scripts/process_test_support.py": re.compile(r'(?<=^PROC = Path\(")/proc(?="\)$)'),
    "docs/testing/CI_WORKFLOWS.md": re.compile(
        r"(?<=`)/proc(?=/<pid>/stat` state is `Z`)"),
    # #737 round 7: the build-host execution audit reads each traced build-host
    # process's record through one helper, and names the image's own directories;
    # only those two exact spellings are masked, and no other path or prose is licensed.
    "ci/image/exec_audit.py": re.compile(
        r'(?<=    return Path\(f")/proc(?=/\{pid\}/\{name\}"\)$)'
        r'|(?<=", "/sbin/", "/lib/", "/lib64/", "/opt/", ")/etc(?=/"\))'),
    # #517: inventory only the runner's own children and the process-control
    # fixtures' state. These do not license another path or unrelated prose.
    "tb/verilator/milan_dp/sim_pool.py": re.compile(
        r'(?<=children = Path\(f")/proc(?=/self/task/\{os\.getpid\(\)\}/children"\))'),
    "tb/verilator/milan_dp/test_sim_pool.py": re.compile(
        r'(?<=^arms read )/proc(?= and wait on pidfds\.)'
        r'|(?<="""Children of `ppid` that are not zombies, read from )/proc(?=\.""")'
        r'|(?<=for entry in os\.listdir\(")/proc(?="\):)'
        r'|(?<=with open\(")/proc(?=/" \+ entry \+ "/stat", "rb"\) as fh:)'
        r'|(?<=with open\(")/proc(?=/self/status"\) as fh:)'
        r'|(?<=stdin=os\.readlink\(")/proc(?=/self/fd/0"\),)'
        r'|(?<="""The runner\'s children that are alive now, read from )/proc(?=\.""")'
        r'|(?<=raw = Path\(f")/proc(?=/\{entry\}/stat"\)\.read_bytes\(\))'
        r'|(?<=children = Path\(f")/proc'
        r'(?=/self/task/\{os\.getpid\(\)\}/children"\)\.read_text\(\)\.split\(\))'
        r'|(?<="""The )/proc(?= status mask with the bits of `signals` set\.""")'
        r'|(?<=if not hasattr\(os, "pidfd_open"\) or not Path\(")/proc'
        r'(?=/self/stat"\)\.is_file\(\):)'
        # Class T already removed the host OS token, leaving two spaces.
        r'|(?<=print\("\[FAIL\] these arms need  )/proc'
        r'(?= and os\.pidfd_open; nothing was run"\))'),
}

# #744: the act slot's OOM accounting and the census
# worker bound read the BUILD HOST's memory files, never the product target's:
# the runner's mount table and its fixtures, and the census budget step's
# MemTotal, its own cgroup and each memory.max above it, in the generator, the
# workflow generated from it and its self-test. Each line is declared whole, in
# its one file. A path is masked only inside its exact line, so any other path
# or runtime word in the same file, a line with text before or after it, and the
# same line in another file or a product document are still refused.
HOST_MEMORY_READS = {
    "scripts/act_ci.py": (
        'PROC_MOUNTS = pathlib.Path("/proc/self/mounts")',
        '    "proc /proc proc rw,nosuid,nodev,noexec,relatime 0 0\\n"',
        '    "cgroup2 /sys/fs/cgroup cgroup2 rw,nosuid,nodev,noexec,relatime,nsdelegate,"',
        '        ("low 0\\nmax 0\\noom 0\\noom_kill 0\\n", "proc /proc proc rw 0 0\\n",',
        '         "no cgroup2 hierarchy at the cgroup root", "0 cgroup2 mount(s) at /sys/fs/cgroup"),',
    ),
    "scripts/ci_runtime_workflows.py": (
        'kib="$(awk \'$1 == "MemTotal:" && $3 == "kB" { print $2 }\' /proc/meminfo)"',
        'cgroup="/sys/fs/cgroup$(sed -n \'s/^0:://p\' /proc/self/cgroup)"',
        '  if [ "$cgroup" = /sys/fs/cgroup ]; then break; fi',
    ),
    ".github/workflows/rtl-fast.yml": (
        '          kib="$(awk \'$1 == "MemTotal:" && $3 == "kB" { print $2 }\' /proc/meminfo)"',
        '          cgroup="/sys/fs/cgroup$(sed -n \'s/^0:://p\' /proc/self/cgroup)"',
        '            if [ "$cgroup" = /sys/fs/cgroup ]; then break; fi',
    ),
    "scripts/ci_gate_workflows_selftest.py": (
        '    for real, planted, count in (("/proc/meminfo", root / "meminfo", 1),',
        '                                 ("/proc/self/cgroup", root / "self-cgroup", 1),',
        '                                 ("/sys/fs/cgroup", root / "sys", 2)):',
    ),
}


def declared_line_mask(lines: tuple[str, ...]) -> str:
    """Each target path in each declared line, bound to the whole line around it."""
    return "|".join(
        f"(?<=^{re.escape(line[:m.start()])}){re.escape(m.group(0))}(?={re.escape(line[m.end():])}$)"
        for line in lines for m in TARGET_OS_PATH_RE.finditer(line))


def with_declared_lines(masks: dict[str, re.Pattern], declared: dict[str, tuple[str, ...]]) -> dict[str, re.Pattern]:
    """`masks`, each declared file's expression extended by its declared lines."""
    merged = dict(masks)
    for path, lines in declared.items():
        known = merged.get(path)
        merged[path] = re.compile(("" if known is None else known.pattern + "|") + declared_line_mask(lines))
    return merged


HOST_RUNTIME_MASKS = with_declared_lines(HOST_RUNTIME_MASKS, HOST_MEMORY_READS)

# Class H: concrete names and phrases that carried the removed target host
# plane. These are deliberately more specific than generic ``DMA`` or
# ``driver``, which remain valid vocabulary for verification and buses. In
# particular, an upstream CPU wrapper's ``with_dma``/``with_coherent_dma``
# attribute names its dedicated memory attachment; only the removed product
# option spellings and engines below are policy carriers.
RETIRED_HOST_SURFACES = (
    "RingDMAReader", "RingDMAWriter", "RingDMA", "WishboneDMA", "RxSteer",
    "MilanDMA", "MilanDebug",
    "milan_dma_wrapper", "milan_top", "hostplane", "host_plane", "kl-eth",
    "milan-nic", "milan_nic",
    "rx_queues", "hs_page_bytes", "--with-dma",
    "--coherent-dma", "--all-blocks", "DMA ring", "DMA-ring", "dma_ring",
    "Ring DMA", "ring-DMA", "NIC DMA", "NIC TX DMA", "network DMA",
    "Direct DMA", "packet DMA", "TX-DMA", "RX-DMA", "DMA/MAC",
    "DMA coherency", "DMA consumer",
    "DMA engine", "DMA engines", "DMA lane", "DMA lanes", "DMA path",
    "DMA paths", "DMA descriptor", "DMA descriptors", "DMA queue",
    "DMA queues", "DMA control", "AXIS-to-DMA", "AXIS to DMA",
    "AXIS→DMA", "AXIS↔DMA", "RX steering", "TX descriptor ring",
    "descriptor ring", "descriptor-ring", "descriptor_ring",
    "TX ring", "NIC queue", "NIC queues", "host queue", "host queues",
    "host plane", "host-plane", "host software", "CPU packet",
    "CPU data plane", "packet-data ABI", "packet-data boundary",
    "to/from the CPU", "stack working set",
    "software-facing media sink", "software-facing media buffer",
    "software-facing pool", "processor consumer", "target software queue",
    "packet rings", "packet data masters", "timestamp writer",
    "rx_axis_to_dma",
    "dma_tx_cdc", "dma_rx_cdc", "dma_ts_cdc", "dma_pcm_cdc",
    "dma-tx", "dma-rx", "dma-ts", "DMA-done", "simple-mode DMA",
    "strip_probes", "--strip-probes", "no_rx_rsc", "--no-rx-rsc",
    "legacy_ring", "--legacy-ring", "RX_BD", "TX_BD", "hsplit",
    "--rx-queues", "--hs-page-bytes", "header split", "header-split",
    "page pool", "page-pool", "page_pool", "BD ring", "BD-ring", "bd_ring",
    "driver ABI", "driver-ABI", "driver visible", "driver-visible",
)
HOST_SURFACE_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:" + "|".join(
        re.escape(term) for term in
        sorted(RETIRED_HOST_SURFACES, key=len, reverse=True))
    + r")(?![A-Za-z0-9])",
    re.IGNORECASE)
# These abbreviations are host offload names only in upper-case prose. Keep the
# matcher case-sensitive so ordinary short variables (for example a row-source
# count named ``rsc`` in a mapping test) do not become policy violations.
HOST_OFFLOAD_RE = re.compile(r"(?<![A-Za-z0-9])(?:RSC|TSO|GRO)(?![A-Za-z0-9])")
# Kernel network-device operation callbacks are an entire target-driver API
# family.  Gate the namespace, not only the one callback spelling found by the
# #259 audit, so renaming the retained example cannot reopen the same surface.
TARGET_DRIVER_CALLBACK_RE = re.compile(
    r"(?<![A-Za-z0-9])ndo_[a-z0-9_]+(?![A-Za-z0-9])", re.IGNORECASE)
# The retired target driver module's own name, in its lower-case module
# spelling only: this tree's RTL and bench names carry the upper-case ``KL_``
# prefix (``KL_eth_tx_reset_model`` is a live bench), and ``kl-eth`` above
# already refuses the hyphenated spelling in either case. Case-sensitive for
# the same reason HOST_OFFLOAD_RE is; used for content and for paths.
RETIRED_DRIVER_MODULE_RE = re.compile(
    r"(?<![A-Za-z0-9])kl_eth(?![A-Za-z0-9])")

#: Issue #259 non-goal: the host-side tooling a developer builds WITH is not
#: a product path. Three families qualify, and ONLY these three families are
#: suppressed, nothing wider:
#:   * the cross toolchain, whose TRIPLET names the toolchain's libc - the
#:     whole triplet-prefixed tool name, because the tree drives `-ld` and
#:     `-objcopy` from the same triplet as `-gcc` and one exemption cannot
#:     cover one binary and refuse its siblings;
#:   * the pinned sv2v release asset, whose file name carries the host OS the
#:     binary runs on (the CI jobs and the install recipes must be able to
#:     name the artifact they download);
#:   * the draw.io export User-Agent platform token embedded in a rendered
#:     .svg/.drawio. DOC_GENERATION.md says "edit the master, never the
#:     render", so this token is unfixable by hand and the next export
#:     re-plants it - it records which host ran the exporter, never a
#:     product path.
#: Case-insensitive, because a Makefile spells the same triplet in upper case.
#: Suppression is a MASK, not a line skip: a second, unmasked occurrence on
#: the same line still fires, which the selftest proves for all three.
#: The triplet mask ends in a TOOL NAME from the closed list below, at a token
#: boundary. An open ``-[a-z0-9.+_]+`` tail once consumed whatever was glued
#: to the triplet, so ``riscv64-linux-rootfs.img`` was laundered whole; a
#: triplet followed by anything but a toolchain binary is scanned as the
#: retired term it carries.
HOST_TOOLCHAIN_TOOLS = (
    "gcc", "g++", "c++", "cpp", "ld", "ld.bfd", "ld.gold", "as", "ar", "nm",
    "objcopy", "objdump", "ranlib", "readelf", "size", "strings", "strip",
    "gdb", "addr2line", "gcov", "elfedit", "c++filt",
)
ALLOWED_HOST_TOOLING = (
    r"riscv(?:32|64)-linux(?:-gnu)?-(?:" + "|".join(
        re.escape(tool) for tool in
        sorted(HOST_TOOLCHAIN_TOOLS, key=len, reverse=True))
    + r")(?![A-Za-z0-9_+.])",
    r"sv2v-Linux(?:\.zip)?",
    r"\(X11; Linux [A-Za-z0-9_]+\)")
TRIPLET_RE = re.compile("|".join(ALLOWED_HOST_TOOLING), re.IGNORECASE)


#: Class K: the retired stack's BUILD CONFIGURATION vocabulary. A kernel or
#: Buildroot defconfig is a target-Linux artifact whose own text need not name
#: the stack at all - `CONFIG_PTP_1588_CLOCK=y` on a neutral path such as
#: `configs/milan_defconfig` carried no class-T term and no retired path, so
#: the tree could reacquire a kernel configuration through a gate that only
#: watched vocabulary and paths. The symbol namespaces are the finding.
#: Case-sensitive: Kconfig symbols are upper-case by construction, so an
#: ordinary lower-case `config_word = y` assignment is not a match.
KCONFIG_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    r"CONFIG_[A-Z0-9_]+\s*(?:=|:=)\s*[ymn](?![A-Za-z0-9_])"
    r"|# CONFIG_[A-Z0-9_]+ is not set"
    r"|BR2_[A-Z0-9_]+"
    r"|defconfig"
    r")")

def _path_term_re(terms):
    """Build a path-token matcher where '-' and '_' are separators.

    ``\b`` treats an underscore as part of a word, which would let a retired
    name hide in paths such as ``rootfs_overlay`` or ``milan_statd.service``.
    Conversely, alphanumeric embedding such as ``microkernel`` is a clean
    near-miss and must not be rejected.
    """
    alternatives = "|".join(
        re.escape(term) for term in sorted(terms, key=len, reverse=True))
    return re.compile(r"(?<![A-Za-z0-9])(" + alternatives
                      + r")(?![A-Za-z0-9])", re.IGNORECASE)


#: Class P: path names are input too. These are deliberately concrete
#: product-path families, not a generic rejection of words such as "driver"
#: anywhere in the repository (testbench drivers remain legitimate).
RETIRED_PATH_CLASSES = (
    ("target-os-tree", _path_term_re((
        "linux", "kernel", "rootfs", "initramfs", "buildroot", "opensbi",
        "devicetree", "device-tree", "device_tree", "dts", "dtsi", "dtb",
        "dtc", "jffs2", "mtd", "napi", "skb",
        "u-boot", "uboot", "vmlinux", "vmlinuz", "zimage", "uimage",
        "initrd", "sysroot", "dtbo", "fdt", "sysfs", "procfs",
        "defconfig",
    ))),
    ("target-service", _path_term_re((
        "linuxptp", "ptp4l", "phc2sys", "gptp2csr", "milan-statd",
        "statd", "systemd", "udev", "ethtool", "devmem", "init.d",
        "insmod", "modprobe",
    ))),
    # a service unit file is the target init system's surface whatever its
    # stem: `sw/milan.service` carried clean text and a retired contract
    ("target-service-unit", re.compile(r"\.service$", re.IGNORECASE)),
    ("host-audio-plane", _path_term_re((
        "alsa", "pipewire", "aplay", "arecord", "snd-kl-milan",
        "snd_kl_milan",
    ))),
    ("target-driver-tree", re.compile(r"^sw/drivers?(?:/|$)",
                                      re.IGNORECASE)),
    ("target-driver-module", RETIRED_DRIVER_MODULE_RE),
    ("target-host-plane", _path_term_re((
        "hostplane", "host_plane", "milan-nic", "milan_nic", "kl-eth",
        "milan_dma_wrapper",
        "milan_top", "ring-dma", "ring_dma", "ring-bd", "ring_bd",
        "ring-tx", "ring_tx", "ring-writeback", "ring_writeback",
        "rx-steer", "rx_steer", "tx-bd", "tx_bd", "dma-bus",
        "dma_bus", "tx-sf", "tx_sf",
    ))),
    # the trees #259 deleted outright, by their exact roots: the board
    # bring-up harness, the block-design bring-up scripts, the PCM
    # capture/playback benches and the PCM ring test. A path-only restoration
    # with clean contents was caught only through what the files said.
    ("deleted-tree", re.compile(
        r"^(?:harness|bd)(?:/|$)|^tb/verilator/pcm_[^/]*(?:/|$)"
        r"|^sw/litex/test_pcm_ring\.py$", re.IGNORECASE)),
)

#: Class O: retired option tokens. The separator run is `+`, not one
#: character: a column-aligned recipe and a tab-indented Makefile body carry
#: the same token and must not walk past the gate.
OPT_RE = re.compile(r"--sound-card\b|--flashboot[ =\t]+(?:full|kernel)\b")
DOOR_RE = re.compile(r"--no-fabric-gptp\b")


def git_env() -> dict[str, str]:
    """`git -C <root>` must mean the repo AT root, never an inherited one.

    Every hook, ``git rebase --exec`` and ``git bisect run`` exports GIT_DIR /
    GIT_INDEX_FILE / GIT_WORK_TREE. Inheriting them makes the selftest's
    ``git init`` a no-op and points its ``git add -A`` at the real
    repository's index.
    """
    return {k: v for k, v in os.environ.items()
            if not k.startswith(("GIT_DIR", "GIT_INDEX", "GIT_WORK_TREE",
                                 "GIT_OBJECT", "GIT_COMMON_DIR"))}


def inventory(root: pathlib.Path) -> tuple[list[str], list[str]]:
    """Return tracked first-party text files and all eligible path names."""
    try:
        # -z: NUL-separated and UNQUOTED. Without it git C-quotes any path
        # holding a non-ASCII byte ("caf\303\251.md"), the scanner then opens
        # a path that does not exist, and a file no edit can reach becomes a
        # permanent "[inventory] unreadable" finding.
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-sz"],
            capture_output=True, text=True, check=True, env=git_env())
    except (subprocess.CalledProcessError, OSError) as exc:
        raise InventoryError(f"git ls-files failed: {exc}")
    files = []
    paths = []
    for record in out.stdout.split("\0"):
        if not record:
            continue
        meta, _, path = record.partition("\t")
        mode = meta.split(None, 1)[0]
        if mode == "160000":
            continue  # submodule gitlink
        if path.startswith("third_party/") or path == SELF:
            continue
        # Path policy is evaluated before content exclusions: a binary or
        # symlink with a retired product name is still a tracked path.
        paths.append(path)
        if mode == "120000":
            files.append(path)  # stored link text is always text, whatever suffix
            continue
        if pathlib.Path(path).suffix.lower() in SKIP_EXTS:
            continue
        files.append(path)
    if not files:
        raise InventoryError("the inventory is empty: a tree with no "
                             "first-party files is a broken scan, not a "
                             "clean one")
    return files, paths


class InventoryError(RuntimeError):
    pass


def scan_path(path: str) -> list[str]:
    """Reject retired product path families without reading their payload."""
    findings = []
    probe = TRIPLET_RE.sub("", path)
    for path_class, pattern in RETIRED_PATH_CLASSES:
        m = pattern.search(probe)
        if m:
            findings.append(
                f"{path}: [P] retired {path_class} path {m.group(0)!r}: "
                f"tracked first-party paths are part of the #259 surface")
    return findings


def scan_file(root: pathlib.Path, path: str) -> list[str]:
    """Every policy class judged against one tracked file, or the single
    finding an unreadable file earns - skipping it would certify text the
    gate never managed to read."""
    findings = []
    try:
        candidate = root / path
        # read_text follows a symlink and can leave the checkout. The tracked
        # blob is its link text, so inspect that text directly and never open
        # the destination.
        if candidate.is_symlink():
            text = os.readlink(candidate)
        else:
            text = candidate.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return [f"{path}: [inventory] unreadable ({exc}) - an unreadable "
                f"file is a finding, never a skip"]
    # The rule is found in the raw text, before any other mask could join
    # text into one of its lines.
    spans = hosted_rule_spans(path, text) if path in HOSTED_RULE_FORMS else None
    for n, line in enumerate(text.splitlines(), 1):
        # Every class is judged on every line. A `continue` here would hide
        # another class hit behind the class-T hit on the same line, so a
        # correct scrub would REVEAL a new finding and the gate could never
        # be driven green in one pass.
        probe = TRIPLET_RE.sub("", mask_hosted_rule(line, (spans or {}).get(n - 1, 0)))
        term_mask = TERM_MASKS.get(path)
        if term_mask is not None:
            probe = term_mask.sub("", probe)
        m = TERM_RE.search(probe) or PHRASE_RE.search(probe)
        if m:
            findings.append(
                f"{path}:{n}: [T] retired-stack term {m.group(0)!r}: "
                f"{line.strip()[:100]!r} (#259: the checkout is bare-metal "
                f"only; history lives in git)")
        if path in PRODUCT_DOCS:
            m = PRODUCT_TERM_RE.search(line)
            if m:
                findings.append(
                    f"{path}:{n}: [P] protected product document contains "
                    f"{m.group(0)!r}: {line.strip()[:100]!r} (the full FPGA "
                    f"solution is bare-metal only)")
        runtime_probe = probe
        runtime_mask = HOST_RUNTIME_MASKS.get(path)
        if runtime_mask is not None:
            runtime_probe = runtime_mask.sub("", runtime_probe)
        m = (RUNTIME_RE.search(runtime_probe)
             or TARGET_OS_PATH_RE.search(runtime_probe)
             or TARGET_OS_DEVICE_RE.search(runtime_probe)
             or REMOTE_ROOT_SHELL_RE.search(runtime_probe))
        if m:
            findings.append(
                f"{path}:{n}: [R] prohibited target runtime/service "
                f"surface {m.group(0)!r}: {line.strip()[:100]!r} "
                f"(#259: no target OS or retired helper-service plane)")
        m = SOUND_SURFACE_RE.search(line)
        if m:
            findings.append(
                f"{path}:{n}: [S] retired target-audio surface "
                f"{m.group(0)!r}: {line.strip()[:100]!r} "
                f"(#259: no dormant host capture/playback lane)")
        m = HOST_SURFACE_RE.search(line)
        if m is None:
            m = HOST_OFFLOAD_RE.search(line)
        if m is None:
            m = TARGET_DRIVER_CALLBACK_RE.search(line)
        if m is None:
            m = RETIRED_DRIVER_MODULE_RE.search(line)
        if m:
            findings.append(
                f"{path}:{n}: [H] retired target host-plane surface "
                f"{m.group(0)!r}: {line.strip()[:100]!r} "
                f"(#259: no dormant target driver/memory-ring contract)")
        m = KCONFIG_RE.search(line)
        if m:
            findings.append(
                f"{path}:{n}: [K] retired build-configuration symbol "
                f"{m.group(0)!r}: {line.strip()[:100]!r} "
                f"(#259: no kernel or Buildroot configuration in the tree)")
        m = OPT_RE.search(line)
        if m:
            findings.append(
                f"{path}:{n}: [O] retired option token {m.group(0)!r}: "
                f"{line.strip()[:100]!r}")
        if DOOR_RE.search(line) and path not in OPTION_HOMES:
            findings.append(
                f"{path}:{n}: [O] --no-fabric-gptp outside its code home "
                f"({', '.join(OPTION_HOMES)}): the verification-only door "
                f"is never a recipe")
    kind = config_kind(path)
    if kind is not None and yaml is not None:
        findings += scan_config(path, text, kind)
    if path in HOSTED_RULE_FORMS:
        findings += hosted_rule_findings(path, text, spans)
    return findings


#: Parsed-config suffixes, matched on the case-folded path so ``c.YAML`` and a
#: ``.yaml.in`` template are parsed like ``c.yaml``. A JSON config is read by
#: the json module: it is a YAML document too, but its own parser is the
#: contract its readers hold it to.
_YAML_SUFFIXES = (".yaml", ".yml", ".yaml.in", ".yml.in")
_JSON_SUFFIXES = (".json", ".json.in")


def config_kind(path: str) -> str | None:
    """Which parser owns this path - "yaml", "json", or None for a file the
    class-Y ownership scan does not parse at all."""
    lowered = path.lower()
    if lowered.endswith(_YAML_SUFFIXES):
        return "yaml"
    if lowered.endswith(_JSON_SUFFIXES):
        return "json"
    return None


#: False-like ownership values accepted by neither loader. The structure-only
#: fallback returns every scalar as text; SafeLoader may return bool/None/zero.
#: An empty string or an empty container is no ownership either.
_FALSE_SCALARS = {"false", "no", "off", "n", "0", "~", "null", "none",
                  "disabled", "disable", ""}


def _is_false(value):
    if value is False or value is None:
        return True
    if (isinstance(value, (int, float)) and not isinstance(value, bool)
            and value == 0):
        return True
    if isinstance(value, (list, dict)) and not value:
        return True
    return (isinstance(value, str)
            and value.strip().lower() in _FALSE_SCALARS)


def scan_config(path: str, text: str, kind: str) -> list[str]:
    """Class-Y findings from PARSING the config, so neither the spelling nor
    the case of a key can hide a false-like `fabric_gptp`. An unparseable
    file is a finding: the scan fails closed rather than certifying it."""
    def walk(node: Any, crumb: str, seen: frozenset[int]) -> list[str]:
        """Class-Y hits under one parsed node, `crumb` naming where it sat
        and `seen` breaking the cycles a self-referential anchor builds."""
        # Aliases can make a genuinely cyclic container; without this guard a
        # self-referential anchor is a RecursionError no handler catches, and
        # CI reads the resulting rc as "the gate found violations".
        if isinstance(node, (dict, list)):
            if id(node) in seen:
                return []
            seen = seen | {id(node)}
        hits = []
        if isinstance(node, dict):
            for k, v in node.items():
                # The key is matched case- and space-insensitively: spelling
                # is not a hiding place, which is the whole point of parsing.
                if (str(k).strip().lower() == "fabric_gptp"
                        and _is_false(v)):
                    hits.append(f"{path}: [Y] {crumb}fabric_gptp is false "
                                f"(parsed): the fabric plane is the one "
                                f"product owner (#259)")
                hits += walk(v, f"{crumb}{k}.", seen)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                hits += walk(v, f"{crumb}[{i}].", seen)
        return hits

    if kind == "json":
        try:
            docs = [json.loads(text)]
        except ValueError as exc:
            return [f"{path}: [Y] malformed/unscannable JSON "
                    f"({type(exc).__name__}): the ownership scan fails "
                    "closed rather than certifying an unreadable config"]
        return walk(docs[0], "", frozenset())
    try:
        docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError:
        # A custom application tag is not malformed YAML - safe_load refuses
        # it, and returning [] here would CERTIFY the file clean. Retry with
        # the structure-only loader, which reads any tag.
        try:
            docs = list(yaml.load_all(text, Loader=yaml.BaseLoader))
        except yaml.YAMLError as exc:
            return [f"{path}: [Y] malformed/unscannable YAML "
                    f"({type(exc).__name__}): the ownership scan fails "
                    "closed rather than certifying an unreadable config"]
    hits = []
    for doc in docs:
        hits += walk(doc, "", frozenset())
    return hits


def check(root: pathlib.Path = ROOT) -> tuple[list[str], int]:
    """Every finding across the tree, and how many files produced them.
    The count comes back with the findings because zero findings over zero
    files is a broken scan, not a clean tree."""
    files, paths = inventory(root)
    findings = []
    present = set(files)
    for path in PRODUCT_DOCS:
        if path not in present:
            findings.append(
                f"{path}: [P] protected product document is missing; "
                f"deletion cannot bypass the product-runtime guard")
    for path in HOSTED_RULE_FILES:
        if path not in present:
            findings.append(
                f"{path}: [A] NFR-SCOUT-02 rule file is missing; deletion "
                f"cannot drop the anchored hosted-control rule")
    for path in paths:
        findings += scan_path(path)
    for path in files:
        findings += scan_file(pathlib.Path(root), path)
    return findings, len(files)


class _Bench:
    """The fixture driver: plant a defect in a scratch tree, then judge it.

    Every arm builds a throwaway git repository holding the clean control,
    runs the real `check()` over it, and records a problem when the verdict is
    not the one the arm was written for.
    """

    def __init__(self):
        self.problems = []
        self.arms = 0
        #: `git -C <root>` must mean the repo AT root, never an inherited one.
        self.env = git_env()

    def scratch_tree(
        self,
        build: Callable[[pathlib.Path], object],
        control: bool = True,
    ) -> tuple[tempfile.TemporaryDirectory, pathlib.Path]:
        """A throwaway git tree carrying the control files and `build`'s plant."""
        d = tempfile.TemporaryDirectory(prefix="bmonly.")
        root = pathlib.Path(d.name)
        subprocess.run(["git", "-C", str(root), "init", "-q"],
                       check=True, env=self.env)
        if control:
            (root / "clean.md").write_text("The bare-metal firmware owns boot "
                                           "policy and identity.\n")
            product = root / PRODUCT_DOCS[0]
            product.parent.mkdir(parents=True)
            product.write_text(
                "The full FPGA solution uses bare-metal firmware.\n")
            for path in HOSTED_RULE_FILES:
                rule = root / path
                rule.parent.mkdir(parents=True, exist_ok=True)
                rule.write_text(hosted_rule_text(path))
        build(root)
        subprocess.run(["git", "-C", str(root), "add", "-A"],
                       check=True, env=self.env)
        return d, root

    def arm(
        self,
        name: str,
        build: Callable[[pathlib.Path], object],
        expect_hit: bool,
        needle: str | None = None,
        control: bool = True,
    ) -> None:
        """Run one fixture arm and record how its verdict differed."""
        self.arms += 1
        findings = []
        d, root = self.scratch_tree(build, control)
        try:
            findings, _ = check(root)
        except InventoryError as exc:
            findings = [f"[inventory] {exc}"]
        finally:
            d.cleanup()
        hit = bool(findings)
        text = "\n".join(findings)
        if expect_hit and not hit:
            self.problems.append(f"[{name}] planted defect not caught")
        elif expect_hit and needle and needle not in text:
            self.problems.append(f"[{name}] caught, but not by the right class: "
                                 f"wanted {needle!r} in\n{text}")
        elif not expect_hit and hit:
            self.problems.append(f"[{name}] clean fixture flagged:\n{text}")


def hosted_rule_text(path: str, paragraphs: tuple[tuple[str, ...], ...] = HOSTED_RULE) -> str:
    """The rule file `path`'s statement of `paragraphs` in its form, as a
    fixture: the register row gets the rest of a cell after the rule."""
    declared, whole = hosted_rule_forms(paragraphs)[path]
    return "\n".join(declared) + ("\n" if whole else " The rest of the row. |\n")


def _arms_control_and_terms(arm):
    """The clean control, then every class-T term and the device-tree phrase."""
    # the clean control
    arm("clean-control", lambda r: None, False)

    # T: every term in the table bites on its own, in a plain doc line
    for term in sorted(set(TERMS)):
        arm(f"term-{term}",
            lambda r, t=term: (r / "page.md").write_text(
                f"the product boots {t} at power-on\n"), True, "[T]")
    arm("term-phrase-device-tree",
        lambda r: (r / "page.md").write_text(
            "boot is described by a device tree blob\n"), True, "[T]")


def _arms_target_runtime(arm):
    """Class R: each retired runtime token, target-OS path and remote shell."""
    # R: every newly named runtime/service token and exact target-OS path
    # bites independently. Near-miss words and longer non-path strings stay
    # clean, so this is not an unbounded substring search.
    for term in sorted(set(RUNTIME_TERMS)):
        arm(f"runtime-{term}",
            lambda r, t=term: (r / "page.md").write_text(
                f"the retired target surface invokes {t}\n"), True, "[R]")
    for target_path in TARGET_OS_PATHS:
        arm(f"runtime-path-{target_path.strip('/').replace('/', '-')}",
            lambda r, p=target_path: (r / "page.md").write_text(
                f"the target opens {p}/status\n"), True, "[R]")
    arm("runtime-near-misses-clean",
        lambda r: (r / "page.md").write_text(
            "microkernel napiform skbuff ethtools nodevmemory arecorder "
            "upstatd gptp2csrx /procedure /system/network /etcetera "
            "/lib/modulesets /dev/memory\n"),
        False)
    # the whole /sys tree is the surface, not one class directory
    arm("runtime-path-sys-any-child-caught",
        lambda r: (r / "page.md").write_text(
            "the target writes /sys/bus/i2c/devices/1-0050/eeprom\n"),
        True, "[R]")
    arm("runtime-proc-prefix-clean",
        lambda r: (r / "page.md").write_text(
            "the helper lives under /processor/control\n"), False)
    arm("runtime-repository-processor-path-clean",
        lambda r: (r / "page.md").write_text(
            "see ../../scripts/processor_yosys_tops.budget\n"), False)
    arm("runtime-proc-child-caught",
        lambda r: (r / "page.md").write_text(
            "the target reads /proc/mtd\n"), True, "[R]")

    for label, punctuation in (("dot", "."), ("bang", "!"),
                               ("question", "?"), ("equals", "="),
                               ("hash", "#"), ("pipe", "|")):
        arm("runtime-path-terminal-punctuation-" + label,
            lambda r, p=punctuation: (r / "page.md").write_text(
                f"the target reads /proc{p}\n"), True, "[R]")

    def plant_host_phc(r: pathlib.Path, payload: str) -> None:
        """Write `payload` at the one host-PHC tool file the mask covers."""
        target = r / "tb" / "tools" / "crf_vs_phc.py"
        target.parent.mkdir(parents=True)
        target.write_text(payload)

    arm("runtime-host-phc-tool-allowed",
        lambda r: plant_host_phc(
            r, "probe = '/dev/ptp0'  # read-only workstation input\n"),
        False)
    arm("runtime-host-phc-generic-spelling-allowed",
        lambda r: plant_host_phc(
            r, "help = 'read a workstation /dev/ptpN clock'\n"), False)
    arm("runtime-host-phc-wrong-file-caught",
        lambda r: (r / "page.md").write_text(
            "the target opens /dev/ptp0\n"), True, "[R]")
    arm("runtime-host-phc-does-not-launder",
        lambda r: plant_host_phc(
            r, "compare /dev/ptp0 after reading /proc/status\n"),
        True, "[R]")

    def plant_host_malloc(r: pathlib.Path, payload: str) -> None:
        """Write `payload` at the one loader-test file the mask covers."""
        target = r / "syn" / "yosys" / "malloc.sh"
        target.parent.mkdir(parents=True)
        target.write_text(payload)

    arm("runtime-host-etc-hosts-tool-allowed",
        lambda r: plant_host_malloc(
            r, "# so `/etc/hosts` was accepted as a preload once\n"), False)
    arm("runtime-host-etc-hosts-wrong-file-caught",
        lambda r: (r / "page.md").write_text(
            "the target edits /etc/hosts\n"), True, "[R]")
    arm("runtime-host-etc-hosts-does-not-launder",
        lambda r: plant_host_malloc(
            r, "# `/etc/hosts` was accepted; /etc/fstab was not\n"),
        True, "[R]")
    # a shell into the target is the runtime whatever it then runs
    arm("runtime-remote-root-shell-caught",
        lambda r: (r / "page.md").write_text(
            "ssh root@board cat x\n"), True, "[R]")
    arm("runtime-remote-root-shell-with-options-caught",
        lambda r: (r / "page.md").write_text(
            "ssh -p 2222 root@192.0.2.2 reboot\n"), True, "[R]")
    arm("runtime-remote-shell-near-miss-clean",
        lambda r: (r / "page.md").write_text(
            "ssh build-host make lint\n"), False)


def _arms_cancellation_process_masks(arm):
    """#523's two exact workstation inventory lines cannot excuse product code."""
    for filename in ("scripts/owned_process.py", "scripts/process_test_support.py"):
        def _plant(root, text='PROC = Path("/proc")\n', name=filename):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        label = pathlib.Path(filename).stem
        arm(label + "-exact-context", _plant, False)
        arm(label + "-wrong-context",
            lambda r, p=_plant: p(r, 'OTHER = Path("/proc")\n'), True, "[R]")
        arm(label + "-second-path",
            lambda r, p=_plant: p(r, 'PROC = Path("/proc")\nOTHER = Path("/sys")\n'), True, "[R]")
        arm(label + "-same-line-path",
            lambda r, p=_plant: p(r, 'PROC = Path("/proc")  # /sys\n'), True, "[R]")
        arm(label + "-wrong-file",
            lambda r, p=_plant: p(r, name="scripts/other.py"), True, "[R]")
        arm(label + "-product-file",
            lambda r, p=_plant: p(r, name=PRODUCT_DOCS[0]), True, "[R]")


def _arms_act_slot_masks(arm):
    """#532's slot literals are masked only in their exact act-runner contexts."""
    runner = "scripts/act_ci.py"

    def plant(root: pathlib.Path, text: str, name: str = runner) -> None:
        """Write `text` at `name`, by default the one runner file the masks cover."""
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    # label, the exact runner line, the same literal in another runner
    # context, the literal glued to a suffix in its own context, and the class
    literals = (
        ("tool-inventory",
         '    "dockerd", "ip", "nft", "nsenter", "pasta", "systemctl", "systemd-run", "touch",\n',
         'TOOLS = ("systemd-run", "touch",\n',
         '    "dockerd", "ip", "nft", "nsenter", "pasta", "systemctl", "systemd-runner", "touch",\n',
         "[T]"),
        ("require-tool",
         '        require_tool("systemd-run"),\n',
         '        run_tool("systemd-run"),\n',
         '        require_tool("systemd-run-helper"),\n',
         "[T]"),
        ("fake-classify",
         '        if tool == "systemd-run":\n',
         '        if name == "systemd-run":\n',
         '        if tool == "systemd-runner":\n',
         "[T]"),
        ("uplink-argv",
         '            "/usr/bin/systemd-run", "--unit=milan-act-slot-2-net.service", "--collect",\n',
         '            "/usr/bin/systemd-run", "--unit=other.service", "--collect",\n',
         '            "/usr/bin/systemd-runner", "--unit=milan-act-slot-2-net.service", "--collect",\n',
         "[T]"),
        ("daemon-argv",
         '            "/usr/bin/systemd-run", "--unit=milan-act-slot-2-dockerd.service", "--collect",\n',
         '            "/usr/sbin/systemd-run", "--unit=milan-act-slot-2-dockerd.service", "--collect",\n',
         '            "/usr/bin/systemd-run", "--unit=milan-act-slot-2-dockerd.service-x", "--collect",\n',
         "[T]"),
        ("cgroup-driver",
         '        "native.cgroupdriver=systemd",\n',
         '        "native.cgroupdriver=systemd"),\n',
         '        "native.cgroupdriver=systemd-x",\n',
         "[T]"),
        ("golden-cgroup-driver",
         '            "--exec-opt", "native.cgroupdriver=systemd",\n',
         '            "--exec-opt", "cgroupdriver=systemd",\n',
         '            "--exec-opt", "native.cgroupdriver=systemd.x",\n',
         "[T]"),
        ("cgroup-root",
         'CGROUP_ROOT = pathlib.Path("/sys/fs/cgroup")\n',
         'OTHER_ROOT = pathlib.Path("/sys/fs/cgroup")\n',
         'CGROUP_ROOT = pathlib.Path("/sys/fs/cgroupfs")\n',
         "[R]"),
    )
    for label, line, wrong_context, glued, needle in literals:
        second = "/sys/class/net" if needle == "[R]" else "systemd"
        arm(f"act-slot-{label}-exact-context", lambda r, t=line: plant(r, t), False)
        arm(f"act-slot-{label}-wrong-context",
            lambda r, t=wrong_context: plant(r, t), True, needle)
        arm(f"act-slot-{label}-glued",
            lambda r, t=glued: plant(r, t), True, needle)
        # the line is the context: clean text before or after it unmasks it
        arm(f"act-slot-{label}-prefixed",
            lambda r, t=line: plant(r, "# " + t), True, needle)
        arm(f"act-slot-{label}-trailing",
            lambda r, t=line: plant(r, t.rstrip("\n") + "  # note\n"), True, needle)
        arm(f"act-slot-{label}-same-line-term",
            lambda r, t=line, s=second: plant(r, t.rstrip("\n") + f"  # {s}\n"),
            True, needle)
        arm(f"act-slot-{label}-wrong-file",
            lambda r, t=line: plant(r, t, "scripts/other.py"), True, needle)
        arm(f"act-slot-{label}-product-file",
            lambda r, t=line: plant(r, t, PRODUCT_DOCS[0]), True, needle)


def _arms_retired_surfaces(arm):
    """Classes S and H: the retired sound-card lane and target host plane."""
    # S: every semantic carrier of the retired sound-card lane bites on its
    # own. Near-miss identifiers stay clean; this is not a substring policy.
    for token in RETIRED_SOUND_SURFACES:
        arm("sound-surface-" + re.sub(
                r"[^a-z0-9]+", "-", token.lower()).strip("-"),
            lambda r, t=token: (r / "page.md").write_text(
                f"retired surface carrier: {t}\n"), True, "[S]")
    arm("sound-surface-near-misses-clean",
        lambda r: (r / "page.md").write_text(
            "soundcardinality pcm ringing aaf playbacks axis pcmdata\n"),
        False)

    # H: every semantic carrier of the removed target host plane bites on its
    # own; the generic verification vocabulary deliberately stays legal.
    for token in RETIRED_HOST_SURFACES:
        arm("host-surface-" + re.sub(
                r"[^a-z0-9]+", "-", token.lower()).strip("-"),
            lambda r, t=token: (r / "page.md").write_text(
                f"retired target carrier: {t}\n"), True, "[H]")
    arm("host-surface-near-misses-clean",
        lambda r: (r / "page.md").write_text(
            "DMA verification driver topography host plan ring reader "
            "rsc tso gro cpu.with_coherent_dma = True\n"),
        False)
    for acronym in ("RSC", "TSO", "GRO"):
        arm(f"host-offload-{acronym.lower()}",
            lambda r, t=acronym: (r / "page.md").write_text(
                f"retired target offload: {t}\n"), True, "[H]")
    arm("host-driver-callback-family",
        lambda r: (r / "page.md").write_text(
            "retired target callback: ndo_open\n"), True, "[H]")
    # the driver module's lower-case name bites; the upper-case KL_ bench of
    # the same letters is live RTL vocabulary and stays clean
    arm("host-driver-module-lower-case-caught",
        lambda r: (r / "page.md").write_text(
            "retired target module: kl_eth\n"), True, "[H]")
    arm("host-driver-module-upper-case-bench-clean",
        lambda r: (r / "page.md").write_text(
            "TOP = KL_eth_tx_reset_model\n"), False)


def _arms_host_tooling_masks(arm):
    """Generated outputs are scanned, and each host-tooling mask is exact."""
    def plant_runner_path(r: pathlib.Path, path: str, payload: str) -> None:
        """Plant the same literal at an allowed or unrelated tracked path."""
        target = r / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload)

    for path, payload in (
        ("scripts/act_ci.py", 'root = pathlib.Path("/proc")\n'),
        ("docs/testing/CI_WORKFLOWS.md", '`/proc/<pid>/stat` state is `Z`\n'),
    ):
        arm(f"runner-host-inventory-allowed-{path}",
            lambda r, p=path, t=payload: plant_runner_path(r, p, t), False)
        arm(f"runner-host-inventory-wrong-file-{path}",
            lambda r, t=payload: plant_runner_path(r, "other.txt", t),
            True, "[R]")
        arm(f"runner-host-inventory-does-not-launder-{path}",
            lambda r, p=path, t=payload: plant_runner_path(
                r, p, t.rstrip() + " /proc/mtd\n"), True, "[R]")

    _arms_image_host_masks(arm, plant_runner_path)
    sdk_literals = (
        ("host", "scripts/ci_rv32_sdk.py", '("Linux", "x86_64")'),
        ("target", "scripts/ci_rv32_sdk.py", '"riscv32-buildroot-linux-gnu"'),
        ("location", "scripts/ci_rv32_sdk.py", '"share/buildroot/sdk-location"'),
        ("fixture-target", "scripts/ci_rv32_sdk_selftest.py",
         "echo riscv32-buildroot-linux-gnu ;;"),
        ("fixture-location", "scripts/ci_rv32_sdk_selftest.py",
         "pwd > share/buildroot/sdk-location\\n"),
    )
    for label, path, payload in sdk_literals:
        arm(f"sdk-identity-allowed-{label}",
            lambda r, p=path, t=payload: plant_runner_path(r, p, t), False)
        for destination in ("other.txt", PRODUCT_DOCS[0]):
            expected = "[P]" if destination in PRODUCT_DOCS and "linux" in payload.lower() else "[T]"
            arm(f"sdk-identity-wrong-file-{label}-{destination}",
                lambda r, p=destination, t=payload: plant_runner_path(r, p, t),
                True, expected)
        arm(f"sdk-identity-second-term-{label}",
            lambda r, p=path, t=payload: plant_runner_path(r, p, t + " rootfs"),
            True, "[T]")
    for payload in ('"share/buildroot/sdk-location/other"',
                    '"riscv32-buildroot-linux-gnu-other"',
                    '("Linux", "aarch64")'):
        arm(f"sdk-identity-boundary-{payload}",
            lambda r, t=payload: plant_runner_path(r, "scripts/ci_rv32_sdk.py", t),
            True, "[T]")

    # generated outputs are scanned: a term planted in an .svg text node
    arm("term-in-generated-svg",
        lambda r: (r / "diagram.svg").write_text(
            "<svg><text>rootfs hand-off</text></svg>\n"), True, "[T]")

    # the host-tooling allowlist suppresses ONLY the exact spellings
    arm("triplet-allowed",
        lambda r: (r / "notes.md").write_text(
            "the census drives riscv32-linux-gcc when present\n"), False)
    arm("triplet-does-not-launder",
        lambda r: (r / "notes.md").write_text(
            "riscv32-linux-gcc builds the linux image\n"), True, "[T]")
    arm("triplet-does-not-launder-runtime",
        lambda r: (r / "notes.md").write_text(
            "riscv32-linux-gcc builds the target kernel\n"), True, "[R]")
    # the exemption is the TRIPLET, so its other tools and its upper-case
    # spelling are exempt too - the tree drives -ld from the same triplet
    arm("triplet-sibling-tool-allowed",
        lambda r: (r / "make.mk").write_text(
            "\triscv32-linux-ld -r $@ -o $@\n"), False)
    arm("triplet-upper-case-allowed",
        lambda r: (r / "make.mk").write_text(
            "RISCV64-LINUX-GNU-OBJCOPY ?= objcopy\n"), False)
    arm("triplet-dotted-tool-allowed",
        lambda r: (r / "make.mk").write_text(
            "LD = riscv32-linux-ld.bfd\n"), False)
    # the mask ends in a tool name: a term glued to the triplet is not a tool
    arm("triplet-glued-term-caught",
        lambda r: (r / "notes.md").write_text(
            "flash riscv64-linux-rootfs.img to the card\n"), True, "[T]")
    arm("triplet-glued-runtime-caught",
        lambda r: (r / "notes.md").write_text(
            "load riscv32-linux-kernel.bin at the boot address\n"),
        True, "[R]")
    arm("triplet-tool-then-glued-term-caught",
        lambda r: (r / "notes.md").write_text(
            "riscv32-linux-gcc-rootfs is not a tool\n"), True, "[T]")
    arm("sv2v-asset-allowed",
        lambda r: (r / "install.sh").write_text(
            "curl -fsSL .../sv2v-Linux.zip -o /tmp/sv2v.zip\n"), False)
    arm("sv2v-asset-does-not-launder",
        lambda r: (r / "install.sh").write_text(
            "unzip sv2v-Linux.zip then boot the linux image\n"), True, "[T]")
    arm("drawio-export-agent-allowed",
        lambda r: (r / "d.svg").write_text(
            '<svg content="agent=&quot;Mozilla/5.0 (X11; Linux x86_64) '
            'AppleWebKit&quot;"/>\n'), False)
    arm("drawio-export-agent-does-not-launder",
        lambda r: (r / "d.svg").write_text(
            '<svg content="agent=&quot;Mozilla/5.0 (X11; Linux x86_64)&quot;">'
            '<text>rootfs</text></svg>\n'), True, "[T]")


def _arms_image_host_masks(arm, plant_runner_path):
    """The image decision masks literals only in its named lock files."""
    for path in ("ci/image/sources.lock.json", "ci/image/image.lock.json"):
        payload = '{"platform": "linux/amd64"}'
        arm(f"image-host-literal-allowed-{path}",
            lambda r, p=path: plant_runner_path(r, p, payload), False)
        for destination in ("other.json", PRODUCT_DOCS[0]):
            expected = "[P]" if destination in PRODUCT_DOCS else "[T]"
            arm(f"image-host-literal-wrong-file-{path}-{destination}",
                lambda r, p=destination: plant_runner_path(r, p, payload), True, expected)
        arm(f"image-host-literal-second-term-{path}",
            lambda r, p=path: plant_runner_path(r, p, '{"platform": "linux/amd64", "extra": "rootfs"}'), True, "[T]")
        arm(f"image-host-literal-unlisted-{path}",
            lambda r, p=path: plant_runner_path(r, p, '{"platform": "linux/other"}'), True, "[T]")
    fixtures = {
        "ci/image/sources.lock.json": (
            '"https://download.docker.com/linux/ubuntu/dists/noble/pool/stable/amd64/'
            'docker-ce-cli_28.0.4-1~ubuntu.24.04~noble_amd64.deb"',),
        "ci/image/image_archive.py": ('config["rootfs"]',),
        "ci/image/normalize.py": ('Path("/etc/ssl/certs/java/cacerts")', 'Path("/etc")'),
        "ci/image/privacy_selftest.py": ('"linux/amd64"', '"linux"', '"rootfs"'),
    }
    for path, values in fixtures.items():
        for number, payload in enumerate(values):
            arm(f"image-source-literal-{path}-{number}",
                lambda r, p=path, s=payload: plant_runner_path(r, p, s), False)
            for destination in ("other.py", PRODUCT_DOCS[0]):
                arm(f"image-source-wrong-file-{path}-{number}-{destination}",
                    lambda r, p=destination, s=payload: plant_runner_path(r, p, s), True)
            arm(f"image-source-appended-term-{path}-{number}",
                lambda r, p=path, s=payload: plant_runner_path(r, p, s + " systemd"), True)


def _arms_host_memory_reads(arm):
    """#744's host memory reads are clean only as their whole declared lines in their own files."""
    def plant(root: pathlib.Path, path: str, text: str) -> None:
        """Write `text` at `path` in the scratch tree."""
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    homes = dict(HOST_MEMORY_READS)
    # the runner policy paragraph's own masked line, the fifth file with a host path
    homes["docs/testing/CI_WORKFLOWS.md"] = ("`/proc/<pid>/stat` state is `Z`",)
    def header(path: str) -> str:
        """What makes the declared lines a parseable file: a workflow's are one block scalar."""
        return "run: |\n" if path.endswith(".yml") else ""

    for path, lines in homes.items():
        whole = header(path) + "".join(line + "\n" for line in lines)
        extra_line = whole.count("\n") + 1
        arm(f"host-memory-reads-allowed-{path}", lambda r, p=path, t=whole: plant(r, p, t), False)
        # an unrelated new reference in the same file is still refused
        for extra in ("cat /proc/cpuinfo", "ls /sys/class/net", "the target kernel"):
            arm(f"host-memory-reads-unrelated-{path}-{extra}",
                lambda r, p=path, t=whole + "  " + extra + "\n": plant(r, p, t),
                True, f"{path}:{extra_line}: [R]")
    for path, lines in HOST_MEMORY_READS.items():
        for index, line in enumerate(lines):
            label = f"host-memory-read-{path}-{index}"
            token = "/proc" if "/proc" in line else "/sys"
            # each line is declared for its own file only, not for the other declared files;
            # a workflow's block scalar holds only an indented line unchanged
            others = [("declared-file-" + other, other, line) for other in HOST_MEMORY_READS
                      if other != path and (not other.endswith(".yml") or line[:1] == " ")]
            assert others and all(line not in HOST_MEMORY_READS[other] for _, other, _ in others), label
            for variant, destination, text in (
                ("wrong-file", "scripts/other.py", line),
                ("product-file", PRODUCT_DOCS[0], line),
                ("prefixed", path, "# " + line),
                ("trailing", path, line + "  # note"),
                ("other-path-same-context", path, line.replace(token, token + "/target-only", 1)),
                *others,
            ):
                lead = header(destination)
                planted_line = lead.count("\n") + 1
                arm(f"{label}-{variant}", lambda r, p=destination, t=lead + text: plant(r, p, t + "\n"),
                    True, f"{destination}:{planted_line}: [R]")


def _sim_pool_host_fixtures() -> dict[str, tuple[str, ...]]:
    """Literal source lines from #517, independent of the mask expressions.

    Keep real spellings here: generating positives from a regex would certify
    that regex's own breadth. Both indentations of the inventory loop occur.
    """
    return {
        "tb/verilator/milan_dp/sim_pool.py": (
            'Every leg is its own session and process group, reading /dev/null. Linux',
            '    """Linux subreaper: orphaned grandchildren stay ours to kill and reap.',
            '    if not sys.platform.startswith("linux"):',
            '        raise OSError("sim_pool requires Linux child-subreaper support")',
            '    children = Path(f"/proc/self/task/{os.getpid()}/children")',
        ),
        "tb/verilator/milan_dp/test_sim_pool.py": (
            'than a leg takes to start, at every such check, to go unseen. Linux only: the',
            'arms read /proc and wait on pidfds.',
            '    """Children of `ppid` that are not zombies, read from /proc."""',
            '    for entry in os.listdir("/proc"):',
            '            with open("/proc/" + entry + "/stat", "rb") as fh:',
            '    with open("/proc/self/status") as fh:',
            '           argv=sys.argv, cwd=os.getcwd(), stdin=os.readlink("/proc/self/fd/0"),',
            '        """The runner\'s children that are alive now, read from /proc."""',
            '        for entry in os.listdir("/proc"):',
            '                raw = Path(f"/proc/{entry}/stat").read_bytes()',
            '            children = Path(f"/proc/self/task/{os.getpid()}/children").read_text().split()',
            '    """The /proc status mask with the bits of `signals` set."""',
            '    if not hasattr(os, "pidfd_open") or not Path("/proc/self/stat").is_file():',
            '        print("[FAIL] these arms need Linux /proc and os.pidfd_open; nothing was run")',
        ),
        "tb/verilator/milan_dp/README.md": (
            'Linux subreaper support is required before any child starts.',
        ),
    }


def _arms_sim_pool_host_masks(arm):
    """Each real host line is clean only at home and cannot hide new policy text."""
    def plant(root: pathlib.Path, path: str, payload: str) -> None:
        """Write a literal fixture at the selected inventory path."""
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload + "\n")

    for path, lines in _sim_pool_host_fixtures().items():
        for index, line in enumerate(lines):
            label = f"sim-pool-host-{path}-{index}"
            arm(label + "-allowed",
                lambda r, p=path, t=line: plant(r, p, t), False)
            # Check every class the literal contains, including BOTH in the
            # refusal message. No regex or production mask builds the oracle.
            tokens = []
            if "Linux" in line or "linux" in line:
                tokens.append(("T", "Linux" if "Linux" in line else "linux"))
            if "/proc" in line:
                tokens.append(("R", "/proc"))
            for policy_class, token in tokens:
                needle = f"[{policy_class}]"
                arm(label + f"-wrong-file-{policy_class}",
                    lambda r, t=line: plant(r, "other.py", t), True, needle)
                # The SAME token on another line and in unrelated prose must
                # not inherit the legitimate line's permission.
                arm(label + f"-unrelated-same-file-{policy_class}",
                    lambda r, p=path, t=line, word=token: plant(
                        r, p, t + "\nThe product requires " + word + "."),
                    True, needle)
                arm(label + f"-same-token-same-line-{policy_class}",
                    lambda r, p=path, t=line, word=token: plant(
                        r, p, t + " # The product requires " + word + "."),
                    True, needle)
                arm(label + f"-product-copy-{policy_class}",
                    lambda r, t=line: plant(r, PRODUCT_DOCS[0], t),
                    True, "[P]" if policy_class == "T" else "[R]")
                # Retain each full accepted path spelling without its call
                # or prose context; a global literal-path mask must fail.
                if token == "/proc":
                    bare_path = "/proc" + line.split("/proc", 1)[1].split('"', 1)[0].split(" ", 1)[0]
                    arm(label + "-path-without-context",
                        lambda r, p=path, word=bare_path: plant(
                            r, p, "The product reads " + word), True, "[R]")
                    arm(label + "-different-path-same-context",
                        lambda r, p=path, t=line: plant(
                            r, p, t.replace("/proc", "/proc/target-only", 1)),
                        True, "[R]")
                else:
                    arm(label + "-longer-prohibited-term",
                        lambda r, p=path, t=line, word=token: plant(
                            r, p, t.replace(word, word + "ptp", 1)),
                        True, "[T]")
            # Distinct appended violations name the intended finding, so a
            # positive that stopped masking cannot accidentally pass these.
            for extra, needle in (
                ("rootfs", "[T] retired-stack term 'rootfs'"),
                ("/etc/fstab", "surface '/etc'"),
                ("PCM ring", "[S]"), ("hostplane", "[H]"),
                ("CONFIG_NET=y", "[K]"), ("--sound-card", "[O]"),
            ):
                arm(label + "-extra-" + extra,
                    lambda r, p=path, t=line, suffix=extra: plant(
                        r, p, t + " # " + suffix), True, needle)


def _arms_product_and_paths(arm):
    """Class P: the protected product page, then every retired path class."""
    # P: the product page rejects embedded spellings and host-tool masks
    arm("product-doc-embedded-term",
        lambda r: (r / PRODUCT_DOCS[0]).write_text(
            "The debug artifact is vmlinux.\n"), True, "[P]")
    arm("product-doc-host-mask-disabled",
        lambda r: (r / PRODUCT_DOCS[0]).write_text(
            "Download sv2v-Linux.zip for this solution.\n"), True, "[P]")
    arm("product-doc-required",
        lambda r: (r / PRODUCT_DOCS[0]).unlink(), True, "[P]")
    # P: each retired product-path class bites even when its payload is clean.
    # Path policy runs before the binary-content exclusion, the narrow host
    # tooling spellings remain allowed, and masking one such spelling cannot
    # launder another retired path component.
    path_class_fixtures = (
        ("target-os-tree", "archive/rootfs_overlay/README.clean"),
        ("target-service", "tools/gptp2csr.service"),
        ("host-audio-plane", "configs/alsa.conf"),
        ("target-driver-tree", "sw/driver/README.clean"),
        ("target-host-plane", "tb/verilator/hostplane/fixture.clean"),
        ("target-service-unit", "sw/milan.service"),
        ("target-driver-module", "tools/kl_eth/Kbuild.clean"),
        ("deleted-tree", "harness/run.sh"),
    )
    for path_class, fixture_path in path_class_fixtures:
        def plant_path(r: pathlib.Path, path: str = fixture_path) -> None:
            """Plant clean contents at a retired product-path family."""
            target = r / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("bare-metal fixture payload\n")
        arm(f"path-class-{path_class}", plant_path, True,
            f"[P] retired {path_class}")
    arm("path-binary-name-is-scanned",
        lambda r: (r / "board-kernel.bin").write_bytes(b"\x00\x01"),
        True, "[P]")
    arm("path-descriptor-source-is-scanned",
        lambda r: (r / "board.dtsi").write_text(
            "bare-metal fixture payload\n"), True, "[P]")
    arm("path-triplet-allowed",
        lambda r: (r / "riscv32-linux-gcc").write_text(
            "bare-metal host tool shim\n"), False)
    arm("path-sv2v-asset-allowed",
        lambda r: (r / "sv2v-Linux.zip").write_bytes(b"PK\x03\x04"), False)

    def plant_laundered_path(r: pathlib.Path) -> None:
        """Plant a retired name UNDER an allowed host-triplet directory."""
        target = r / "riscv32-linux-gcc" / "kernel-notes.md"
        target.parent.mkdir(parents=True)
        target.write_text("bare-metal fixture payload\n")
    arm("path-host-tool-does-not-launder", plant_laundered_path, True, "[P]")
    arm("path-triplet-glued-caught",
        lambda r: (r / "riscv64-linux-rootfs.img").write_bytes(b"\x00"),
        True, "[P]")
    # the wider vocabulary and the deleted trees, each by an exact path
    for fixture_path, path_class in (
            ("bd/build.tcl", "deleted-tree"),
            ("tb/verilator/pcm_tx/Makefile", "deleted-tree"),
            ("sw/litex/test_pcm_ring.py", "deleted-tree"),
            ("sw/init.d/S50milan", "target-service"),
            ("sw/uboot/README.clean", "target-os-tree"),
            ("sw/sysroot/usr/README.clean", "target-os-tree"),
            ("board.dtbo", "target-os-tree"),
            ("tools/snd-kl-milan/Kbuild.clean", "host-audio-plane"),
            ("tb/verilator/milan_nic/fixture.clean", "target-host-plane")):
        def plant_named_path(r: pathlib.Path, path: str = fixture_path) -> None:
            """Plant clean contents at one exact retired path."""
            target = r / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("bare-metal fixture payload\n")
        arm("path-" + re.sub(r"[^a-z0-9]+", "-", fixture_path.lower()),
            plant_named_path, True, f"[P] retired {path_class}")

    def plant_deleted_tree_near_misses(r: pathlib.Path) -> None:
        """Plant paths that only resemble the deleted trees."""
        for path in ("tb/verilator/pcmlpf/Makefile", "docs/harnesses/bdd.md",
                     "hdl/eth/KL_eth_tx_reset_model.sv"):
            target = r / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("bare-metal fixture payload\n")
    arm("path-deleted-tree-near-misses-clean",
        plant_deleted_tree_near_misses, False)

    def plant_near_miss_path(r: pathlib.Path) -> None:
        """Plant a path whose every segment merely embeds a retired word."""
        target = (r / "microkernel" / "buildrooted" / "statdaemon" /
                  "alsacean" / "driver-guide.md")
        target.parent.mkdir(parents=True)
        target.write_text("bare-metal fixture payload\n")
    arm("path-near-misses-clean", plant_near_miss_path, False)


#: A soft core on an SoC FPGA, said in the rule's own allowed words. None is
#: the rule's text, so the term in each is judged.
HOSTED_RULE_CONTRADICTIONS = (
    ("soft-core-host", "Only a VexiiRiscv soft core on a qualified SoC FPGA "
                       "may run the Linux control host."),
    ("zynq-soft-core", "Zynq's sole control host MUST be the Linux control "
                       "host (milan-ctrld on a VexiiRiscv soft core via CHI/UIO)."),
    ("bare-phrase", "A soft core on an SoC FPGA may run the Linux control host."),
)
#: Spellings of a rule sentence that are not the sentence as written. In its
#: place they break the rule's text; on another line they are plain text.
HOSTED_RULE_SPELLINGS = (
    ("glued-before", lambda s: "x" + s),
    ("glued-after", lambda s: s + "x"),
    ("quoted", lambda s: '"' + s + '"'),
    ("emphasis", lambda s: "**" + s + "**"),
    ("struck", lambda s: "~~" + s + "~~"),
    ("lower-case", str.lower),
    ("negated", lambda s: "This is false: " + s),
)
#: An allowlisted triplet glued to the start of a rule line. The triplet mask
#: would restore the line, so the rule must be found in the raw text first.
GLUED_TRIPLET = "riscv32-linux-gcc"
#: A second word on a rule line, and the class that must still name it.
HOSTED_RULE_SECOND_TERMS = (
    ("rootfs", "[T]"),
    ("Linux", "[T]"),
    ("kernel", "[R]"),
    ("userspace", "[R]"),
    ("CONFIG_UIO=y", "[K]"),
)
#: Markdown that keeps the rule off the page: each wraps the rule's text,
#: with a blank line inside, so only the live-text filter can refuse it.
HOSTED_RULE_HIDINGS = (
    ("comment", "<!--", "-->"),
    ("fence", "```", "```"),
    ("strike-tag", "<s>", "</s>"),
    ("del-tag", "<del>", "</del>"),
    ("details", "<details>", "</details>"),
)
#: A rule file's finding when it does not state the rule in its form.
UNSTATED = "[A] approved NFR-SCOUT-02 rule missing, reworded, hidden or out of place"


def _write(root: pathlib.Path, path: str, text: str) -> None:
    """Write `text` at `path` in the scratch tree, creating its folders."""
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)


def _without(index: int) -> tuple[tuple[str, ...], ...]:
    """The rule's paragraphs less its sentence `index` (in reading order)."""
    dropped = RULE_SENTENCES[index]
    return tuple(tuple(s for s in paragraph if s != dropped) for paragraph in HOSTED_RULE)


def _arms_hosted_rule_homes(arm):
    """Class A: the rule stands in its form in each file, and each dropped,
    reworded or reordered sentence and each deleted file fails."""
    for path in HOSTED_RULE_FILES:
        context = f"# A heading\n\n{hosted_rule_text(path)}\n- A later list item.\n"
        arm(f"hosted-rule-at-home-{path}", lambda r, p=path, t=context: _write(r, p, t), False)
        for index, sentence in enumerate(RULE_SENTENCES):
            arm(f"hosted-rule-missing-{path}-{index}",
                lambda r, p=path, i=index: _write(r, p, hosted_rule_text(p, _without(i))),
                True, f"{path}: {UNSTATED}")
        reworded = hosted_rule_text(path).replace("MUST run bare metal", "MAY run hosted")
        arm(f"hosted-rule-reworded-{path}", lambda r, p=path, t=reworded: _write(r, p, t),
            True, f"{path}: {UNSTATED}")
        reordered = hosted_rule_text(path, HOSTED_RULE[1:] + HOSTED_RULE[:1])
        arm(f"hosted-rule-reordered-{path}", lambda r, p=path, t=reordered: _write(r, p, t),
            True, f"{path}: {UNSTATED}")
        arm(f"hosted-rule-file-required-{path}", lambda r, p=path: (r / p).unlink(),
            True, f"{path}: [A] NFR-SCOUT-02 rule file is missing")


def _arms_hosted_rule_in_place(arm):
    """Each sentence respelled in place, negated in place, or the rule kept
    off the page, while a copy of it stays in the file: each is [A]."""
    for path in HOSTED_RULE_FILES:
        text = hosted_rule_text(path)
        for index, sentence in enumerate(RULE_SENTENCES):
            line = next(x for x in text.splitlines() if sentence in x)
            spelled = [(label, text.replace(sentence, spell(sentence), 1))
                       for label, spell in HOSTED_RULE_SPELLINGS]
            for label, planted in spelled + [("triplet", text.replace(line, GLUED_TRIPLET + line, 1))]:
                arm(f"hosted-rule-in-place-{label}-{index}-{path}",
                    lambda r, p=path, t=planted: _write(r, p, t), True, f"{path}: {UNSTATED}")
        for label, opening, closing in HOSTED_RULE_HIDINGS:
            hidden = f"{opening}\n\n{text}\n{closing}\n"
            arm(f"hosted-rule-hidden-{label}-{path}",
                lambda r, p=path, t=hidden: _write(r, p, t), True, f"{path}: {UNSTATED}")
        # the original moved into a comment, a reworded rule live in its place
        live = text.replace("MUST run bare metal", "MAY run hosted")
        arm(f"hosted-rule-commented-out-{path}",
            lambda r, p=path, t=f"<!--\n\n{text}\n-->\n{live}": _write(r, p, t),
            True, f"{path}: {UNSTATED}")
    # A list item opens its own block, so a paragraph line above it is harmless.
    listed = "Some paragraph text.\n" + hosted_rule_text("REQUIREMENTS.md")
    arm("hosted-rule-list-after-paragraph-REQUIREMENTS.md",
        lambda r: _write(r, "REQUIREMENTS.md", listed), False)
    # A word after the rule's text on the register row is judged.
    row = hosted_rule_text("docs/reference/FR_NFR.md").replace(" |\n", " rootfs |\n")
    arm("hosted-rule-row-second-term",
        lambda r: _write(r, "docs/reference/FR_NFR.md", row),
        True, "docs/reference/FR_NFR.md:1: [T] retired-stack term 'rootfs'")
    # a quote that continues the paragraph above it, where a strike opened
    struck = "> ~~The rule below no longer holds:\n" + hosted_rule_text("CHANGELOG.md")
    arm("hosted-rule-joined-paragraph-CHANGELOG.md",
        lambda r: _write(r, "CHANGELOG.md", struck), True, f"CHANGELOG.md: {UNSTATED}")


def _arms_hosted_rule_spellings(arm):
    """The term is masked inside the rule's own text only: a second word on a
    rule line, and any other line, are judged."""
    for path in HOSTED_RULE_FILES:
        text = hosted_rule_text(path)
        after = text.count("\n") + 1

        def plant(r: pathlib.Path, line: str, p: str = path, t: str = text) -> None:
            """The rule in its form at `p`, then the planted line."""
            _write(r, p, t + line + "\n")
        for label, line in HOSTED_RULE_CONTRADICTIONS:
            arm(f"hosted-rule-contradiction-{label}-{path}",
                lambda r, x=line, f=plant: f(r, x), True, f"{path}:{after}: [T]")
        for number, sentence in enumerate(TERM_SENTENCES):
            for label, spell in HOSTED_RULE_SPELLINGS:
                arm(f"hosted-rule-spelling-{label}-{number}-{path}",
                    lambda r, x=spell(sentence), f=plant: f(r, x), True, f"{path}:{after}: [T]")
            on_line = 1 + next(n for n, line in enumerate(text.splitlines()) if sentence in line)
            for term, needle in HOSTED_RULE_SECOND_TERMS:
                arm(f"hosted-rule-second-term-{term}-{number}-{path}",
                    lambda r, p=path, t=text.replace(sentence, f"{sentence} {term}", 1): _write(r, p, t),
                    True, f"{path}:{on_line}: {needle}")


def _arms_hosted_rule_elsewhere(arm):
    """Away from the rule files the sentences are text like any other."""
    # The code fixtures sit outside the firmware's tree: the firmware boundary
    # pre-gate reads any program that names that tree as one of its builders.
    for number, sentence in enumerate(TERM_SENTENCES):
        for destination, text, needle in (
                ("docs/other.md", sentence, "docs/other.md:1: [T]"),
                ("docs/REQUIREMENTS.md", sentence, "docs/REQUIREMENTS.md:1: [T]"),
                ("sw/control/plat/host.c", f"/* {sentence} */", "sw/control/plat/host.c:1: [T]"),
                ("docs/diagrams/rule.svg", f"<svg><text>{sentence}</text></svg>",
                 "docs/diagrams/rule.svg:1: [T]"),
                (PRODUCT_DOCS[0], sentence, "[P] protected product document")):
            arm(f"hosted-rule-elsewhere-{number}-{destination}",
                lambda r, p=destination, t=text: _write(r, p, t + "\n"), True, needle)
    # A rule file's whole form, in another file, is still text like any other.
    arm("hosted-rule-form-elsewhere",
        lambda r: _write(r, "docs/other.md", hosted_rule_text("REQUIREMENTS.md")),
        True, "docs/other.md:5: [T]")
    # A path token, whatever separates it, is the target-os-tree class. The
    # token matcher leaves a word that merely embeds it, as for every class.
    for path, expect_hit in (("sw/control/plat/linux/uio.c", True),
                             ("sw/milan-linux/README.clean", True),
                             ("sw/ctrl_linux_host.c", True),
                             ("docs/nonlinuxhost/README.clean", False)):
        arm("path-linux-" + re.sub(r"[^a-z0-9]+", "-", path.lower()),
            lambda r, p=path: _write(r, p, "bare-metal fixture payload\n"),
            expect_hit, "[P] retired target-os-tree path 'linux'" if expect_hit else None)


def _arms_build_configuration(arm):
    """Class K: the retired stack's Kconfig and Buildroot symbol namespaces."""
    # K: the retired stack's build-configuration vocabulary. A defconfig is a
    # target-Linux artifact whose own text need not name the stack, so the
    # symbol namespaces are the finding - on ANY path, and on the name alone.
    arm("kconfig-symbol-y-caught",
        lambda r: (r / "cfg.txt").write_text("CONFIG_PTP_1588_CLOCK=y\n"),
        True, "[K]")
    arm("kconfig-symbol-m-caught",
        lambda r: (r / "cfg.txt").write_text("CONFIG_SND_SOC = m\n"),
        True, "[K]")
    arm("kconfig-symbol-not-set-caught",
        lambda r: (r / "cfg.txt").write_text("# CONFIG_MMU is not set\n"),
        True, "[K]")
    arm("kconfig-buildroot-symbol-caught",
        lambda r: (r / "pkg.mk").write_text("BR2_PACKAGE_FOO=y\n"),
        True, "[K]")
    arm("kconfig-defconfig-word-caught",
        lambda r: (r / "notes.md").write_text("Start from the defconfig.\n"),
        True, "[K]")
    # the neutral-path defconfig that motivated the class: no class-T term,
    # no retired path component, clean under every other class
    arm("kconfig-neutral-path-defconfig-caught",
        lambda r: (r / "configs").mkdir() or
        (r / "configs" / "milan_defconfig").write_text(
            "CONFIG_NET_VENDOR_XILINX=y\n"),
        True, "[K]")
    # ... and on the NAME alone, with contents this gate cannot read
    arm("kconfig-path-defconfig-binary-contents-caught",
        lambda r: (r / "board_defconfig.bin").write_bytes(b"\x00\x01"),
        True, "[P]")
    # near misses: lower-case assignment, a prose word, an ordinary constant
    arm("kconfig-near-misses-clean",
        lambda r: (r / "ok.md").write_text(
            "config_word = y in the local script; reconfigure the yes-path; "
            "CONFIGURE_ME is a placeholder; CONFIG_NAME is documented\n"),
        False)


def _arms_image_mask_and_options(arm):
    """The one masked container image, then class O's retired option tokens."""
    # T: the one generic container-image fixture is masked in its own file,
    # and the mask cannot launder the term anywhere else - not in another
    # file, and not on another line of the same file.
    arm("term-busybox-caught",
        lambda r: (r / "boot.md").write_text("We ship a busybox init.\n"),
        True, "[T]")
    arm("term-busybox-fixture-masked-at-home",
        lambda r: (r / "scripts").mkdir() or
        (r / "scripts" / "ci_events.py").write_text(
            'job("docs", "services", {"x": {"image": "busybox"}}),\n'),
        False)
    arm("term-busybox-mask-does-not-launder-same-file",
        lambda r: (r / "scripts").mkdir() or
        (r / "scripts" / "ci_events.py").write_text(
            'job("docs", {"image": "busybox"})  # unpack the busybox rootfs\n'),
        True, "[T]")
    arm("term-busybox-mask-is-file-pinned",
        lambda r: (r / "other.py").write_text(
            'job("docs", "services", {"x": {"image": "busybox"}}),\n'),
        True, "[T]")

    # O: option tokens, both spellings of the flashboot value
    arm("opt-sound-card",
        lambda r: (r / "run.sh").write_text("./soc --sound-card\n"),
        True, "[O]")
    arm("opt-flashboot-full",
        lambda r: (r / "run.sh").write_text("./soc --flashboot full\n"),
        True, "[O]")
    arm("opt-flashboot-eq-kernel",
        lambda r: (r / "run.sh").write_text("./soc --flashboot=kernel\n"),
        True, "[O]")
    # column-aligned recipes and tab-indented Makefile bodies carry the same
    # token: the separator run is not one character
    arm("opt-flashboot-aligned-spaces",
        lambda r: (r / "run.sh").write_text("./soc --flashboot   full\n"),
        True, "[O]")
    arm("opt-flashboot-tab",
        lambda r: (r / "Makefile").write_text("\t./soc --flashboot\tfull\n"),
        True, "[O]")
    arm("opt-door-outside-home",
        lambda r: (r / "recipe.sh").write_text("./soc --no-fabric-gptp\n"),
        True, "[O]")
    # ... and the door IS allowed at its one code home
    arm("opt-door-at-home",
        lambda r: (r / "sw" / "litex").mkdir(parents=True) or
        (r / "sw" / "litex" / "milan_soc.py").write_text(
            'ap.add_argument("--no-fabric-gptp", action="store_true")\n'),
        False)


def _arms_parsed_configs(arm):
    """Class Y: the parsed YAML and JSON spellings of the disabled door."""
    # Y: parsed YAML, spacing and case cannot hide it - in the KEY as well as
    # the value, and a custom application tag is not a certificate of health
    arm("yaml-fabric-gptp-false",
        lambda r: (r / "c.yaml").write_text(
            "board:\n  features:\n    fabric_gptp :   False\n"), True, "[Y]")
    arm("yaml-fabric-gptp-key-case",
        lambda r: (r / "c.yaml").write_text(
            "board:\n  FABRIC_GPTP: FALSE\n"), True, "[Y]")
    arm("yaml-fabric-gptp-behind-a-tag",
        lambda r: (r / "c.yaml").write_text(
            "board: !vendor/app\n  fabric_gptp: false\n"), True, "[Y]")
    arm("yaml-self-referential-anchor",
        lambda r: (r / "c.yaml").write_text(
            "&root\nfabric_gptp: false\nself: *root\n"), True, "[Y]")
    for scalar in ("0", "null", "~", "\"false\""):
        arm("yaml-fabric-gptp-false-like-" +
            re.sub(r"[^a-z0-9]+", "-", scalar.lower()).strip("-"),
            lambda r, v=scalar: (r / "c.yaml").write_text(
                f"board:\n  features:\n    fabric_gptp: {v}\n"),
            True, "[Y]")
    arm("yaml-fabric-gptp-true-clean",
        lambda r: (r / "c.yaml").write_text(
            "board:\n  features:\n    fabric_gptp: true\n"), False)
    arm("yaml-malformed-fails-closed",
        lambda r: (r / "c.yaml").write_text(
            "fabric_gptp: false\nbroken: [\n"), True, "[Y]")
    # the suffix is case-folded, a template is parsed, and JSON is parsed
    arm("config-upper-case-suffix-parsed",
        lambda r: (r / "c.YAML").write_text(
            "board:\n  fabric_gptp: false\n"), True, "[Y]")
    arm("config-template-suffix-parsed",
        lambda r: (r / "c.yaml.in").write_text(
            "board:\n  fabric_gptp: false\n"), True, "[Y]")
    arm("config-json-fabric-gptp-false",
        lambda r: (r / "c.json").write_text(
            '{"board": {"features": {"fabric_gptp": false}}}\n'), True, "[Y]")
    arm("config-json-malformed-fails-closed",
        lambda r: (r / "c.json").write_text('{"fabric_gptp": false\n'),
        True, "[Y]")
    arm("config-json-true-clean",
        lambda r: (r / "c.json").write_text('{"fabric_gptp": true}\n'),
        False)
    for label, value in (("disabled", "disabled"), ("empty-string", "''"),
                         ("empty-list", "[]"), ("empty-mapping", "{}")):
        arm("config-false-like-" + label,
            lambda r, v=value: (r / "c.yaml").write_text(
                f"board:\n  fabric_gptp: {v}\n"), True, "[Y]")


def _arms_symlinks_and_inventory(bench):
    """Tracked symlinks, then the inventory failure modes that fail closed."""
    arm = bench.arm
    # A tracked symlink is a blob too: inspect its link text without following
    # it, including when the destination does not exist or leaves the tree.
    arm("symlink-target-term",
        lambda r: (r / "current").symlink_to("../retired/rootfs"),
        True, "[T]")
    arm("symlink-target-runtime-path",
        lambda r: (r / "current.png").symlink_to("/dev/mem"),
        True, "[R]")

    # inventory failure modes: an EMPTY inventory is a broken scan, never a
    # zero count - with no tracked file at all, and with every tracked file
    # excluded from the content set (a vendor tree and a binary)
    arm("empty-inventory-no-tracked-files", lambda r: None, True,
        "the inventory is empty", control=False)

    def plant_all_excluded(r: pathlib.Path) -> None:
        """Track only files the content scan excludes, so the inventory is
        empty without the tree being empty."""
        (r / "third_party").mkdir()
        (r / "third_party" / "vendor.md").write_text("vendored text\n")
        (r / "logo.png").write_bytes(b"\x89PNG")
    arm("empty-inventory-all-excluded", plant_all_excluded, True,
        "the inventory is empty", control=False)
    bench.arms += 1
    with tempfile.TemporaryDirectory(prefix="bmonly.") as d:
        try:
            check(pathlib.Path(d))
            bench.problems.append("[missing-inventory] a non-git directory "
                                  "scanned as zero findings")
        except InventoryError:
            pass
    # root holds CAP_DAC_OVERRIDE, so mode 0 does not deny it the read and
    # this arm would report a FALSE failure in any container that does not
    # drop to a user (Containerfile.dev carries no USER directive). A loud
    # skip, never a silent pass.
    if os.geteuid() == 0:
        print("baremetal-only selftest: [unreadable-file] LOUD SKIP - running "
              "as root, where mode 0 does not deny a read", file=sys.stderr)
    else:
        bench.arms += 1
        d, root = bench.scratch_tree(lambda r: (r / "page.md").write_text("clean\n"))
        try:
            (root / "page.md").chmod(0)
            findings, _ = check(root)
            if not any("[inventory] unreadable" in f for f in findings):
                bench.problems.append("[unreadable-file] an unreadable file "
                                      "scanned as clean")
        finally:
            (root / "page.md").chmod(0o644)
            d.cleanup()


def selftest() -> tuple[list[str], int]:
    """Run every fixture arm: the arms whose verdict was not the one they
    were written for, and how many ran."""
    bench = _Bench()
    for group in (_arms_control_and_terms, _arms_target_runtime, _arms_cancellation_process_masks,
                  _arms_retired_surfaces, _arms_host_tooling_masks,
                  _arms_act_slot_masks, _arms_host_memory_reads, _arms_sim_pool_host_masks,
                  _arms_product_and_paths, _arms_hosted_rule_homes, _arms_hosted_rule_in_place,
                  _arms_hosted_rule_spellings, _arms_hosted_rule_elsewhere,
                  _arms_build_configuration,
                  _arms_image_mask_and_options, _arms_parsed_configs):
        group(bench.arm)
    _arms_symlinks_and_inventory(bench)
    return bench.problems, bench.arms


def main() -> int:
    """Exit status for the CLI: 0 clean, 1 findings, 2 the gate could not
    run (no mode, no pyyaml, or an inventory it could not trust)."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if not (args.check or args.selftest):
        # a mode that is never read is a mode that cannot be got wrong loudly
        ap.error("pick a mode: --check (scan the tree) or --selftest")
    if yaml is None:
        print("baremetal-only: FATAL: pyyaml is unavailable and the parsed "
              "YAML class is load-bearing", file=sys.stderr)
        return 2
    if args.selftest:
        problems, arms = selftest()
        for p in problems:
            print("  -", p, file=sys.stderr)
        if problems:
            return 2
        print(f"baremetal-only selftest: PASS ({arms} arm(s))")
        return 0
    try:
        findings, n = check()
    except InventoryError as exc:
        print(f"baremetal-only: FATAL: {exc}", file=sys.stderr)
        return 2
    for f in findings[:40]:
        print("  -", f)
    if len(findings) > 40:
        print(f"  ... and {len(findings) - 40} more")
    if findings:
        print(f"baremetal-only: FAIL ({len(findings)} finding(s) across "
              f"{n} scanned file(s))")
        return 1
    print(f"baremetal-only: OK (0 findings across {n} tracked first-party "
          f"file(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
