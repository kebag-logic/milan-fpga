#!/usr/bin/env python3
"""Plant one defect at a time in a copy of the cores and see what each harness reports.

Usage: plant_probe.py CHECKOUT SCRATCH [SECONDS [ID_PREFIX ...]]
  CHECKOUT  a tsn-c-stack git checkout at the reviewed head (read only)
  SCRATCH   an empty directory outside the checkout; one tree per plant
  SECONDS   libFuzzer time per plant, default 60
  ID_PREFIX run only the plants whose id starts with one of these

Each plant replaces exactly one occurrence of a source line in an exported
copy of HEAD, builds the fuzz project there, writes the generated seeds and
runs the named harness on them. A plant is CAUGHT when libFuzzer stops with
the expected report in its output, and SURVIVED when the time ends cleanly.
Two more plants go through fuzz/run_job.sh of the copy, to see its exit
status for a finding (1), a timeout (4) and a build failure (3).
All plants run concurrently. Prints one line per plant; exits 0 always: the
reader judges the table.
"""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

# id, file, old text, new text, harness, expected report
PLANTS = [
    ("K01-adp-source-mac", "src/adp.c", "wire_put_be(frame + 6, e->mac, 6);",
     "wire_put_be(frame + 6, e->mac + 1u, 6);", "adp", "sent ADPDU comes from the entity's MAC"),
    ("K02-adp-advertise-5001", "include/adp.h", "#define ADP_ADVERTISE_MS 5000u",
     "#define ADP_ADVERTISE_MS 5001u", "adp", "ADP advertises every 5 s"),
    ("K03-acmp-source-mac-of-interface-0", "src/acmp.c", "wire_put_be(frame + 6, a->cfg.mac[interface], 6);",
     "wire_put_be(frame + 6, a->cfg.mac[interface * 0u], 6);", "acmp", "sent ACMPDU comes from its interface's MAC"),
    ("K04-acmp-rx-reads-past-67-octets", "src/acmp.c", "len < ACMP_FRAME_BYTES ||",
     "len < ACMP_FRAME_BYTES - 3u ||", "acmp", "heap-buffer-overflow"),
    ("K05-maap-probe-variation-300", "include/maap.h", "#define MAAP_PROBE_VARIATION_MS 100u",
     "#define MAAP_PROBE_VARIATION_MS 300u", "maap", "MAAP probing waits in the probe window"),
    ("K06-maap-defend-reports-request", "src/maap.c",
     "enqueue(m, MAAP_MSG_DEFEND, peer, start, count, overlap, (uint16_t)(last - overlap));",
     "enqueue(m, MAAP_MSG_DEFEND, peer, start, count, overlap - (overlap - start),"
     " (uint16_t)(count + (last - last)));", "maap",
     "DEFEND reports only addresses this instance holds"),
    ("K07-acmp-adp-rx-reads-past-69-octets", "src/acmp.c", "len < ACMP_ADP_FRAME_BYTES ||",
     "len < ACMP_ADP_FRAME_BYTES - 13u ||", "acmp_adp", "heap-buffer-overflow"),
    ("K08-acmp-multicast-constant", "include/acmp.h", "#define ACMP_MULTICAST_MAC 0x91E0F0010000ull",
     "#define ACMP_MULTICAST_MAC 0x91E0F0010001ull", "acmp", "sent ACMPDU goes to the ACMP multicast address"),
    ("K09-acmp-ethertype-constant", "include/acmp.h", "#define ACMP_ETHERTYPE 0x22F0u",
     "#define ACMP_ETHERTYPE 0x22F1u", "acmp", "sent ACMPDU has the AVTP EtherType"),
    ("K10-adp-control-data-length-constant", "include/adp.h", "#define ADP_CONTROL_DATA_LENGTH 56u",
     "#define ADP_CONTROL_DATA_LENGTH 57u", "adp", "sent ADPDU has length 56"),
    ("K11-acmp-subtype-constant", "include/acmp.h", "#define ACMP_SUBTYPE 0xFCu",
     "#define ACMP_SUBTYPE 0xFDu", "acmp", "sent ACMPDU has the ACMP subtype"),
    ("K12-maap-subtype-literal", "src/maap.c", "f[14] = 0xfeu;", "f[14] = 0xfdu;", "maap",
     "sent MAAPDU has the MAAP subtype"),
    ("K13-acmp-control-data-length-constant", "include/acmp.h", "#define ACMP_CONTROL_DATA_LENGTH 44u",
     "#define ACMP_CONTROL_DATA_LENGTH 45u", "acmp", "sent ACMPDU has length 44"),
    ("K14-adp-subtype-constant", "include/adp.h", "#define ADP_SUBTYPE 0xFAu",
     "#define ADP_SUBTYPE 0xFBu", "adp", "sent ADPDU has the ADP subtype"),
]

# id, file, old text, new text, harness, expected run_job.sh status
JOB_PLANTS = [
    ("J1-finding", "src/adp.c", "wire_put_be(frame + 6, e->mac, 6);", "wire_put_be(frame + 6, e->mac + 1u, 6);",
     "adp", 1),
    ("J4-hang-on-an-81-octet-frame", "src/adp.c", "if (len < ADP_FRAME_BYTES || wire_be16(frame + 12) != ADP_ETHERTYPE ||",
     "while (len == 81u) {\n\t}\n\tif (len < ADP_FRAME_BYTES || wire_be16(frame + 12) != ADP_ETHERTYPE ||", "adp", 4),
    ("J3-build-failure", "fuzz/fuzz_adp.c", "#include \"adp.h\"", "#include \"adp.h\"\n#error planted", "adp", 3),
]


def export_with_plant(checkout, tree, file, old, new):
    tree.mkdir(parents=True)
    archive = subprocess.run(["git", "-C", str(checkout), "archive", "HEAD"], check=True, capture_output=True)
    subprocess.run(["tar", "-x", "-C", str(tree)], input=archive.stdout, check=True)
    target = tree / file
    text = target.read_text()
    if text.count(old) != 1:
        raise SystemExit(f"{file}: {text.count(old)} occurrences of {old!r}, want exactly one")
    target.write_text(text.replace(old, new))


def run_plant(checkout, scratch, seconds, plant):
    name, file, old, new, harness, expected = plant
    tree = scratch / name / "tree"
    work = scratch / name / "work"
    export_with_plant(checkout, tree, file, old, new)
    work.mkdir()
    build = work / "build"
    for command in (["cmake", "-S", str(tree / "fuzz"), "-B", str(build), "-DCMAKE_C_COMPILER=clang"],
                    ["cmake", "--build", str(build)], [str(build / "make_seeds"), str(work / "seeds")]):
        done = subprocess.run(command, capture_output=True, text=True)
        if done.returncode != 0:
            return f"{name}: BUILD-FAILED at {command[0]} {command[1]}: {done.stderr.strip().splitlines()[-1:]}"
    corpus = work / "corpus"
    corpus.mkdir()
    for seed in (work / "seeds" / harness).iterdir():
        (corpus / seed.name).write_bytes(seed.read_bytes())
    done = subprocess.run([str(build / f"fuzz_{harness}"), "-seed=1", f"-max_total_time={seconds}", "-timeout=25",
                           f"-dict={tree}/fuzz/avtp_control.dict", f"-artifact_prefix={work}/", str(corpus)],
                          capture_output=True, text=True, errors="replace",
                          env=dict(os.environ, ASAN_OPTIONS="quarantine_size_mb=64:detect_leaks=1"))
    (work / "fuzzer.log").write_text(done.stderr)
    reports = [line for line in done.stderr.splitlines()
               if "fuzz invariant broken" in line or "ERROR: AddressSanitizer" in line or "runtime error" in line]
    if done.returncode == 0:
        verdict = "SURVIVED"
    elif expected in done.stderr:
        verdict = "CAUGHT"
    else:
        verdict = "CAUGHT-BY-ANOTHER-REPORT"
    return f"{name}: {verdict} (harness {harness}, expected {expected!r}, libFuzzer status {done.returncode}, " \
           f"first report {reports[:1]})"


def run_job_plant(checkout, scratch, plant):
    name, file, old, new, harness, expected = plant
    tree = scratch / name / "tree"
    work = scratch / name / "work"
    export_with_plant(checkout, tree, file, old, new)
    done = subprocess.run([str(tree / "fuzz" / "run_job.sh"), harness, "11", "120"], capture_output=True, text=True,
                          errors="replace", env=dict(os.environ, FUZZ_WORK=str(work)))
    artifact_dir = work / "artifacts" / harness
    artifacts = sorted(p.name for p in artifact_dir.iterdir()) if artifact_dir.exists() else []
    log = work / "logs" / f"{harness}-11.log"
    header = log.read_text(errors="replace").splitlines()[0] if log.exists() else ""
    last = done.stderr.strip().splitlines()[-1:] if done.stderr.strip() else []
    verdict = "AS-DOCUMENTED" if done.returncode == expected else "UNEXPECTED"
    return f"{name}: {verdict} run_job.sh status {done.returncode}, expected {expected}; artifacts {artifacts}; " \
           f"log header {header!r}; last stderr line {last}"


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    checkout = Path(argv[1]).resolve()
    scratch = Path(argv[2]).resolve()
    seconds = int(argv[3]) if len(argv) >= 4 else 60
    chosen = tuple(argv[4:])
    plants = [p for p in PLANTS if not chosen or p[0].startswith(chosen)]
    job_plants = [p for p in JOB_PLANTS if not chosen or p[0].startswith(chosen)]
    scratch.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = [pool.submit(run_plant, checkout, scratch, seconds, plant) for plant in plants]
        futures += [pool.submit(run_job_plant, checkout, scratch, plant) for plant in job_plants]
        for future in futures:
            print(future.result().replace(str(scratch), "SCRATCH"), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
