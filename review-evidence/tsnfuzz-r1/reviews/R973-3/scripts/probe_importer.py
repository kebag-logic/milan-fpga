"""Plant defects in a copy of fuzz/import_pcap.py and run its --self-test on
each, to see which documented rules the self-test checks.
Usage: python3 -I probe_importer.py CHECKOUT WORKDIR
Prints CAUGHT (self-test fails) or MISSED (self-test passes) per plant.
Writes only the copies under WORKDIR."""
import pathlib, subprocess, sys

checkout, work = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
work.mkdir(parents=True, exist_ok=True)
source = (checkout / "fuzz" / "import_pcap.py").read_text()
PLANTS = {
    "P1 cut frame no longer reported": (
        '        print(f"a {len(frame)}-octet frame is cut to the {RECORD_MAX} octets of one record", file=sys.stderr)\n',
        "        pass\n"),
    "P2 truncated frame no longer reported": (
        '            print(f"{path}: frame at octet {offset} is truncated; skipped", file=sys.stderr)\n', ""),
    "P3 truncated record header no longer reported": (
        '            print(f"{path}: record header at octet {offset} is truncated; skipped", file=sys.stderr)\n', ""),
    "P4 a refused file exits 0": (
        '        print(f"import_pcap: {error}", file=sys.stderr)\n        return 1\n',
        '        print(f"import_pcap: {error}", file=sys.stderr)\n        return 0\n'),
}
for name, (old, new) in PLANTS.items():
    assert source.count(old) == 1, name
    copy = work / (name.split()[0] + "_import_pcap.py")
    copy.write_text(source.replace(old, new))
    run = subprocess.run([sys.executable, "-I", str(copy), "--self-test"], capture_output=True, text=True)
    print(f"{name}: {'CAUGHT' if run.returncode != 0 else 'MISSED'} (self-test rc={run.returncode})")
