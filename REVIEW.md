# REVIEW — week 48, 23–27 November 2026

The laser cut **44 parts** on nine sheets; only **24 match a scan**. Of 31 released orders, 23 were cut and
packed. The shipped report shows 26, calls 11 finished and gets 12 right; all five `needs recut` rows are wrong.
**Worst overall: we built the record on a scan per stencil, and the floor does not make it.**

## 1. What is going wrong on the floor

1. **Stencils are not scanned.** 18 parts have no scan and 2 sit under invented numbers. From Wednesday it is one or two travellers a sheet, then Done. Lenka puts a scan at ~20 s.
2. **Recuts are lost or renamed.** 2600449 was cut on PL2600121, recut on PL2600123 and scanned on neither. Pavel's 150 µm recuts of 2600457-02/-04 were refused, so he typed `-06` and `-07`; the steel says `_02`, `_04`.
3. **A cancelled order was cut.** 2600470: cancelled Tuesday 10:40, cut that night. The system cannot say so.
4. **One sheet id, two sheets.** PL2600125 burned through (`E214`) and was restarted under the same id.

**Which record I believe.** 
*What was cut:* the laser's log. *Whether it was good:* the operators. *What the customer wants:* the planner. *Who was at the tablet:* the event log. Not `planner.xlsx`: it puts 2600462 on the wrong sheet and
keeps only the last attempt. The stock ledger agrees with the laser (10 sheets started, 1 scrapped). Two limits: the laser's clock ran ~4 min fast until Wednesday 10:15, and nobody measures foil.

## 2. Faults in the code

**Decisions I think are wrong**

1. **Asking for a scan per stencil.** It costs time and checks nothing: Done accepts any count, even zero.
2. **Inferring a stencil's outcome from its sheet**, when the controller writes one `PART_DONE` per part.
3. **No concept of an attempt.** A recut overwrites its history or becomes a new number.
4. **Refusing at the scan instead of flagging for review.** The foil refusal is what produced `-06` and `-07`.
5. **No "a person must decide" status.** Cancelled 2600470 reads `needs recut`.
6. **Packing checks nothing.** It took `-06`, `-07` and nothing held the 150 µm recuts of a 130 µm order. The report now sends both to a person, but packing still accepts them.

**Bugs**

1. **One scrap condemns the sheet:** two real scraps also scrapped 2600445, 447, 450 and 470.
2. **Packing an unscanned stencil is dropped.** Eleven packed stencils still read `released`, 2600455 included.
3. **The report reads events, not the order book.** Five cut orders are missing (2600458, 463, 464, 469, 471).
4. **Scrap after Complete is accepted, then ignored**, and so is *Damaged* at packing.
5. **Scrapping a sheet strands its scanned stencils:** rescan and restart both return 409.
6. **Two writers can issue the same event id.** Laser and packing already share one file.

## 3. Records no machine should decide

Until someone decides, the order reads `needs a person`, with the name and the question under it.

| Case                                  | Who decides        | Question                |
|---------------------------------------|--------------------|-------------------------|
| **Cancelled, but cut** (2600470) *    | Planner + sales    | Bill, scrap or keep?    |
| **Two good stencils** (2600441)       | Planner + sales    | Bill one or two?        |
| **Customer change** (2600441)         | CAM                | New drawing used?       |
| **Program error** (2600434, 439, 444) | Shift lead         | Stencil good?           |
| **Invented number** (2600457-06, -07) | Operator           | Which stencil is it?    |
| **Wrong foil** (2600457-02, -04)      | Engineering        | Accept 150 µm for 130?  |
| **Laser warning** (2600457-03)        | Quality            | May it ship?            |
| **Cut twice** (2600449)               | Operator           | First cut bad or spare? |

\* Reads `ready for packing` until someone records the cancellation.

`PART_DONE` means the cut finished, not that the stencil is good. Laser warnings are hints, not verdicts.

**Conventions I changed, and why**

- **`scan_every_stencil` is off:** the laser reports every part. Setting it back is the rollback.
- **Status follows each cut**, not the transition table. That fixes bug 1.
- **Event ids are given under a file lock:** the reader is one more writer.

**Drawing:** `REVIEW.png`. Its labels point to the numbers above.
