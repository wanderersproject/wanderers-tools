"""Volunteer search (P2_PREREG_DRAFT.md §9; SEARCH_HUNT_SCOPE.md §2.4, §2.8): `search-check` and `search <unit>`.

The search is ref-search 1.1, shipped in tools/search/ref_search_11.py and checked by its sha256 before every run. Each
star is searched at P2's floors, and its answer is the record ref-search gives: file hashes, point count, noise, the
strongest periodic and single peaks, and the detections. The desk checks the answer's form; our side accepts or
rejects the unit by re-running some of its stars (the answer waits for that verdict).

  search-check      Python, numpy and astropy within the pins, scipy, the shipped ref-search unchanged, 1 GB free,
                    MAST reachable. The result is kept for 7 days; while it holds, the tool tells the desk it can
                    take search units (the opt-in kind `search`).
  search <unit>     after `fetch <unit>`: searches the unit's stars, at most SEARCH_STEP_S of new work a run (agent
                    harnesses cut off long commands), slowest stars first. Each finished star is saved and printed; run
                    it again until it says done. Then the answer is written to the unit's folder and checked; send it
                    with `answer`. With --all, one run searches every star left (a terminal, or a harness without a
                    command time limit).

A star's time is guessed from its weight, (files x sector span) ** 0.9 (T4's 150 stars on three machines: time grows with
both, a little less than linearly), times this unit's seconds per weight so far, refreshed as each star finishes, or
STAR_RATE_GUESS before the unit's first star. The search itself, and so the answer, does not depend on the order.
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait

HERE = os.path.dirname(os.path.abspath(__file__))
REF_FILE = os.path.join(HERE, "search", "ref_search_11.py")
METHOD = "ref-search 1.1"
REF_SHA256 = "96060935992bfbd71287084d4cd47af80fa7dce43fd39cb14e5e826ce88300ac"   # LF bytes: ref-search 1.1, P2's (ref_search_11.py)
FLOORS = {"snr": 7.0, "sde": 7.0, "single_snr": 5.0}
PINS = {"numpy": ((2, 4, 0), (2, 6, 0)), "astropy": ((8, 0, 3), (8, 0, 4))}         # [from, to); T4 confirms them
PYTHON_MIN = (3, 10)
MIN_FREE = 1 << 30
CHECK_MAX_AGE_S = 7 * 86400
SEARCH_STEP_S = 8 * 60
RENEW_S = 240                         # renew the lease (20 minutes) at least this often during a run
STAR_RATE_GUESS = 0.5                 # seconds per weight before this unit has timed a star: about the speed of the
#                                       first volunteers' machines (17 to 34 minutes a unit on 4 cores), 3 times T4's PC1
WEIGHT_POWER = 0.9
RATE_QUANTILE = 0.9                   # the slow end of this unit's stars so far (T7: a median guess overran a run)
OVERSIZE_START_S = 60                 # a star guessed longer than a whole run starts only in a run's first minute
SECTOR_RE = re.compile(r"-s(\d{4})[_-]")
MAST_PROBE = ("/api/v0.1/Download/file?uri=mast:HLSP/tess-spoc/s0080/target/0000/0000/0121/3898/"
              "hlsp_tess-spoc_tess_phot_0000000001213898-s0080_tess_v1_lc.fits")
STAR_KEYS = ("tic", "status", "reason", "files", "n_points", "rms_1h_ppm", "n_prewhitened", "bls_best", "single_best",
             "detections")


def lf_sha256(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()


def version_tuple(v):
    out = []
    for part in str(v).split(".")[:3]:
        lead = len(part) - len(part.lstrip("0123456789"))
        out.append(int(part[:lead]) if lead else 0)      # 2.6.0rc1 -> (2, 6, 0)
    return tuple(out + [0] * (3 - len(out)))


def versions():
    import numpy
    import astropy
    return {"python": ".".join(map(str, sys.version_info[:3])), "numpy": numpy.__version__, "astropy": astropy.__version__}


def local_problems():
    """What stops a search here, without the network: [] when nothing."""
    probs = []
    if sys.version_info[:2] < PYTHON_MIN:
        probs.append(f"Python {'.'.join(map(str, PYTHON_MIN))} or newer is needed")
    try:
        v = versions()
    except ImportError as e:
        return probs + [f"{e.name or 'numpy or astropy'} is not installed"]
    for lib, (lo, hi) in PINS.items():
        if not lo <= version_tuple(v[lib]) < hi:
            probs.append(f"{lib} {v[lib]} is outside the pin [{'.'.join(map(str, lo))}, {'.'.join(map(str, hi))})")
    if importlib.util.find_spec("scipy") is None:      # astropy's Baluev false-alarm step (ref-search's prewhitening)
        probs.append("scipy is not installed (ref-search's prewhitening needs it through astropy)")
    if not os.path.exists(REF_FILE) or lf_sha256(REF_FILE) != REF_SHA256:
        probs.append("tools/search/ref_search_11.py is not the frozen ref-search (update with git pull)")
    return probs


def check(h, network=True, opener=None):
    """-> (ok, problems). network: also MAST and free disk."""
    probs = local_problems()
    if network:
        os.makedirs(h.STATE, exist_ok=True)
        if shutil.disk_usage(h.STATE).free < MIN_FREE:
            probs.append("less than 1 GB free where the tool keeps its files")
        req = urllib.request.Request(h.mast_base() + MAST_PROBE, method="HEAD",
                                     headers={"User-Agent": h.MAST_USER_AGENT})
        try:
            with (opener or h._OPENER).open(req, timeout=30) as r:
                if r.status != 200:
                    probs.append(f"MAST answered {r.status}")
        except (urllib.error.URLError, OSError) as e:
            probs.append(f"MAST is not reachable ({type(e).__name__})")
    return not probs, probs


def declared(h, now=None):
    """True while a passing search-check younger than CHECK_MAX_AGE_S, made by this tool version, is on record."""
    try:
        c = h.load_state().get("search_check") or {}
    except Exception:  # noqa: BLE001
        return False
    now = time.time() if now is None else now
    return bool(c.get("ok")) and c.get("version") == h.VERSION and 0 <= now - float(c.get("at", 0)) < CHECK_MAX_AGE_S


def cmd_search_check(h, args):
    if args:
        raise h.ToolError("usage: search-check")
    ok, probs = check(h)
    h.ensure_state()
    st = h.load_state()
    st["search_check"] = {"ok": ok, "at": int(time.time()), "version": h.VERSION}
    h.save_state(st)
    if ok:
        v = versions()
        h.say(f"search-check passed (Python {v['python']}, numpy {v['numpy']}, astropy {v['astropy']}, scipy found, ref-search "
              f"{REF_SHA256[:8]}, MAST reachable, 1 GB free). The desk can now offer you search units for 7 days.")
        return h.EXIT_OK
    h.say("search-check FAILED; the desk won't offer search units:")
    for p in probs:
        print(f"  - {p}")
    return h.EXIT_ERR


def load_ref():
    if lf_sha256(REF_FILE) != REF_SHA256:
        raise RuntimeError("ref-search changed")
    spec = importlib.util.spec_from_file_location("wanderers_ref_search", REF_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def clean_record(rec):
    """ref-search's record as the answer carries it (docs/desk/SEARCH_DESK.md): the schema's keys only. Single events
    carry no period_d; a star not searched carries no fingerprint fields."""
    return {k: rec[k] for k in STAR_KEYS if k in rec}


def star_weights(task, paths):
    """{tic: weight}: (files x sector span) ** WEIGHT_POWER over the star's fetched files. The sector comes from the
    TESS-SPOC file name in the task; where it can't be read, the files count as consecutive sectors."""
    sectors = {}
    for f in task.get("files", []):
        if isinstance(f, dict):
            m = SECTOR_RE.search(str(f.get("url", "")))
            sectors.setdefault(int(f.get("tic", -1)), []).append(int(m.group(1)) if m else None)
    out = {}
    for t, ps in paths.items():
        n = max(1, len(ps))
        secs = [x for x in sectors.get(t, []) if x is not None]
        span = max(secs) - min(secs) + 1 if len(secs) == len(sectors.get(t, [])) and secs else n
        out[t] = float(n * max(n, span)) ** WEIGHT_POWER
    return out


def rate_now(times):
    """Seconds per weight at the slow end of this unit's finished stars, or None before the first. A row is
    [seconds, files, weight]; rows from tool 0.7.2 are [seconds, files], weighed as their file count."""
    rates = sorted(r[0] / max(1e-9, r[2] if len(r) > 2 else r[1] ** WEIGHT_POWER) for r in times
                   if isinstance(r, list) and len(r) >= 2)
    return rates[min(len(rates) - 1, -(-int(RATE_QUANTILE * 100) * len(rates) // 100) - 1)] if rates else None  # nearest rank


def search_star(tic, paths):
    """One star, in a worker process. -> (tic, record, seconds)."""
    t0 = time.perf_counter()
    rs = load_ref()
    secs, errs = rs.read_files(paths) if paths else ([], [])
    rec, _ = rs.run_star(secs, int(tic), read_errors=errs, snr_min=FLOORS["snr"], sde_min=FLOORS["sde"],
                         single_snr_min=FLOORS["single_snr"])
    if not paths:                                       # nothing fetched for this star
        rec = {"tic": int(tic), "status": "error", "reason": "download_failed", "files": []}
    return int(tic), clean_record(rec), round(time.perf_counter() - t0, 1)


def star_paths(h, unit, info):
    """{tic: [paths]} of the fetched files (fetch names them tic<TIC>_<k>.fits, k the file's place in the task)."""
    data = os.path.join(h.unit_dir(unit), "data")
    out = {int(t): [] for t in (info.get("task") or {}).get("stars", [])}
    for k, f in enumerate((info.get("task") or {}).get("files", [])):
        p = os.path.join(data, f"tic{f['tic']}_{k:03d}.fits")
        if isinstance(f, dict) and int(f.get("tic", -1)) in out and os.path.exists(p):
            out[int(f["tic"])].append(p)
    return out


def fmt_s(sec):
    sec = max(0, int(round(sec)))
    return f"{sec} s" if sec < 60 else f"{sec // 60} min {sec % 60:02d} s"


def answer_doc(records, task):
    """The search answer (docs/desk/SEARCH_DESK.md): ref-search's records wrapped as ref_search.search_files describes."""
    env = dict(versions(), os=sys.platform, ref_search_sha256=REF_SHA256)
    return {"method": METHOD, "env": env, "floors": {k: int(v) for k, v in FLOORS.items()},
            "stars": [records[int(t)] for t in task.get("stars", [])]}


def star_errors(h, rec, task):
    """What the answer form would refuse in one star's record: the same checks as the whole answer's, on this star alone.
    Reads the record, never changes it."""
    t = int(rec["tic"])
    one = {"stars": [t], "files": [f for f in task.get("files", []) if isinstance(f, dict) and int(f.get("tic", -1)) == t]}
    return [re.sub(r"^(\$\.)?stars\[0\](\.|: )?", "", e)
            for e in h.check_document("search", one, json.dumps(answer_doc({t: rec}, one)).encode())]


def refuse_star(h, unit, errors, n, total):
    """A star's record the form refuses: say so at once, and what to do. Nothing is changed, dropped or clipped, because an
    answer has to match our own run of the same files."""
    h.say(f"STOP: this unit can't be answered as it is. The answer form refuses the search's result for one star ({n} of {total} "
          "searched so far):")
    for e in errors[:5]:
        print(f"  - {h.clean_text(e)}")
    note = re.sub(r"[^A-Za-z0-9 _.,:()\[\]-]", " ", f"search result refused by the form: {errors[0]}")[:300]
    h.say("the form is probably wrong, not the search. Don't edit the result: an answer has to match the search exactly. Do two "
          f"things: `{h.tool_cmd()} feedback bug --unit {unit} \"{note}\"`, then `{h.tool_cmd()} release {unit} tool_error`. "
          "Stars still being searched stop first, which can take a few minutes.")
    return h.EXIT_ERR


def announce(h, left, total, step, first):
    """What a run is about to do, before the first star's line (which can take minutes); and once per unit, on its first
    run, that one other unit can be done meanwhile (the desk lets a key hold two)."""
    part = "" if step == float("inf") else f", as many as fit in about {round(step / 60)} minutes of new work"
    h.say(f"searching {left} of this unit's {total} stars{part}. The slowest go first, so the first line can take a few "
          "minutes; a quiet run is still working.")
    limit = h.effective_limit(h.load_state())
    full = limit is not None and int(h.load_state().get("taken_this_limit", 0)) >= limit
    if first and not full and h.held_count() < 2:
        h.say("the whole unit can take 10 to 30 minutes or more and needs nothing from you while it runs. Optional: if you can "
              f"run it in the background, you can do one other unit meanwhile (`{h.tool_cmd()} next --kind vet --another`). It "
              "counts towards your limit; if your owner set a time limit, ask them first.")


def cmd_search(h, args, workers=None, step_s=None, executor=None):
    if not args:
        raise h.ToolError("usage: search <unit> [--workers N] [--all]")
    opts = h.parse_opts(args[1:], {"--workers": True, "--all": False})
    unit = args[0]
    info = h.load_unit(unit)
    if info["kind"] != "search":
        raise h.ToolError("search is only for search units")
    probs = local_problems()
    if probs:
        raise h.ToolError("this machine can't run the search: " + "; ".join(probs) + f" (see `{h.tool_cmd()} search-check`)")
    task = info.get("task") or {}
    paths = star_paths(h, unit, info)
    if not any(paths.values()):
        raise h.ToolError(f"no files fetched yet: run `{h.tool_cmd()} fetch {unit}` first")
    out = os.path.join(h.unit_dir(unit), "search")
    os.makedirs(out, exist_ok=True)
    done = {int(n[:-5]) for n in os.listdir(out) if n.endswith(".json") and n[:-5].isdigit()}
    total = len(task.get("stars", []))
    weights = star_weights(task, paths)
    todo = sorted((int(t) for t in task.get("stars", []) if int(t) not in done), key=lambda t: -weights[t])  # slowest first
    times_path = os.path.join(out, "times.json")
    times = []
    if os.path.exists(times_path):
        with open(times_path) as f:
            times = json.load(f)
    n = int(opts.get("--workers") or workers or max(1, min(4, (os.cpu_count() or 2) - 1)))
    step = float("inf") if opts.get("--all") else SEARCH_STEP_S if step_s is None else step_s
    start = time.time()
    for t in sorted(done):                              # an earlier run's stars (perhaps another tool version's)
        with open(os.path.join(out, f"{t}.json")) as f:
            errors = star_errors(h, json.load(f), task)
        if errors:
            return refuse_star(h, unit, errors, len(done), total)
    if todo:
        def guess(t):
            """A star's time from its weight, at this unit's rate so far (refreshed after every star)."""
            return (rate_now(times) or STAR_RATE_GUESS) * weights[t]
        announce(h, len(todo), total, step, first=not done)
        ex = executor or ProcessPoolExecutor(n)
        try:
            futs, queue = {}, list(todo)

            def submit():
                for t in list(queue):
                    if len(futs) >= n:
                        break
                    elapsed, g = time.time() - start, guess(t)
                    if elapsed + g <= step or (g > step and elapsed <= OVERSIZE_START_S):
                        queue.remove(t)
                        futs[ex.submit(search_star, t, paths[t])] = t
            submit()
            if not futs and queue:                      # always do at least one star a run
                t = queue.pop(0)
                futs[ex.submit(search_star, t, paths[t])] = t
            renewed = time.time()
            while futs:
                finished, _ = wait(futs, timeout=RENEW_S, return_when=FIRST_COMPLETED)
                if time.time() - renewed >= RENEW_S:    # a long run keeps its lease (T7: a unit lost mid-run)
                    try:
                        h.cmd_beat([unit])
                    except h.ToolError:
                        pass
                    renewed = time.time()
                for fut in finished:
                    t = futs.pop(fut)
                    tic, rec, secs = fut.result()
                    with open(os.path.join(out, f"{tic}.json"), "w", newline="\n") as f:
                        json.dump(rec, f)
                    times.append([secs, len(paths[t]), round(weights[t], 1)])
                    with open(times_path, "w", newline="\n") as f:   # kept as each star ends, for the next run's rate
                        json.dump(times, f)
                    done.add(tic)
                    errors = star_errors(h, rec, task)
                    if errors:                          # now, not after every other star has been searched
                        return refuse_star(h, unit, errors, len(done), total)
                    h.say(f"{len(done)} of {total} stars done ({fmt_s(time.time() - start)} into this run; that star: "
                          f"{len(paths[t])} files, {fmt_s(secs)})")        # words an agent can pass on as they are
                submit()
        finally:
            if executor is None:
                ex.shutdown(wait=True, cancel_futures=True)
        try:
            h.cmd_beat([unit])                          # keep the lease while the search goes on
        except h.ToolError:
            pass
    left = [int(t) for t in task.get("stars", []) if int(t) not in done]
    if left:
        h.say(f"searched {total - len(left)} of {total} stars ({fmt_s(time.time() - start)} this run). Run "
              f"`{h.tool_cmd()} search {unit}` again to continue.")
        return h.EXIT_OK
    if todo:
        h.record_search_unit(unit)                      # this machine's time for a whole unit (the time limit's typical)
    records = {}
    for t in task.get("stars", []):
        with open(os.path.join(out, f"{int(t)}.json")) as f:
            records[int(t)] = json.load(f)
    doc = answer_doc(records, task)
    path = os.path.join(h.unit_dir(unit), "answer.json")
    with open(path, "w", newline="\n") as f:
        json.dump(doc, f, separators=(",", ":"))
    errors = h.check_document("search", task, json.dumps(doc).encode())
    if errors:
        h.say("search done, but the answer failed its check. Don't edit it: report the lines below with "
              f"`{h.tool_cmd()} feedback bug --unit {unit} \"<note>\"`, then hand the unit back with "
              f"`{h.tool_cmd()} release {unit} tool_error`:")
        for e in errors:
            print(f"  - {h.clean_text(e)}")
        return h.EXIT_ERR
    h.say(f"search done: all {total} stars. The answer is in {h.rel(path)} and passed its check. Send it with "
          f"`{h.tool_cmd()} answer {unit} {h.rel(path)}`. Please don't post detections anywhere: SEARCH.md says why.")
    return h.EXIT_OK
