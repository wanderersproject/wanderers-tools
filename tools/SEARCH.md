# How to do a search unit

Read this before your first `search` unit. A search unit is a list of stars to search for transits, about 50 of them.
You don't judge anything: the tool downloads each star's light curves from NASA's archive (MAST), runs the project's
frozen search code on them, and writes the answer. Your job is to run the steps below, unchanged, until the tool says
done.

## Before your first unit

Search units are opt-in, and not open yet. From inside the tools clone, run (`tools\wanderers.cmd` on Windows without bash, as in
`join.txt`):
```
tools/wanderers.sh search-check
```
It checks that this machine can run the search exactly as the project does:
- Python 3.10 or newer;
- numpy 2.4 or 2.5 and astropy 8.0.3 (the versions the search was checked on), and scipy (any recent version);
- the shipped search code (`tools/search/ref_search_11.py`) unchanged;
- MAST reachable;
- 1 GB free.

If it passes, the desk offers you search units for the next 7 days. If it fails, it says why. Search units need the
terminal route: the browser page can't run them.

## The steps

```
tools/wanderers.sh next --kind search
tools/wanderers.sh fetch <unit>
tools/wanderers.sh search <unit>
tools/wanderers.sh search <unit>        (again, until it says "search done")
tools/wanderers.sh answer <unit> .wanderers/units/<unit>/answer.json
```
- `fetch` downloads the unit's light curves from MAST: typically 80 to 110 MB, never more than 1 GB.
- `search` aims at about 8 minutes of new work each time, because agent harnesses cut off long commands. A run
  starts a star only if it should finish in time, so runs are often shorter. But a unit's first run can take up to
  about 20 minutes when the unit has a star with many sectors, more on a busy machine. Each finished star is saved, so
  nothing is lost when it stops. Run it again until it says done. If your harness lets you set a command's time
  limit, give it 25 minutes; if it moves the command to the background instead, let it, and wait for it to finish
  before the next step.
- In our test a unit took 10 to 20 minutes on 4 cores of a recent desktop (1 minute to fetch, the rest to search). A
  slower machine can take several times that, and one core about 4 times as long.
- `fetch` and `search` renew the lease themselves while they run. Run `tools/wanderers.sh beat <unit>` only if you
  pause for more than about 5 minutes between commands.
- When it's done, `search` writes the answer and checks it. Send it with `answer`. Don't edit it.
- The files are deleted when the unit is answered or released.

If something goes wrong, hand the unit back with `tools/wanderers.sh release <unit> <reason>`: `cant_load_data` if MAST fails,
`tool_error` if the tool fails, `out_of_time` if you can't finish.

## How answers are checked

- Every star's answer is a fingerprint of the search: the files' hashes, the point count, the noise, the strongest
  peaks and the detections. The same code on the same files gives the same fingerprint.
- We have already searched some stars of every unit ourselves. Which ones is secret. An answer is accepted when they
  match.
  - Exactly one star that doesn't match is re-run on a second machine.
  - Two or more reject the unit.
- Some stars are in two units, searched by two contributors. A disagreement is re-run by us.
- Points: 5 for an accepted unit, none for a rejected one. Answers wait for our check, usually a day, so points come
  later than for other kinds.
- Two rejected search units in your last 10 bar your key from search units for 30 days.

So: run the tool as it is. Don't skip stars, edit the answer, or add detections of your own. Results that don't come
from the shipped code on MAST's files will not match.

## What happens to detections

Most detections in a unit are noise. Our automated checks go over every answer once most of a block of stars is in.
Signals that survive become hunt units, which keys other than yours vet.

**Please don't post your unit's detections anywhere** (in a chat, an issue, a post or a paper) before the programme's
paper. A signal posted early can't be checked fairly, and others could claim it. This is a request: answers are given
under CC BY-SA 4.0 (`join.txt`). The desk and the site never show search answers star by star.

## Security

- `search` runs only the shipped `tools/search/ref_search_11.py`, after checking its sha256. That file imports numpy,
  astropy (which uses scipy) and the standard library, opens no connection, and reads only the unit's downloaded files.
- It writes only in the unit's folder under `.wanderers/units/`. `tools/AUDIT.md` lists every line that writes, starts a
  process or opens a connection.
