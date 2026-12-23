# Alpha Build — the laser connected

The laser's controller writes one line per part it cuts. This change reads that log into Alpha Build beside the
operators' scans. **Operators stop scanning paper travellers at the laser. The only addition is one tap, asked when a problem was reported on a sheet.**

## Running it

```
uv run pytest
uv run python -m shopfloor.walkthrough        # one sheet, five orders, one recut
uv run python -m shopfloor.report             # the planner's view
uv run python -m shopfloor.trace 2600457      # quality's view
uv run python -m shopfloor.laser              # production: append new laser lines to events.jsonl
uv run python -m shopfloor.decide 2600470 cancelled ok --by Hana
uv run python -m shopfloor.decide 2600449-01 first-cut bad --cut PL2600121 --by Radek
```

`report`, `trace`, `laser` and `decide` use `data/`, or another folder with the same layout: `--data DIR`. `laser` can also read the log from elsewhere, such as the laser's share: `--log DIR`.

**`laser` and `decide` add rows to `events.jsonl`, so try them on a copy.** `report` and `trace` never change anything. They read the `laser/` folder directly, so a new folder works at once.

## What the operator records

| Step             | Scans                   | Change        |
|------------------|-------------------------|---------------|
| **Start**        | Badge, sheet            | None          |
| **Each stencil** | ~~Traveller~~           | Removed       |
| **Bad stencil**  | Badge, sheet, traveller | Simpler ¹     |
| **Complete**     | Badge, sheet            | One new tap ² |
| **Packing**      | Each traveller          | None          |

¹ The stencil no longer has to be scanned before it can be scrapped.\
² *Problem solved?*, asked only if a problem was reported on the sheet.

At Start the operator still picks the foil, and for a bad stencil still gives a reason.

**The sheet scan stays.** Every shift uses the login `obsluha`, so the badge is the only record of who was there. The foil in the log is a setting, not a measurement, so the operator's pick is a second opinion. Start and Complete also book the steel, and the floor already does both. **The packing scan stays** because nothing else records packing.

**What it costs per sheet**

| Sheet                             | Scans   | Time         |
|-----------------------------------|---------|--------------|
| **Today, 5 stencils** (PL2600118) | 9       | 199 s        |
| **Today, 6 stencils** (PL2600119) | 10      | 188 s        |
| **This design, any number**       | 4       | 18–49 s      |
| Extra for each bad stencil        | + 3     | + 18–24 s    |
| Extra after a reported problem    | + 1 tap | not measured |

Times come from this week's events. For this design they add badge to Start and badge to Complete, on eight sheets.
PL2600118 is left out, because its wrong foil took it to 79 s. The time for a bad stencil comes from two scraps.

## What changes in the service

1. **`stations.yaml`:** `scan_every_stencil: false`. Setting it back is the rollback.
2. **Scrap stencil and Restart** no longer need an earlier `laser.scan`, and may follow `start`, `laser.scan`,
   `laser.scrap` or `laser.restart`. Scrap must name the sheet. With the setting off, Restart does not wait for a completed sheet.
3. **Complete** stores the answer to *Problem solved?* in its payload. With no answer, the question stays open.
4. **A log reader** turns the laser's lines into events.
5. **The status rule** works on each cut of a stencil, not on the sheet's whole history.
6. **The report** starts from `orders.csv`, so an order with no events still appears.
7. **`trace`** prints every cut of every stencil in an order.
8. **`office.decision`** is one new event, the only action of a small `office` station. `decide` writes it.
9. **Event ids** are assigned under a file lock. Laser and packing already share the file, and a duplicate id would let one void cancel two events. Inside the lock, a writer first reads the rows others added, then checks, assigns and writes.

**What changed on purpose.** Tests of the old scanning flow now set `scan_every_stencil: true` themselves. A customer change after packing now reads *needs recut*, not *released*.

**Tests.** `test_laser.py` covers the reader, `test_cuts.py` the status rule, and `test_week.py` this week, the walkthrough and `decide`. They guard the code; they are not the evidence under *How you know*.

## Reading the laser's log

- **This laser's configuration:** code page 1250, semicolons, `dd.mm.yyyy`, decimal commas. Times are Europe/Prague and stored with their offset (on Windows this needs `tzdata`).
- **Reading twice adds nothing.** A line is recognised by machine, content and its occurrence within one file, not by file name.
- **A last line without a newline waits** for the next read. Friday's file ends `…;obsluha;JOB`.
- **A line we cannot parse is kept and counted**, never skipped.
- **Files are read in date order as one log**, so a run can cross midnight.
- **Names are normalised and the original kept:** `pl2600122`, `PL2600126 - kopie`, `PL2600124_150 předělávka`. `KALIBRACE` is ignored. Parts under a name with no sheet number still count, with the sheet unknown.
- **The clock is corrected when status is worked out**; the event keeps the laser's own time. The clock ran 4 min 12 s fast until the `SYS_TIME` line on Wednesday. The offset applies to every line before it, back to the previous one. We assume it was the same on Monday; the gaps from `JOB_END` to Complete, 71–139 s before and after the change, support that.
- **The report prints the time of the last laser line.** It cannot tell a dead link from an idle laser.

## Which operator ran which cut

A *session* runs from Start to the next Complete or Scrap sheet for the same sheet id. A run belongs to the session open at its `JOB_START`, so a sheet id used twice, like PL2600125, has two. With no session open, for example when Start is pressed late, the operator is *unknown*. `trace` prints both names if one operator started and another completed. All ten runs this week match exactly one session.

## How status is decided

**The laser says what was cut, the operator says what was bad, packing says what was packed.**

Each part cut in a run is one *cut*, with its own sheet, foil, operator and outcome. `PART_DONE` means cut, never good.
Tablet scans count as a cut only where the laser reported no run. A cut is **usable** unless something below says
otherwise. Events act only on cuts made before them, with one exception: a scrap during a run.

| What was recorded           | Which cut                | Result         |
|-----------------------------|--------------------------|----------------|
| **Scrap stencil**           | Its cut on that sheet    | Bad            |
| **Scrap sheet**             | All cuts in that session | Bad            |
| **Restart**, first is scrap | Latest cut               | Bad            |
| **Damaged** at packing      | Latest cut               | Bad            |
| **Customer change**         | All earlier cuts         | Superseded     |
| **Problem** on a sheet      | Its usable cuts          | Ask a person   |
| **Anything else**           | That stencil             | Ask a person   |

**Packing.** A pack scan takes the one earlier cut that is still usable and not packed. If several fit, a person decides.
If the only usable cut is already packed, the scan is a duplicate: `trace` shows it and nobody is asked. If a packed cut later becomes bad or superseded, it no longer counts as packed.

**Cut not in this log.** A folder may hold one day, and most stencils are packed a day or more after cutting. If a
record matches no cut **and the stencil's planned sheet has no run in the log**, it is taken to be about a cut we cannot see, and nobody is asked. If the sheet did run, a person is asked once the run has ended.

**A run ends** at `JOB_END`, an abort, the next `JOB_START` or `SYS_START`, or Complete. Parts not cut by an abort or on a scrapped sheet are still to be cut, and nobody is asked.

### Stencil, then order

Each stencil has one state. The first that applies wins:

1. **packed**: a usable cut, matched to a pack scan
2. **cut**: a usable cut, and its run has ended
3. **cutting**: a usable cut, and its run is still open
4. **needs recut**: it was cut, here or before this log, and the cut is bad or superseded
5. **packed, cut not in this log**
6. **not cut in this log**

The order follows from its stencils. Again, the first that applies wins:

| Order status                    | Its stencils                   |
|---------------------------------|--------------------------------|
| **cancelled**                   | None left to decide on ¹       |
| **needs a person**              | Any has an open question       |
| **needs recut**                 | Any needs a recut              |
| **finished**                    | All packed                     |
| **packed, cut not in this log** | All packed, some cut earlier ² |
| **ready for packing**           | All cut or packed              |
| **not cut in this log**         | None cut or packed here ³      |
| **in progress**                 | Anything else                  |

¹ The planner recorded the cancellation, and nothing was cut or the cut stencils are decided on.\
² At least one was cut before this log, so the order is never counted as finished.\
³ They may already be on the rack.

An order that needs a person also shows any recut that can start now.

### Open questions

| Name            | Who answers           | Question                              |
|-----------------|-----------------------|---------------------------------------|
| `first-cut`     | Who ran the first cut | Cut twice: first one bad or spare?    |
| `sheet-problem` | Shift lead            | Problem never closed: stencil good?   |
| `number`        | Shift lead            | Not in the order book: which stencil? |
| `foil`          | Engineering           | Not the ordered foil: accept it?      |
| `warning`       | Quality               | Laser warning: may it ship?           |
| `bill`          | Planner + sales       | Two good stencils: bill one or two?   |
| `revision`      | CAM                   | Customer change: new drawing used?    |
| `cancelled-cut` | Planner + sales       | Cut but cancelled: bill, scrap, keep? |
| `unclear`       | Shift lead            | Anything else: the report says what   |

`REVIEW.md`, section 3, lists this week's cases.

**Every question takes the same answers:** `ok`, `bad` or `spare`, with an optional `--note`.

- `ok` closes the question and accepts the record as it stands. Billing answers go in the note.
- `bad` makes the named cut bad. `spare` keeps it but never matches it to a pack scan.
- `--cut SHEET` names the cut when a stencil has more than one. On a reused sheet id it means the latest cut.
- `cancelled ok` records a cancellation. It is not a question, but uses the same command.
- For `number`, packing scans the real traveller, then the shift lead answers `ok`.

An answer is a new event, never an edit. The latest counts and all stay in the log. *Problem solved* at Complete is the operator's word, not an inspection, and `trace` prints it that way.

**What this design cannot see:** a bad stencil that nobody reports. Complete means *no fault reported*, not *every stencil
inspected*. Radek completed PL2600121 without recording that 2600449 was bad.

## What `trace` prints

Each stencil lists its cuts, oldest first. **Every value names its source**: an event id, or a log file and line. Open
questions and answers are printed under the stencil. This is the second cut of 2600457-02, without the sources:

| Line          | Example                              |
|---------------|--------------------------------------|
| **Sheet**     | PL2600124, cut 26.11. 10:28          |
| **Foil, µm**  | laser 150, operator 150, ordered 130 |
| **Operator**  | started by Pavel, ended by Pavel     |
| **Warnings**  | none                                 |
| **Outcome**   | usable, open: foil                   |
| **Replaces**  | cut 1 on PL2600120                   |
| **Packed**    | no scan matched ¹                    |
| **Engraving** | 2600457_02 26.11.26                  |
| **Same run**  | 2600457-04, 2600462-01, … ²          |

¹ Probably packed as 2600457-06 or -07, the invented numbers. A person has to confirm it.\
² The other stencils cut in the same run, with their customers.

If a bad cut and its recut carry the same engraving, as for 2600457-04, `trace` warns that the engraving cannot tell them apart.

## Walkthrough

One sheet carries five orders. One stencil lifts during the cut, is scrapped before the laser reports it, and is recut the next day. `shopfloor.walkthrough` sends the scans through the station service and the laser's lines through the reader, and ends on the planner's view and on quality's view of the recut stencil. `--keep DIR` keeps its data.

Outputs in `walkthrough/`: `walkthrough.txt`, `trace-2600457.txt` and `trace-2600449.txt`.

## How you know

**The report calls 17 orders finished, and all 17 agree with the planner.** Hana walks the laser and packing every morning and writes down what was packed. The code never reads her `planner.xlsx`.

| Our report            | Orders | Packed, says planner |
|-----------------------|--------|----------------------|
| **finished**          | 17     | 17                   |
| **needs a person** ¹  | 6      | 6                    |
| **ready for packing** | 8      | 1 ²                  |

¹ 2600434, 2600439, 2600441, 2600444, 2600449 and 2600457.\
² 2600462. Hana has it as packed, but packing never scanned it.

- **Known wrong:** 2600470 reads *ready for packing*, because its cancellation was never recorded.
- **Not checked:** whether each stencil is good, and whether the right cut is in the box. Nobody recorded either.

### The two stencils from Sázava Robotics

The record scrapped the *first* cuts of -02 and -04. Pavel recut both on Thursday 26 November on PL2600124, on 150 µm foil instead of 130. Thicker foil prints more paste, which fits the complaint.

| Engraving             | What it is          | How sure   |
|-----------------------|---------------------|------------|
| `2600457_02 26.11.26` | Recut, cut at 10:28 | Certain ¹  |
| `2600457_04 26.11.26` | Recut, cut at 10:38 | Probable ² |

¹ The first cut was made two days earlier, so it is engraved 24.11.26.\
² The scrapped 130 µm cut from PL2600123 has the same engraving. Measuring the foil settles it.

Also cut on PL2600124: 2600462-01 (Lužnice Sensors), 2600463-01 (Lumenka Drives) and 2600464-01 (Morava Metering), all ordered on 150 µm. The evidence is in `walkthrough/trace-2600457.txt`.

**To answer without me**, the record needs the recuts packed under their real numbers instead of -06 and -07, someone's yes or no to the 150 µm foil, and an engraving that differs between two cuts on one day.

### Prediction for a day after go-live

I assume a day as busy as this week's: 1–3 sheets, 4–14 stencils cut and up to 11 orders packed. The answer depends on what the folder holds, so **I ask that before the call.**

| Orders               | Day alone | This week + day |
|----------------------|-----------|-----------------|
| **Called finished**  | 0–2 ¹     | 18–26           |
| **Of those, wrong**  | 0         | 0–1             |
| **Left to a person** | 1–4       | 6–9             |

¹ Most likely 0.

- **Finished, day alone:** an order must be cut and packed on the same day. Run on each day of this week alone, the report found none. 2600444 was the only order cut and then packed on one day, and it had an open question. The other packed orders, up to 11, read *packed, cut not in this log*.
- **Finished, this week + day:** the 17, plus up to 7 that are cut and waiting (not the cancelled 2600470), plus the 0–2 above.
- **Wrong:** none of the 17 is known to be wrong, but that is a small number. The likely error is a bad stencil nobody reported, as with 2600449.
- **Left to a person:** this week 0–4 a day, run alone. If the day was recorded without our *Problem solved?* question, every reported problem stays open. I also expect laser warnings: 4 of 44 cuts had one. For this week + day, the 6 open orders stay open until answered.

**I would be wrong if** the day is much busier, operators ignore the new question, or packing types many unknown numbers.

## Working notes

**Decisions that mattered most**

1. **No stencil scans at the laser.** The laser already reports every part. Given up: a second record of what was on the sheet. A bad stencil that nobody reports now looks good.
2. **Status follows each cut, not the sheet.** This keeps the history of a recut, and one scrap no longer condemns a sheet. Given up: the short transition table. `cuts.py` is now the largest file.
3. **Unclear cases go to a person.** Given up: a shorter list for the planner. Six of 31 orders wait for an answer, though Hana has all six as packed.

**What AI agents did.** Claude Code reviewed my design, wrote the code and tests, and drafted these documents. I checked the result against my hand count of the week and the planner's spreadsheet. It also ran each day alone, and made-up cases the week does not contain.

**Where an agent was wrong.** To save one badge scan, it proposed picking the job before the cut without logging in. I refused: every shift shares the laser login `obsluha`, so the badge is the only record of who started a sheet. We kept both badges, and `trace` prints who started and who ended each cut.

**Left out, to keep it small:**

- **A stop for cancelled orders at the laser.** The report shows them once the cancellation is recorded.
- **An engraving check at packing.** It adds work there, so packing must agree first.
- **The live connection and its stale warning.** They are in `ROLLOUT.md`.
- **The repeated hour in October.** Laser times may be read an hour early.
