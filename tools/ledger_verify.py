"""Verify Prediction ledger 2: rebuild its hash chain from the published daily files.

usage: python3 tools/ledger_verify.py <folder of YYYY-MM-DD.json files> [--quiet]
       python3 tools/ledger_verify.py <folder> --commitments <folder of sealed daily files>   (sealed side; at scoring)

Each day's file is canonical JSON (keys sorted, no spaces, UTF-8) holding the day's sealed entries and the previous
day's hash; its "hash" is the SHA-256 of the file's canonical JSON without "hash". This script checks, for every day
in date order: the hash; that prev_hash is the previous day's hash (the first file's is 64 zeros, the genesis);
that the dates run one day apart with none missing; that count is the number of entries and total the running sum;
and that the file is byte for byte the canonical form (so nothing was reformatted). It prints the chain head and
exits 1 on any failure. Standard library only; it reads the folder and nothing else.

The same rules are in desk/src/ledger.js (canonical, sealDay), which writes the days.

Bundle commitments (format version 2; docs/research/LEDGER2_SEALING_SPEC.md section 3). Entries carry no unit ID and
no bundle hash, only
    bundle_commitment = HMAC-SHA256(key = the day's salt, message = UTF-8 of signal_id + ":" + bundle_sha256)
as 64 lowercase hex characters, where bundle_sha256 is the served bundle's hash in lowercase hex. The desk derives the
day's salt as HMAC-SHA256(key = its 32-byte ledger key, message = the sealed day's date "YYYY-MM-DD"). A
bundle_commitments addition commits its for_date's entries with for_date's salt. The sealed daily files
(<date>.json: {"date", "salt", "entries": [{"signal_id", "unit_id", "bundle_sha256"}]}) hold each day's salt and raw
hashes; they are published with the final report. With --commitments (their folder) this script also recomputes every
commitment, entries and additions, and fails on any that differs or can't be checked.
"""
import hmac
import datetime
import hashlib
import json
import os
import sys

GENESIS = "0" * 64
NAME = "wanderers-ledger-2"
HEX64 = frozenset("0123456789abcdef")


def is_hex64(s):
    return isinstance(s, str) and len(s) == 64 and set(s) <= HEX64


def salt_for(key_hex, date):
    """The desk's salt for a day: HMAC-SHA256 keyed with the 32-byte ledger key, over the date "YYYY-MM-DD"."""
    return hmac.new(bytes.fromhex(key_hex), date.encode("ascii"), hashlib.sha256).digest()


def bundle_commitment(salt, signal_id, bundle_sha256):
    """HMAC-SHA256(key = salt bytes, message = signal_id + ":" + bundle_sha256), as hex."""
    return hmac.new(salt, f"{signal_id}:{bundle_sha256}".encode("utf-8"), hashlib.sha256).hexdigest()


def verify_commitments(days, sealed):
    """Recompute every commitment (entries, and bundle_commitments additions) from the sealed daily files.
    days: parsed day files; sealed: {date: {"date", "salt", "entries": [{"signal_id", "unit_id", "bundle_sha256"}]}}.
    Entries of one signal on one day are matched in order. Returns (problems, number checked)."""
    problems, n = [], 0

    def check(date, publics, where):
        nonlocal n
        f = sealed.get(date)
        if publics and not f:
            problems.append(f"{where}: no sealed daily file for {date}")
            return
        if not publics:
            return
        if not is_hex64(f.get("salt")):
            problems.append(f"{where}: the sealed file for {date} has no salt")
            return
        salt = bytes.fromhex(f["salt"])
        queue = {}
        for e in f.get("entries", []):
            queue.setdefault(e.get("signal_id"), []).append(e)
        for signal, commitment in publics:
            if commitment is None:  # a unit with no bundle: nothing to check, but it takes its place in the order
                if queue.get(signal):
                    queue[signal].pop(0)
                continue
            if not queue.get(signal):
                problems.append(f"{where}: {signal} is not in the sealed file for {date}")
                continue
            e = queue[signal].pop(0)
            if not is_hex64(e.get("bundle_sha256")) or bundle_commitment(salt, signal, e["bundle_sha256"]) != commitment:
                problems.append(f"{where}: {signal}'s commitment does not match the sealed salt and bundle hash")
            else:
                n += 1

    for day in days:
        check(day["date"], [(e.get("signal_id"), e["bundle_commitment"]) for e in day.get("entries", []) if "bundle_commitment" in e],
              f"{day['date']}.json")
        for a in day.get("additions", []):
            if a.get("kind") == "bundle_commitments":
                r = a.get("record") or {}
                check(r.get("for_date"), [(e.get("signal_id"), e.get("bundle_commitment")) for e in r.get("entries", [])],
                      f"{day['date']}.json (for {r.get('for_date')})")
    return problems, n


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
    if "--commitments" in argv:
        folder = argv[argv.index("--commitments") + 1]
        sealed = {}
        for n in sorted(os.listdir(folder)):
            if len(n) == 15 and n.endswith(".json"):
                with open(os.path.join(folder, n), encoding="utf-8") as f:
                    sealed[n[:10]] = json.load(f)
        problems, n = verify_commitments([json.loads(raw.decode("utf-8")) for _, raw in paths], sealed)
        for p in problems:
            print("FAIL", p)
        if problems:
            return 1
        print(f"ok: {n} bundle commitment(s) recomputed from the sealed daily files")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
