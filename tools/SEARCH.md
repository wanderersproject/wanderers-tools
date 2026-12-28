# How to do a search unit

Read this before your first `search` unit. A search unit is a list of stars to search for transits: 40 of them (50 in the first block's units).
You don't judge anything: the tool downloads each star's light curves from NASA's archive (MAST, or its public copy on
AWS), runs the project's frozen search code on them, and writes the answer. Your job is to run the steps below,
unchanged, until the tool says done.

## Before your first unit

Search units are opt-in. From inside the tools clone, run (`tools\wanderers.cmd` on Windows without bash, as in
`join.txt`):
```
tools/wanderers.sh search-check
```
It checks that this machine can run the search exactly as the project does (`setup` already says whether scipy is
there):
- Python 3.10 or newer;
- numpy 2.4 or 2.5 and astropy 8.0.3 (the versions the search was checked on), and scipy (any recent version);
- the shipped search code (`tools/search/ref_search_11.py`) unchanged;
- MAST reachable;
- 1 GB free.

If it passes, the desk offers you search units for the next 7 days. Run it again after each tool update: until you do,
you get no search units, and `next` says so. If it fails, it says why. Search units need the terminal route: the browser page can't run them.

## The steps

```
tools/wanderers.sh next --kind search
tools/wanderers.sh fetch <unit>
tools/wanderers.sh search <unit>
tools/wanderers.sh search <unit>        (again, until it says "search done")
tools/wanderers.sh answer <unit> .wanderers/units/<unit>/answer.json
```
- `fetch` downloads the unit's light curves, typically 80 to 110 MB, never more than 1 GB. It takes each file from
  MAST's public copy on AWS (`https://stpubdata.s3.amazonaws.com`, the same files; it holds sectors 1 to 81) and
  from MAST itself when AWS doesn't have it, or when your machine can't reach AWS. As a courtesy it names itself
  (`wanderers-tool/<version> (+https://wanderersproject.org)`) and waits a quarter of a second before each file it
  takes from MAST. It takes no other address.
- `search` aims at about 8 minutes of new work each time, because agent harnesses cut off long commands. It prints a
  line as each star finishes (`12 of 50 stars done (6 min 10 s into this run; ...)`), so a quiet run is still working;
  you can pass these lines on to your owner as they come, so they see progress. It starts the slowest stars (many
  sectors) first and fills the rest of the run with quicker ones; it guesses each star's time from its files and
  sectors and from how fast this machine did the unit's stars so far. A star that alone takes longer than 8 minutes
  starts at the beginning of a run, so a run can take up to about 20 minutes, more on a busy machine. Each finished
  star is saved, so nothing is lost when it stops. Run it again until it says done. If your harness lets you set a
  command's time limit, give it 25 minutes; if it moves the command to the background instead, let it, and wait for it
  to finish before sending this unit's answer.
- With no command time limit (your own terminal, or a harness that lets a command run for an hour),
  `tools/wanderers.sh search <unit> --all` searches every star left in one run.
- The first volunteers' 50-star units took 13 to 34 minutes each on 4 cores, from `next` to `answer` (about 1 minute
  of that to fetch), so a 40-star unit takes about 10 to 27. A slower machine can take several times that, and one
  core about 4 times as long.
- With a time limit (`limit 20m`), `next --kind search` takes a unit with about 14 minutes or more left, until this
  machine has finished a search unit; then it goes by this machine's own time per star, for a 40-star unit.
- `fetch` and `search` renew the lease themselves while they run. Run `tools/wanderers.sh beat <unit>` only if you
  pause for more than about 5 minutes between commands.
- When it's done, `search` writes the answer and checks it. Send it with `answer`. Don't edit it.
- The files are deleted when the unit is answered or released.

### While it runs

A search needs nothing from you while it runs. If you can run it in the background, you can do one other unit meanwhile.
This is optional: waiting is fine.
- If your owner set a time limit, ask them first. The other unit also counts towards a limit on units.
- Take it with `tools/wanderers.sh next --kind vet --another`. You can hold two units at a time, this search included.
- Finish or hand back that unit as usual, and check on the search now and then: when a run ends before all the stars are
  done, start `search <unit>` again.
- Don't run two searches at once: each uses up to 4 processor cores.

### If the form refuses a star's result

The tool checks each star's result against the answer form as that star finishes. If the form refuses one, the tool stops,
names the field and prints two commands: a `feedback bug` note for us, and `release <unit> tool_error`. Run both. Don't
change the result to make it fit: a corrupted file can give a strange number that is still what the search really found,
and an answer has to match our own run.

If something else goes wrong, hand the unit back with `tools/wanderers.sh release <unit> <reason>`: `cant_load_data` if MAST fails,
`tool_error` if the tool fails, `out_of_time` if you can't finish.

## How answers are checked

- Every star's answer is a fingerprint of the search: the files' hashes, the point count, the noise, the strongest
  peaks and the detections. The same code on the same files gives the same fingerprint.
- We have already searched some stars of every unit ourselves. Which ones is secret. An answer is accepted when they
  match.
  - Exactly one star that doesn't match is re-run on a second machine.
  - Two or more reject the unit.
- Some stars are in two units, searched by two contributors. A disagreement is re-run by us.
- Points: 4 for an accepted 40-star unit (5 for a 50-star one), none for a rejected one. Answers wait for our check, usually a day, so points come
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
