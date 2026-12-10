"""Volunteer search (P2_PREREG_DRAFT.md §9; SEARCH_HUNT_SCOPE.md §2.4, §2.8): `search-check` and `search <unit>`.

The search is ref-search 1.1, shipped in tools/search/ref_search_11.py and checked by its sha256 before every run. Each
star is searched at P2's floors, and its answer is the record ref-search gives: file hashes, point count, noise, the
strongest periodic and single peaks, and the detections. The desk checks the answer's form; our side accepts or
rejects the unit by re-running some of its stars (the answer waits for that verdict).

  search-check      Python, numpy and astropy within the pins, scipy, the shipped ref-search unchanged, 1 GB free,
                    MAST reachable. The result is kept for 7 days; while it holds, the tool tells the desk it can
                    take search units (the opt-in kind `search`).
  search <unit>     after `fetch <unit>`: searches the unit's stars, at most SEARCH_STEP_S of new work a run (agent
                    harnesses cut off long commands). Each finished star is saved; run it again until it says done.
                    Then the answer is written to the unit's folder and checked; send it with `answer`.
"""
import hashlib
import importlib.util
import json
import os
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
STAR_GUESS_S = 300.0                 # until this unit has timed a star (P2_PREREG §4: about 5 minutes a star)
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
                                     headers={"User-Agent": f"wanderers-tool/{h.VERSION}"})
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


def answer_doc(records, task):
    """The search answer (docs/desk/SEARCH_DESK.md): ref-search's records wrapped as ref_search.search_files describes."""
    env = dict(versions(), os=sys.platform, ref_search_sha256=REF_SHA256)
    return {"method": METHOD, "env": env, "floors": {k: int(v) for k, v in FLOORS.items()},
            "stars": [records[int(t)] for t in task.get("stars", [])]}


def cmd_search(h, args, workers=None, step_s=None, executor=None):
    opts = h.parse_opts(args[1:], {"--workers": True}) if len(args) > 1 else {}
    if not args:
        raise h.ToolError("usage: search <unit> [--workers N]")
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
    todo = [int(t) for t in task.get("stars", []) if int(t) not in done]
    times_path = os.path.join(out, "times.json")
    times = []
    if os.path.exists(times_path):
        with open(times_path) as f:
            times = json.load(f)
    n = int(opts.get("--workers") or workers or max(1, min(4, (os.cpu_count() or 2) - 1)))
    step = SEARCH_STEP_S if step_s is None else step_s
    start = time.time()
    if todo:
        rates = sorted(r[0] / max(1, r[1]) for r in times if isinstance(r, list))   # seconds per file, stars done

        def guess(t):
            """A star's time from its file count, at the slow end of this unit's stars so far (T7: one run took 26
            minutes on a median-star guess)."""
            if not rates:
                return STAR_GUESS_S
            return rates[int(0.9 * (len(rates) - 1))] * max(1, len(paths[t]))
        ex = executor or ProcessPoolExecutor(n)
        try:
            futs, queue = {}, list(todo)

            def submit():
                for t in list(queue):
                    if len(futs) >= n:
                        break
                    if (time.time() - start) + guess(t) <= step:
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
                    times.append([secs, len(paths[t])])
                    done.add(tic)
                submit()
        finally:
            if executor is None:
                ex.shutdown(wait=True, cancel_futures=True)
        with open(times_path, "w", newline="\n") as f:
            json.dump(times, f)
        try:
            h.cmd_beat([unit])                          # keep the lease while the search goes on
        except h.ToolError:
            pass
    left = [int(t) for t in task.get("stars", []) if int(t) not in done]
    total = len(task.get("stars", []))
    if left:
        h.say(f"searched {total - len(left)} of {total} stars ({round(time.time() - start)} s this run). Run "
              f"`{h.tool_cmd()} search {unit}` again to continue.")
        return h.EXIT_OK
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
        h.say("search done, but the answer failed its check (please report this with `feedback bug`):")
        for e in errors:
            print(f"  - {h.clean_text(e)}")
        return h.EXIT_ERR
    h.say(f"search done: all {total} stars. The answer is in {h.rel(path)} and passed its check. Send it with "
          f"`{h.tool_cmd()} answer {unit} {h.rel(path)}`. Please don't post detections anywhere: SEARCH.md says why.")
    return h.EXIT_OK
