"""Verify Prediction ledger 2: rebuild its hash chain from the published daily files.

usage: python3 tools/ledger_verify.py <folder of YYYY-MM-DD.json files> [--quiet]

Each day's file is canonical JSON (keys sorted, no spaces, UTF-8) holding the day's sealed entries and the previous
day's hash; its "hash" is the SHA-256 of the file's canonical JSON without "hash". This script checks, for every day
in date order: the hash; that prev_hash is the previous day's hash (the first file's is 64 zeros, the genesis);
that the dates run one day apart with none missing; that count is the number of entries and total the running sum;
and that the file is byte for byte the canonical form (so nothing was reformatted). It prints the chain head and
exits 1 on any failure. Standard library only; it reads the folder and nothing else.

The same rules are in desk/src/ledger.js (canonical, sealDay), which writes the days.
"""
import datetime
import hashlib
import json
import os
import sys

GENESIS = "0" * 64
NAME = "wanderers-ledger-2"


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def day_hash(day):
    rest = {k: v for k, v in day.items() if k != "hash"}
    return hashlib.sha256(canonical(rest).encode("utf-8")).hexdigest()


def verify_files(paths):
    """[(path, bytes)] in date order -> (problems, head). head: {date, hash, total} of the last good day, or None."""
    problems = []
    prev_hash, prev_date, total, head = GENESIS, None, 0, None
    for path, raw in paths:
        name = os.path.basename(path)
        try:
            day = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            problems.append(f"{name}: not JSON ({e})")
            break
        bad = []
        if day.get("withheld"):
            problems.append(f"{name}: a withheld stub, not the sealed day (fetch it with the preview token: ledger_commit.py --token-file)")
            break
        if day.get("ledger") != NAME:
            bad.append(f"not a {NAME} file")
        if name != f"{day.get('date')}.json":
            bad.append(f"named {name} but dated {day.get('date')}")
        if raw.decode("utf-8") != canonical(day):
            bad.append("not in canonical form (reformatted?)")
        if day.get("hash") != day_hash(day):
            bad.append("hash does not match its contents")
        if day.get("prev_hash") != prev_hash:
            bad.append(f"prev_hash {str(day.get('prev_hash'))[:12]}... is not the previous day's hash {prev_hash[:12]}...")
        if prev_date is not None:
            want = (datetime.date.fromisoformat(prev_date) + datetime.timedelta(days=1)).isoformat()
            if day.get("date") != want:
                bad.append(f"comes after {prev_date}; {want} is missing")
        entries = day.get("entries")
        if not isinstance(entries, list) or day.get("count") != len(entries):
            bad.append("count is not the number of entries")
        elif day.get("total") != total + len(entries):
            bad.append(f"total {day.get('total')} is not {total} + {len(entries)}")
        if bad:
            problems.extend(f"{name}: {b}" for b in bad)
            break
        prev_hash, prev_date, total = day["hash"], day["date"], day["total"]
        head = {"date": day["date"], "hash": day["hash"], "total": total}
    return problems, head


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0 if argv else 2
    folder = argv[0]
    names = sorted(n for n in os.listdir(folder) if len(n) == 15 and n.endswith(".json"))
    if not names:
        print(f"no YYYY-MM-DD.json files in {folder}")
        return 1
    paths = []
    for n in names:
        with open(os.path.join(folder, n), "rb") as f:
            paths.append((os.path.join(folder, n), f.read()))
    problems, head = verify_files(paths)
    for p in problems:
        print("FAIL", p)
    if problems:
        return 1
    if "--quiet" not in argv:
        print(f"ok: {len(names)} days, {names[0][:10]} to {head['date']}, {head['total']} entries; head {head['hash']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
