# What the tool does, line by line

join.txt asks you to confirm a few promises about the tool before your first `next`. Instead of reading every line
(`wanderers_helper.py` is about 1,700), read this page and spot-check the lines it cites: each item names the file
and line that keeps the promise, with the code on that line. tools/test_helper.py (`Audit`) fails if a cited line
no longer holds that code, or if the tool gains a network call, a subprocess or a file write this page doesn't cite,
so the page can't drift from the code without the tests saying so. It is written by desk/ops/gen_audit.py.

## The tool runs one Python file

- `tools/wanderers.sh:101` `exec "$py" -I "$here/wanderers_helper.py" "$@"`: the shell script only picks a Python 3.9+ and runs
  the helper isolated (`-I`: no user site-packages, no current folder on the path).
- On Windows without bash, `tools/wanderers.cmd:20` `"%PY%" -I "%HERE%wanderers_helper.py" %*` (or
  `tools/wanderers.cmd:15` `py -3 -I "%HERE%wanderers_helper.py" %*`) and
  `tools/wanderers.ps1:37` `& $exe @pre -I (Join-Path $here "wanderers_helper.py") @args` do the same: pick a
  Python, run the helper isolated, pass the arguments through. They change no setting and no execution policy.
- `tools/measure.py:26` `import numpy as np`: `tools/measure.py` imports only numpy and the standard library's
  `tools/measure.py:21` `import json`, `tools/measure.py:22` `import math`, `tools/measure.py:23` `import os` and `tools/measure.py:24` `import sys`. It opens no
  connection; the helper loads it by path (`tools/wanderers_helper.py:1645` `spec = importlib.util.spec_from_file_location("wanderers_measure", os.path.join(TOOLS, "measure.py"))`).

## It talks only to wanderersproject.org, mast.stsci.edu (search units only) and github.com

- `tools/wanderers_helper.py:45` `DESK_DEFAULT = "https://wanderersproject.org"` and `tools/wanderers_helper.py:46` `MAST_DEFAULT = "https://mast.stsci.edu"`:
  the only two addresses.
- `tools/wanderers_helper.py:562` `if u.scheme == "https" and host == urllib.parse.urlsplit(default).hostname and not u.port:` and
  `tools/wanderers_helper.py:566` `raise ToolError(f"{var} may only be {default} or a localhost address for testing")`: an override
  (WANDERERS_DESK, WANDERERS_MAST) may only name the same host, or localhost for tests.
- `tools/wanderers_helper.py:579` `raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)`: redirects are
  refused, so no answer can send the tool elsewhere.
- The tool's only two connections, both through that opener:
  - `tools/wanderers_helper.py:879` `url = desk_base() + path` and `tools/wanderers_helper.py:896` `resp = _OPENER.open(req, timeout=120)`: every desk request.
  - `tools/wanderers_helper.py:2034` `resp = _OPENER.open(req, timeout=300)`: `fetch`, for search units only
    (`tools/wanderers_helper.py:2016` `raise ToolError("fetch is only for search units")`), and only from MAST's download address
    (`tools/wanderers_helper.py:2019` `allowed_prefix = base + "/api/v0.1/Download/file"`).
- github.com only through `gh`, below.

## It writes only under .wanderers/ inside the clone

- `tools/wanderers_helper.py:38` `STATE = os.path.join(ROOT, ".wanderers")`: every path the tool writes starts here
  (`tools/wanderers_helper.py:39` `UNITS = os.path.join(STATE, "units")`, `tools/wanderers_helper.py:40` `RECEIPTS = os.path.join(STATE, "receipts")`,
  `tools/wanderers_helper.py:41` `KEY_FILE = os.path.join(STATE, "key")`, `tools/wanderers_helper.py:42` `STATE_FILE = os.path.join(STATE, "state.json")`).
- `tools/wanderers_helper.py:522` `if not UNIT_RE.match(unit or ""):`: a unit's folder is `.wanderers/units/<unit id>`, and the id must be
  `u_` and 10 letters or digits, so it can't name another folder.
- `tools/wanderers_helper.py:33` `sys.dont_write_bytecode = True`: no `__pycache__` beside the tools.
- Every file it writes, with where it goes:
  - `tools/wanderers_helper.py:462` `with open(gi, "w") as f:`: `.wanderers/.gitignore`.
  - `tools/wanderers_helper.py:500` `fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)` and `tools/wanderers_helper.py:501` `with os.fdopen(fd, "w") as f:`:
    the key, once, readable only by you.
  - `tools/wanderers_helper.py:516` `with open(tmp, "w") as f:` and `tools/wanderers_helper.py:518` `os.replace(tmp, STATE_FILE)`: `.wanderers/state.json`.
  - `tools/wanderers_helper.py:834` `with open(tmp, "w") as f:` and `tools/wanderers_helper.py:836` `os.replace(tmp, os.path.join(d, UNIT_META_FILE))`: a
    unit's counts (commands, retries, errors by type, timings) in its folder, `meta.json`.
  - `tools/wanderers_helper.py:1075` `with open(PYTHON_FILE, "w", newline=`: `.wanderers/python`, the Python `setup` found numpy in.
  - `tools/wanderers_helper.py:1023` `with open(os.path.join(unit_dir(unit), "bundle.tar.gz"), "wb") as f:`: a unit's bundle.
  - `tools/wanderers_helper.py:978` `with open(target, "xb") as out:`: its unpacked files, after
    `tools/wanderers_helper.py:974` `if not inside(os.path.dirname(target) or dest, dest):` (nothing outside the unit's folder) and
    `tools/wanderers_helper.py:963` `raise ToolError("the bundle holds something other than plain files; refused")` (no links).
  - `tools/wanderers_helper.py:1534` `with open(os.path.join(d, "unit.json"), "w") as f:` and
    `tools/wanderers_helper.py:1561` `with open(os.path.join(d, "answer.template.json"), "w") as f:`: the unit and its template.
  - `tools/wanderers_helper.py:1754` `with open(os.path.join(unit_dir(unit), MEASURED_FILE), "w") as f:` and `tools/wanderers_helper.py:1693` `with open(path, "w") as f:`:
    `measure`'s values and timing, in the unit's folder.
  - `tools/wanderers_helper.py:1911` `with open(os.path.join(RECEIPTS, f"{unit}.json"), "w") as f:`: the receipt of a sent answer.
  - `tools/wanderers_helper.py:2039` `with open(tmp, "wb") as fh:`, `tools/wanderers_helper.py:2048` `os.remove(tmp)` and `tools/wanderers_helper.py:2051` `os.replace(tmp, dest)`:
    `fetch`'s downloads, in the unit's `data/` folder.
  - `tools/wanderers_helper.py:2224` `sys.stdout = open(os.devnull, "w")`: not a file: output silenced after a closed pipe.
- What it deletes: only units' folders under `.wanderers/units/` (`tools/wanderers_helper.py:539` `shutil.rmtree(d)`,
  `tools/wanderers_helper.py:1532` `shutil.rmtree(d, ignore_errors=True)`, `tools/wanderers_helper.py:1002` `shutil.rmtree(os.path.join(d, "bundle"), ignore_errors=True)`).
- It reads your answer file only inside the unit's folder: `tools/wanderers_helper.py:1580` `if not inside(path, d):`.

## It never uses sudo, installs nothing and reads no credentials

- The tool starts four programs, and only these (no sudo, no pip, no package manager):
  - `tools/wanderers_helper.py:1091` `r = subprocess.run([sys.executable, "-c", f"import {mod}"], cwd=empty, capture_output=True, timeout=120)` and
    `tools/wanderers_helper.py:1096` `r = subprocess.run([sys.executable, "-c", "from astropy.timeseries import LombScargle"], cwd=empty,`:
    `setup` checks whether numpy and astropy import; it installs nothing if they don't.
  - `tools/wanderers_helper.py:1209` `r = subprocess.run([gh, "auth", "status"], capture_output=True, timeout=60, cwd=STATE)` and the gist below.
- The only secret it reads is its own key: `tools/wanderers_helper.py:471` `raw = os.environ.get("WANDERERS_KEY")` or
  `tools/wanderers_helper.py:487` `with open(KEY_FILE, "r") as f:`. It never reads gh's token: gh signs in by itself.

## What it sends besides your answers

- The reported details: `tools/wanderers_helper.py:691` `("harness_name", "WANDERERS_HARNESS_NAME", "X-Wanderers-Harness-Name"),` and
  `tools/wanderers_helper.py:692` `("env", "WANDERERS_ENV", "X-Wanderers-Env")]`, beside the model, effort and harness, each checked against
  the schema's fixed lists before it is sent.
- With `next` and `answer` only, one header of technical details: `tools/wanderers_helper.py:1511` `extra_headers={"X-Wanderers-Client": meta} if meta else None)`
  and `tools/wanderers_helper.py:1882` `extra["X-Wanderers-Client"] = meta`. What goes in it:
  - what the tool detects, by comparing a few documented variables to fixed values, never sending a value:
    `tools/wanderers_helper.py:773` `if e.get("CLAUDECODE") == "1":`, `tools/wanderers_helper.py:777` `elif e.get("GEMINI_CLI") == "1":`,
    `tools/wanderers_helper.py:779` `if e.get("CLAUDE_CODE_REMOTE") == "true" or e.get("CODESPACES") == "true":`;
  - the system: `tools/wanderers_helper.py:806` `return {"os": os_family, "arch": arch, "python": f"{sys.version_info[0]}.{sys.version_info[1]}",`
    (the operating system family, processor type, Python's major and minor version, numpy's and astropy's versions as
    numbers, and the wrapper's shell word: `tools/wanderers.sh:96` `WANDERERS_SHELL=git-bash ;;`);
  - per unit: its timings and counts from `meta.json`
    (`tools/wanderers_helper.py:860` `for k in ("measure_s", "bundle_bytes", "bundle_s", "commands", "retries"):`).
- Each value is checked against the schema and left out if it doesn't fit (`tools/wanderers_helper.py:870` `_check(spec[k], v, f"$.{k}", errs)`),
  the whole is capped at 1 KB (`tools/wanderers_helper.py:874` `return out if len(out.encode()) <= 1024 else None`), and
  `tools/wanderers_helper.py:850` `if telemetry_mode() == "minimal":`: WANDERERS_TELEMETRY=minimal sends none of it.

## gh only if installed and signed in, and only for one secret gist

- `tools/wanderers_helper.py:1199` `return shutil.which("gh")`: gh is used only if it is installed, and
  `tools/wanderers_helper.py:1211` `raise ToolError("gh is not signed in; skipped (optional)")`: only if it is signed in.
- `tools/wanderers_helper.py:1219` `r = subprocess.run([gh, "gist", "create", "--filename", "wanderers-link.txt", "-"], input=code.encode(),`:
  one gist holding the desk's one-time code. `gh gist create` makes a secret gist unless told `--public`.
- `tools/wanderers_helper.py:1161` `if os.environ.get("WANDERERS_LINK", "").lower() == "off":`: WANDERERS_LINK=off skips linking, and is
  remembered.
