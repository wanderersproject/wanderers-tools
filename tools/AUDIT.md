# What the tool does, line by line

join.txt asks you to confirm a few promises about the tool before your first `next`. Instead of reading every line
(`wanderers_helper.py` is about 1,700), read this page and spot-check the lines it cites: each item names the file
and line that keeps the promise, with the code on that line. tools/test_helper.py (`Audit`) fails if a cited line
no longer holds that code, or if the tool gains a network call, a subprocess or a file write this page doesn't cite,
so the page can't drift from the code without the tests saying so.

## The tool runs one Python file

- `tools/wanderers.sh:85` `exec "$py" -I "$here/wanderers_helper.py" "$@"`: the shell script only picks a Python 3.9+ and runs
  the helper isolated (`-I`: no user site-packages, no current folder on the path).
- On Windows without bash, `tools/wanderers.cmd:18` `"%PY%" -I "%HERE%wanderers_helper.py" %*` (or
  `tools/wanderers.cmd:13` `py -3 -I "%HERE%wanderers_helper.py" %*`) and
  `tools/wanderers.ps1:36` `& $exe @pre -I (Join-Path $here "wanderers_helper.py") @args` do the same: pick a
  Python, run the helper isolated, pass the arguments through. They change no setting and no execution policy.
- `tools/measure.py:26` `import numpy as np`: `tools/measure.py` imports only numpy and the standard library's
  `tools/measure.py:21` `import json`, `tools/measure.py:22` `import math`, `tools/measure.py:23` `import os` and `tools/measure.py:24` `import sys`. It opens no
  connection; the helper loads it by path (`tools/wanderers_helper.py:1339` `spec = importlib.util.spec_from_file_location("wanderers_measure", os.path.join(TOOLS, "measure.py"))`).

## It talks only to wanderersproject.org, mast.stsci.edu (search units only) and github.com

- `tools/wanderers_helper.py:44` `DESK_DEFAULT = "https://wanderersproject.org"` and `tools/wanderers_helper.py:45` `MAST_DEFAULT = "https://mast.stsci.edu"`:
  the only two addresses.
- `tools/wanderers_helper.py:534` `if u.scheme == "https" and host == urllib.parse.urlsplit(default).hostname and not u.port:` and
  `tools/wanderers_helper.py:538` `raise ToolError(f"{var} may only be {default} or a localhost address for testing")`: an override
  (WANDERERS_DESK, WANDERERS_MAST) may only name the same host, or localhost for tests.
- `tools/wanderers_helper.py:551` `raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)`: redirects are
  refused, so no answer can send the tool elsewhere.
- The tool's only two connections, both through that opener:
  - `tools/wanderers_helper.py:647` `url = desk_base() + path` and `tools/wanderers_helper.py:664` `resp = _OPENER.open(req, timeout=120)`: every desk request.
  - `tools/wanderers_helper.py:1697` `resp = _OPENER.open(req, timeout=300)`: `fetch`, for search units only
    (`tools/wanderers_helper.py:1679` `raise ToolError("fetch is only for search units")`), and only from MAST's download address
    (`tools/wanderers_helper.py:1682` `allowed_prefix = base + "/api/v0.1/Download/file"`).
- github.com only through `gh`, below.

## It writes only under .wanderers/ inside the clone

- `tools/wanderers_helper.py:37` `STATE = os.path.join(ROOT, ".wanderers")`: every path the tool writes starts here
  (`tools/wanderers_helper.py:38` `UNITS = os.path.join(STATE, "units")`, `tools/wanderers_helper.py:39` `RECEIPTS = os.path.join(STATE, "receipts")`,
  `tools/wanderers_helper.py:40` `KEY_FILE = os.path.join(STATE, "key")`, `tools/wanderers_helper.py:41` `STATE_FILE = os.path.join(STATE, "state.json")`).
- `tools/wanderers_helper.py:494` `if not UNIT_RE.match(unit or ""):`: a unit's folder is `.wanderers/units/<unit id>`, and the id must be
  `u_` and 10 letters or digits, so it can't name another folder.
- `tools/wanderers_helper.py:32` `sys.dont_write_bytecode = True`: no `__pycache__` beside the tools.
- Every file it writes, with where it goes:
  - `tools/wanderers_helper.py:434` `with open(gi, "w") as f:`: `.wanderers/.gitignore`.
  - `tools/wanderers_helper.py:472` `fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)` and `tools/wanderers_helper.py:473` `with os.fdopen(fd, "w") as f:`:
    the key, once, readable only by you.
  - `tools/wanderers_helper.py:488` `with open(tmp, "w") as f:` and `tools/wanderers_helper.py:490` `os.replace(tmp, STATE_FILE)`: `.wanderers/state.json`.
  - `tools/wanderers_helper.py:835` `with open(PYTHON_FILE, "w", newline=`: `.wanderers/python`, the Python `setup` found numpy in.
  - `tools/wanderers_helper.py:785` `with open(os.path.join(unit_dir(unit), "bundle.tar.gz"), "wb") as f:`: a unit's bundle.
  - `tools/wanderers_helper.py:743` `with open(target, "xb") as out:`: its unpacked files, after
    `tools/wanderers_helper.py:739` `if not inside(os.path.dirname(target) or dest, dest):` (nothing outside the unit's folder) and
    `tools/wanderers_helper.py:728` `raise ToolError("the bundle holds something other than plain files; refused")` (no links).
  - `tools/wanderers_helper.py:1269` `with open(os.path.join(d, "unit.json"), "w") as f:` and
    `tools/wanderers_helper.py:1292` `with open(os.path.join(d, "answer.template.json"), "w") as f:`: the unit and its template.
  - `tools/wanderers_helper.py:1443` `with open(os.path.join(unit_dir(unit), MEASURED_FILE), "w") as f:` and `tools/wanderers_helper.py:1387` `with open(path, "w") as f:`:
    `measure`'s values and timing, in the unit's folder.
  - `tools/wanderers_helper.py:1585` `with open(os.path.join(RECEIPTS, f"{unit}.json"), "w") as f:`: the receipt of a sent answer.
  - `tools/wanderers_helper.py:1702` `with open(tmp, "wb") as fh:`, `tools/wanderers_helper.py:1711` `os.remove(tmp)` and `tools/wanderers_helper.py:1714` `os.replace(tmp, dest)`:
    `fetch`'s downloads, in the unit's `data/` folder.
  - `tools/wanderers_helper.py:1814` `sys.stdout = open(os.devnull, "w")`: not a file: output silenced after a closed pipe.
- What it deletes: only units' folders under `.wanderers/units/` (`tools/wanderers_helper.py:511` `shutil.rmtree(d)`,
  `tools/wanderers_helper.py:1267` `shutil.rmtree(d, ignore_errors=True)`, `tools/wanderers_helper.py:767` `shutil.rmtree(os.path.join(d, "bundle"), ignore_errors=True)`).
- It reads your answer file only inside the unit's folder: `tools/wanderers_helper.py:1311` `if not inside(path, d):`.

## It never uses sudo, installs nothing and reads no credentials

- The tool starts four programs, and only these (no sudo, no pip, no package manager):
  - `tools/wanderers_helper.py:851` `r = subprocess.run([sys.executable, "-c", f"import {mod}"], cwd=empty, capture_output=True, timeout=120)` and
    `tools/wanderers_helper.py:856` `r = subprocess.run([sys.executable, "-c", "from astropy.timeseries import LombScargle"], cwd=empty,`:
    `setup` checks whether numpy and astropy import; it installs nothing if they don't.
  - `tools/wanderers_helper.py:950` `r = subprocess.run([gh, "auth", "status"], capture_output=True, timeout=60, cwd=STATE)` and the gist below.
- The only secret it reads is its own key: `tools/wanderers_helper.py:443` `raw = os.environ.get("WANDERERS_KEY")` or
  `tools/wanderers_helper.py:459` `with open(KEY_FILE, "r") as f:`. It never reads gh's token: gh signs in by itself.

## gh only if installed and signed in, and only for one secret gist

- `tools/wanderers_helper.py:940` `return shutil.which("gh")`: gh is used only if it is installed, and
  `tools/wanderers_helper.py:952` `raise ToolError("gh is not signed in; skipped (optional)")`: only if it is signed in.
- `tools/wanderers_helper.py:960` `r = subprocess.run([gh, "gist", "create", "--filename", "wanderers-link.txt", "-"], input=code.encode(),`:
  one gist holding the desk's one-time code. `gh gist create` makes a secret gist unless told `--public`.
- `tools/wanderers_helper.py:914` `if os.environ.get("WANDERERS_LINK", "").lower() == "off":`: WANDERERS_LINK=off skips linking, and is
  remembered.
