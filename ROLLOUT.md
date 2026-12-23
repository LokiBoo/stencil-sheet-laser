# ROLLOUT — live orders from Monday, two weeks at the plant

**To build before Monday, not in this change:** the scheduled read, a start date so the first read skips the months already in `C:\Laser\Log`, and the last successful read on the report.

## 1. Getting the log while the laser runs

**We pull; nothing is installed on the controller.** An Alpha Build server reads `\\LASER01\Log` every minute with a read-only account and adds the new lines. Reading a line twice adds nothing, and a half-written last line waits for the next read.

**When the link drops for an hour, nothing is lost.** The controller keeps writing to its own disk, and the next read catches up. Until then new cuts are missing from the report. An order may read *not cut in this log* or *needs a person*, and that clears by itself.

**The planner finds out on the report.** Its last line shows the last successful read, not the last laser line, because an idle laser also writes nothing. After 15 minutes it reads *stale*; after 60, plant IT gets a message. Nobody wakes the night shift, who cannot fix a network point.

## 2. The second laser

**Same events, two readers.** Both lasers write `machine.job-started`, `machine.part-done` and so on, each under its own machine name. Status, report and `trace` do not care which laser it was.

**OPC UA keeps no history, so a missed change is gone.** The second reader runs all the time, on a box beside the laser. It compares `PartsDone` with the parts it saw. If they differ, it records a gap, and a person says what was cut. Its clock is set by NTP, so it needs no correction.

**Buy the barcode reader, 1 400 EUR.** Three of nine job names this week were not the plain sheet number. The operator scans the sheet, and its number travels with the job in `Job.ExternalReference`. Alpha Build could write that field for nothing, but it would record what the office expected, not the steel on the table. We scan the sheet, never the stencils.

## 3. Will it work on our floor?

Operators do less than today: badge, sheet and foil at Start, badge and sheet at Complete, and a scan only for a bad stencil. That takes 18–49 s a sheet. It rests on these assumptions:

| We assume                       | This week shows     | Check before with     |
|---------------------------------|---------------------|-----------------------|
| **Bad stencils are reported**   | 2 scrapped, 1 not ¹ | Lenka, Pavel, Radek ² |
| **Start and Complete are used** | 10 of 10 sheets     | Lenka, Pavel, Radek ² |
| **Parts named by traveller**    | 44 of 44 parts      | CAM operator ³        |
| **Packing scans everything**    | 1 order missed ⁴    | Ivana, at the rack    |
| **Cancellations are recorded**  | No way to do it yet | Hana, with 2600470    |
| **This week is typical**        | Only one week       | IT: older log files   |

¹ **The biggest risk.** The bad first cut of 2600449 was only mentioned at handover.\
² One shift beside each of them.\
³ Who names the parts, and who may add one at the controller?\
⁴ Hana has 2600462 as packed, but there is no scan.

**What we measure, each week and by shift.** The plant can count all of it without me:

1. **Report against rack.** Hana already walks the rack each morning. How many orders does the report get wrong? This week: one, 2600462, plus the cancelled 2600470.
2. **Sheets cut with both Start and Complete.** This shows whether every shift is using it. Target: all.
3. **Bad stencils recorded at the laser, against those found later.** If a shift records none, I go and look at that shift.
4. **Open questions older than two days**, by the person who has to answer.

Hana keeps her spreadsheet for the two weeks. She stops when the first count has been zero for five working days.
**If it fails:** set `scan_every_stencil` back to `true`, and the floor scans as before.

**Next step, not now: no paper travellers.** At the laser, the operator would pick a bad stencil from the list of parts just cut. At packing, a code engraved on the steel, different for each cut, would replace the traveller. We first need to know whether the laser can engrave such a code, and whether packing can read it. I would try it on one sheet after the two weeks, once the report matches the rack.

## 4. What the record keeps

**Events never change; status is worked out from them each time.**

- **A planner corrects a record months later.** The correction is a new event with a name, a time and a note. The old one stays, and `trace` shows who decided. Each answer sent to a customer is saved as sent, with its date and code version.
- **I fix the rule and replay a month.** The old and the new version run over the same events, and we list every order whose answer changes. The planner and quality see that list before the new rule goes live.
- **The maker changes the log format.** Lines we cannot read are kept with their full text and counted on the report, so it shows the same day. We then fix the reader and read the stored lines again. That second read still has to be built, and must be ready before the first controller update.

## 5. What belongs in the product

- **Shared by every machine:** the event names, reading twice without duplicates, keeping the original text, counting what cannot be read, showing the last successful read, and one rule: **a machine reports, a person judges.**
- **This laser's configuration:** the share, code page 1250, column order, date and decimal format, time zone, how job and part names become sheets and travellers, and `KALIBRACE`. Today these are constants at the top of `laser.py`; they move to a file per machine when the second laser arrives.
- **Support after I leave:** plant IT owns the share and the network. The product team owns the reader and the rule. The shift lead owns the open questions. I hand over the configuration, the tests, a one-page guide for *stale* and *could not be read*, and the four counts above.

## Questions for the plant

1. **Plant IT:** may we have a read-only account on the share, and the earlier months of the log? Can the network point be fixed?
2. **The maker:** can a part be removed at the controller, and is that logged? Will they tell us before an update?
3. **CAM:** can a customer change get a new revision in the part name? Without it, the log cannot tell a recut from the old drawing.
4. **Planning:** how often is `orders.csv` exported? We need it before every shift.
5. **Plant manager:** who accepts a different foil, who decides on a cancelled order, and how quickly?
