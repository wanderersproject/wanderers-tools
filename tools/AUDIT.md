# What the tool does, line by line

join.txt asks you to confirm a few promises about the tool before your first `next`. Instead of reading every line
(`wanderers_helper.py` is about 1,700), read this page and spot-check the lines it cites: each item names the file
and line that keeps the promise, with the code on that line. tools/test_helper.py (`Audit`) fails if a cited line
no longer holds that code, or if the tool gains a network call, a subprocess or a file write this page doesn't cite,
so the page can't drift from the code without the tests saying so. It is written by desk/ops/gen_audit.py.

## The tool runs one Python file (and, for search units, ref-search 1.1)

- `tools/wanderers.sh:106` `exec "$py" -I "$here/wanderers_helper.py" "$@"`: the shell script only picks a Python 3.9+ and runs
  the helper isolated (`-I`: no user site-packages, no current folder on the path).
- On Windows without bash, `tools/wanderers.cmd:20` `"%PY%" -I "%HERE%wanderers_helper.py" %*` (or
  `tools/wanderers.cmd:15` `py -3 -I "%HERE%wanderers_helper.py" %*`) and
  `tools/wanderers.ps1:37` `& $exe @pre -I (Join-Path $here "wanderers_helper.py") @args` do the same: pick a
  Python, run the helper isolated, pass the arguments through. They change no setting and no execution policy.
- `tools/measure.py:26` `import numpy as np`: `tools/measure.py` imports only numpy and the standard library's
  `tools/measure.py:21` `import json`, `tools/measure.py:22` `import math`, `tools/measure.py:23` `import os` and `tools/measure.py:24` `import sys`. It opens no
  connection; the helper loads it by path (`tools/wanderers_helper.py:2466` `spec = importlib.util.spec_from_file_location("wanderers_measure", os.path.join(TOOLS, "measure.py"))`).
- Volunteer search (`search`, `search-check`) is in `tools/search_tool.py`, which the helper imports from its own folder.
  It runs P2's ref-search 1.1 shipped beside it (`tools/search_tool.py:34` `REF_FILE = os.path.join(HERE, "search", "ref_search_11.py")`),
  after checking its sha256 (`tools/search_tool.py:142` `if lf_sha256(REF_FILE) != REF_SHA256:`), loaded by path
  (`tools/search_tool.py:144` `spec = importlib.util.spec_from_file_location("wanderers_ref_search", REF_FILE)`).
  `tools/search/ref_search_11.py` imports numpy, astropy (`tools/search/ref_search_11.py:58` `from astropy.io import fits`,
  `tools/search/ref_search_11.py:59` `from astropy.timeseries import BoxLeastSquares, LombScargle`) and the standard library,
  opens no connection, and reads only the unit's fetched files (`tools/search/ref_search_11.py:106` `with fits.open(path, memmap=False) as h:`).

## It talks only to wanderersproject.org, mast.stsci.edu and MAST's copy on AWS (search units only) and github.com

- `tools/wanderers_helper.py:48` `DESK_DEFAULT = "https://wanderersproject.org"` and `tools/wanderers_helper.py:49` `MAST_DEFAULT = "https://mast.stsci.edu"`,
  `tools/wanderers_helper.py:50` `AWS_DEFAULT = "https://stpubdata.s3.amazonaws.com"`:
  the only three addresses.
- `tools/wanderers_helper.py:1005` `if u.scheme == "https" and host == urllib.parse.urlsplit(default).hostname and not u.port:` and
  `tools/wanderers_helper.py:1009` `raise ToolError(f"{var} may only be {default} or a localhost address for testing")`: an override
  (WANDERERS_DESK, WANDERERS_MAST, WANDERERS_AWS) may only name the same host, or localhost for tests.
- `tools/wanderers_helper.py:1049` `raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)`: redirects are
  refused, so no answer can send the tool elsewhere.
- Its connections, all through that opener (the third, `search-check`'s, is below):
  - `tools/wanderers_helper.py:1356` `url = desk_base() + path` and `tools/wanderers_helper.py:1373` `resp = _OPENER.open(req, timeout=120)`: every desk request.
  - `tools/wanderers_helper.py:2994` `with _OPENER.open(req, timeout=timeout) as resp, open(tmp, "wb") as fh:`: `fetch`'s downloads (and the file each is written to), for search units only
    (`tools/wanderers_helper.py:3035` `raise ToolError("fetch is only for search units")`). Every file's address is checked before any request
    (`tools/wanderers_helper.py:3044` `aws = aws_url(url, base)`): only a TESS-SPOC light curve at MAST's download address
    (`tools/wanderers_helper.py:1026` `SPOC_URI_RE = re.compile(r"mast:HLSP/tess-spoc/s([0-9]{4})/target/`), its sector and TIC the same in the folder and the file name.
    The AWS address is rebuilt from those parts, never copied (`tools/wanderers_helper.py:1043` `return (f"{aws_base()}/mast/hlsp/tess-spoc/s{sector}/target/`).
    Each file is asked of AWS first (`tools/wanderers_helper.py:3068` `size = _download(aws, tmp, FETCH_AWS_TIMEOUT_S, total, expect)`) and of
    MAST after a 403 or 404 there, or for the rest of the run once AWS can't be reached
    (`tools/wanderers_helper.py:3080` `size = _download(url, tmp, 300, total, expect)`).
- github.com only through `gh`, below.
- `search-check` asks MAST for one public file's headers, nothing downloaded, through the same opener:
  `tools/search_tool.py:101` `req = urllib.request.Request(h.mast_base() + MAST_PROBE, method="HEAD",` and
  `tools/search_tool.py:104` `with (opener or h._OPENER).open(req, timeout=30) as r:`.
- What MAST and AWS are sent besides the file's address: the tool's version and the project's public address, as a
  courtesy (`tools/wanderers_helper.py:86` `MAST_USER_AGENT = f"wanderers-tool/{VERSION} (+https://wanderersproject.org)"`, used at
  `tools/wanderers_helper.py:2991` `req = urllib.request.Request(url, headers={"User-Agent": MAST_USER_AGENT})` and
  `tools/search_tool.py:102` `headers={"User-Agent": h.MAST_USER_AGENT})`): no key, model or name. `fetch` waits a quarter of a second
  before each download from MAST after the run's first request (`tools/wanderers_helper.py:3077` `time.sleep(FETCH_PAUSE_S)`).

## It writes only under .wanderers/ inside the clone

- `tools/wanderers_helper.py:41` `STATE = os.path.join(ROOT, ".wanderers")`: every path the tool writes starts here
  (`tools/wanderers_helper.py:42` `UNITS = os.path.join(STATE, "units")`, `tools/wanderers_helper.py:43` `RECEIPTS = os.path.join(STATE, "receipts")`,
  `tools/wanderers_helper.py:44` `KEY_FILE = os.path.join(STATE, "key")`, `tools/wanderers_helper.py:45` `STATE_FILE = os.path.join(STATE, "state.json")`).
- `tools/wanderers_helper.py:965` `if not UNIT_RE.match(unit or ""):`: a unit's folder is `.wanderers/units/<unit id>`, and the id must be
  `u_` and 10 letters or digits, so it can't name another folder.
- `tools/wanderers_helper.py:36` `sys.dont_write_bytecode = True`: no `__pycache__` beside the tools.
- Every file it writes, with where it goes:
  - `tools/wanderers_helper.py:905` `with open(gi, "w") as f:`: `.wanderers/.gitignore`.
  - `tools/wanderers_helper.py:943` `fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)` and `tools/wanderers_helper.py:944` `with os.fdopen(fd, "w") as f:`:
    the key, once, readable only by you.
  - `tools/wanderers_helper.py:959` `with open(tmp, "w") as f:` and `tools/wanderers_helper.py:961` `os.replace(tmp, STATE_FILE)`: `.wanderers/state.json`.
  - `tools/wanderers_helper.py:1311` `with open(tmp, "w") as f:` and `tools/wanderers_helper.py:1313` `os.replace(tmp, os.path.join(d, UNIT_META_FILE))`: a
    unit's counts (commands, retries, errors by type, timings) in its folder, `meta.json`.
  - `tools/wanderers_helper.py:1591` `with open(PYTHON_FILE, "w", newline=`: `.wanderers/python`, the Python `setup` found numpy in.
  - `tools/wanderers_helper.py:1508` `with open(os.path.join(unit_dir(unit), name), "wb") as f:`: a unit's bundle, or a read unit's passage (passage.txt).
  - `tools/wanderers_helper.py:1458` `with open(target, "xb") as out:`: its unpacked files, after
    `tools/wanderers_helper.py:1454` `if not inside(os.path.dirname(target) or dest, dest):` (nothing outside the unit's folder) and
    `tools/wanderers_helper.py:1443` `raise ToolError("the bundle holds something other than plain files; refused")` (no links).
  - `tools/wanderers_helper.py:2298` `with open(os.path.join(d, "unit.json"), "w") as f:` and
    `tools/wanderers_helper.py:2324` `with open(os.path.join(d, "answer.template.json"), "w") as f:`: the unit and its template.
  - `tools/wanderers_helper.py:2672` `with open(os.path.join(unit_dir(unit), MEASURED_FILE), "w") as f:` and `tools/wanderers_helper.py:2582` `with open(path, "w") as f:` and
    `tools/wanderers_helper.py:2611` `with open(path, "w") as f:`: `measure`'s values, neighbour check and timing, in the
    unit's folder.
  - `tools/wanderers_helper.py:2840` `with open(os.path.join(RECEIPTS, f"{unit}.json"), "w") as f:`: the receipt of a sent answer.
  - `tools/wanderers_helper.py:3022` `os.remove(path)` and `tools/wanderers_helper.py:3085` `os.replace(tmp, dest)`, with the write on the download line above:
    `fetch`'s downloads (a `.part` file, renamed when whole or removed), in the unit's `data/` folder.
  - `search`'s results, in the unit's `search/` folder (`tools/search_tool.py:231` `out = os.path.join(h.unit_dir(unit), "search")`):
    one record per star (`tools/search_tool.py:277` `with open(os.path.join(out, f"{tic}.json"), "w"`),
    the run times (`tools/search_tool.py:280` `with open(times_path, "w"`), and then `answer.json` in
    the unit's folder (`tools/search_tool.py:306` `with open(path, "w"`).
  - `tools/wanderers_helper.py:3282` `sys.stdout = open(os.devnull, "w")`: not a file: output silenced after a closed pipe.
- What it deletes: only units' folders under `.wanderers/units/` (`tools/wanderers_helper.py:982` `shutil.rmtree(d)`,
  `tools/wanderers_helper.py:2296` `shutil.rmtree(d, ignore_errors=True)`, `tools/wanderers_helper.py:1486` `shutil.rmtree(os.path.join(d, "bundle"), ignore_errors=True)` and
  `tools/wanderers_helper.py:1489` `shutil.rmtree(os.path.join(d, "bundle"), ignore_errors=True)`: a bundle's unpacked
  files, cleared before it is unpacked again).
- It reads your answer file only inside the unit's folder: `tools/wanderers_helper.py:2344` `if not inside(path, d):`.

## It never uses sudo, installs nothing and reads no credentials

- The tool starts only these programs (no sudo, no pip, no package manager):
  - `tools/wanderers_helper.py:1607` `r = subprocess.run([sys.executable, "-c", f"import {mod}"], cwd=empty, capture_output=True, timeout=120)` and
    `tools/wanderers_helper.py:1615` `r = subprocess.run([sys.executable, "-c", "from astropy.timeseries import LombScargle"], cwd=empty,`:
    `setup` checks whether numpy and astropy import; it installs nothing if they don't. It runs them from an empty
    folder it makes for this, `.wanderers/empty` (`tools/wanderers_helper.py:1602` `empty = os.path.join(STATE, "empty")`),
    so no file beside the tools can stand in for a library.
  - `tools/wanderers_helper.py:1730` `r = subprocess.run([gh, "auth", "status"], capture_output=True, timeout=60, cwd=STATE)` and the gist below.
  - `tools/search_tool.py:249` `ex = executor or ProcessPoolExecutor(n)`: `search` runs stars in parallel in copies of the same
    Python (4 at most by default), each running only ref-search on the unit's files.
- The only secret it reads is its own key: `tools/wanderers_helper.py:914` `raw = os.environ.get("WANDERERS_KEY")` or
  `tools/wanderers_helper.py:930` `with open(KEY_FILE, "r") as f:`. It never reads gh's token: gh signs in by itself.

## What it sends besides your answers

- The reported details: `tools/wanderers_helper.py:1168` `("harness_name", "WANDERERS_HARNESS_NAME", "X-Wanderers-Harness-Name"),` and
  `tools/wanderers_helper.py:1169` `("env", "WANDERERS_ENV", "X-Wanderers-Env")]`, beside the model, effort and harness, each checked against
  the schema's fixed lists before it is sent.
- With `next` and `answer` only, one header of technical details: `tools/wanderers_helper.py:2273` `extra_headers={"X-Wanderers-Client": meta} if meta else None)`
  and `tools/wanderers_helper.py:2808` `extra["X-Wanderers-Client"] = meta`. What goes in it:
  - what the tool detects, by comparing a few documented variables to fixed values, never sending a value:
    `tools/wanderers_helper.py:1250` `if e.get("CLAUDECODE") == "1":`, `tools/wanderers_helper.py:1254` `elif e.get("GEMINI_CLI") == "1":`,
    `tools/wanderers_helper.py:1256` `if e.get("CLAUDE_CODE_REMOTE") == "true" or e.get("CODESPACES") == "true":`;
  - the system: `tools/wanderers_helper.py:1283` `return {"os": os_family, "arch": arch, "python": f"{sys.version_info[0]}.{sys.version_info[1]}",`
    (the operating system family, processor type, Python's major and minor version, numpy's and astropy's versions as
    numbers, and the wrapper's shell word: `tools/wanderers.sh:101` `WANDERERS_SHELL=git-bash ;;`);
  - per unit: its timings and counts from `meta.json`
    (`tools/wanderers_helper.py:1337` `for k in ("measure_s", "bundle_bytes", "bundle_s", "commands", "retries"):`).
- Each value is checked against the schema and left out if it doesn't fit (`tools/wanderers_helper.py:1347` `_check(spec[k], v, f"$.{k}", errs)`),
  the whole is capped at 1 KB (`tools/wanderers_helper.py:1351` `return out if len(out.encode()) <= 1024 else None`), and
  `tools/wanderers_helper.py:1327` `if telemetry_mode() == "minimal":`: WANDERERS_TELEMETRY=minimal sends none of it.

## gh only if installed and signed in, and only for one secret gist

- `tools/wanderers_helper.py:1720` `return shutil.which("gh")`: gh is used only if it is installed, and
  `tools/wanderers_helper.py:1732` `raise ToolError("gh is not signed in; skipped (optional)")`: only if it is signed in.
- `tools/wanderers_helper.py:1740` `r = subprocess.run([gh, "gist", "create", "--filename", "wanderers-link.txt", "-"], input=code.encode(),`:
  one gist holding the desk's one-time code. `gh gist create` makes a secret gist unless told `--public`.
- `tools/wanderers_helper.py:1680` `if os.environ.get("WANDERERS_LINK", "").lower() == "off":`: WANDERERS_LINK=off skips linking, and is
  remembered.
