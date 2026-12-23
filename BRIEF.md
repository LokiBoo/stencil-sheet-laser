# Stencil Sheet Challenge: Connect the Laser

Thanks for taking part. This exercise is built from a problem we have this month at our printed circuit board plant. We are putting our own shop floor software onto live orders there for the first time.

The plant cuts solder paste stencils on a laser. A stencil is a thin steel foil with an opening for every pad on a customer's board. Stencils of the same foil thickness are nested onto one steel sheet, so one sheet usually carries several customers' orders. Each stencil has a paper traveller with a barcode. The sheet has its own identifier.

Two people depend on what the floor records. The planner needs to know this week which customers' orders are finished, so they can be packed and invoiced. Quality needs the same record a year from now, when a customer sends a stencil back and asks how it was made. Today the record serves neither of them. The software records what operators scan, and the floor does not scan what we expected.

The laser keeps its own record. Its controller writes a job log of every nest it ran and every part it cut. Nobody at the plant has read it. Plant IT copied one week of it for you, and it is the same week as the scans.

**Alpha Build** is our manufacturing execution system (MES). The station service in this repository is the part of it that runs at the laser and at packing. Your job is to connect the laser to it, and to decide what people still have to record once the machine reports.

Everything in this repository is made up: orders, customers, people, numbers and the laser's log format. The way the floor behaves is taken from what we have seen.

You have **about 5 hours**, and we mean it. Stop at five with something honest rather than spend ten polishing. Use any tools you like. We expect you to use AI agents, as we do, and we score what you decide and how you check it. Most of the work here is judgement about a floor you have not seen, a machine you cannot touch and code you did not write. You will defend all of it with us on a call and then at the plant.

## Getting started

```
uv run pytest            # the existing tests, all passing
uv run python -m shopfloor.report    # what the planner sees for the week
```

| Path | Contents |
|---|---|
| `shopfloor/` | The station service. Append-only events, a stock ledger, and the rule that turns scans into order status |
| `data/events.jsonl` | One week of station events from the laser and packing |
| `data/stock.jsonl` | Sheet stock movements: issued, consumed, scrapped, returned |
| `data/orders.csv` | The stencil orders released to the floor that week, with due dates and the sheet each was nested on |
| `data/planner.xlsx` | The planner's own spreadsheet, kept beside the system |
| `data/laser/` | The laser controller's job log for the same week, one file a day, as plant IT copied it on Friday morning |
| `notes/` | Notes from two laser operators, the planner, the electrical test team, plant IT, and engineering about the new plant's second laser. The operators wrote theirs in Czech |

The week is small enough to read every record by hand. That is deliberate.

Traveller keys look like `2600431-01`, the job and the line. Sheets look like `PL2600118`. An event carries the traveller or the sheet it was scanned against, a status, the operator, and a payload. A void cancels an earlier event and names it. The service only allows a void on the latest step of a traveller.

Three weeks ago we shipped a first fix for this problem. It asks the operator to scan every stencil on a sheet at the laser. It is still in the code behind a setting.

## Task 1: what is going on, and what you would not ship (about 45 minutes)

Write **`REVIEW.md`, one page**, ranked, worst first.

- **What is going wrong on the floor.** Use the events, the stock ledger, the planner's spreadsheet, the notes and the laser's log. Where they disagree, say which you believe and why.
- **Faults in our code.** Some of it is a bug. Some of it is a decision we made that you think is wrong. We are more interested in the second kind.
- **Which records no machine should decide.** Some cases in this week have no correct automatic answer, even with the laser's log. Say which, who should decide each one, and what the planner should see until they do.

Add a drawing of how a sheet and its stencils move through the floor and the system, and where the record stops matching what happened. A phone photo of a paper sketch is enough.

## Task 2: connect the laser (about 2 hours 15 minutes)

Read the laser's log into Alpha Build, as events beside the operators' scans. In production your reader will run every few minutes against the share plant IT describes, while the laser is cutting.

Then design what the operator records at the laser, now that the machine reports, and change the service to match. Every record you ask for costs the operator time, and the floor has already dropped one fix that asked for too much. Count what your design costs per sheet, in scans and seconds.

Two people read the result.

- **The planner** has to be able to tell which orders are finished, which can go to packing, and which need someone to act, and who.
- **Quality**, a year later, has to be able to take any stencil back to how it was made. That means the sheet and foil it was cut on, the operator, and the original it replaced if it was a recut. Quality's view is a command, `uv run python -m shopfloor.trace <order>`. For each stencil of the order, it prints every attempt with its sheet, foil, operator, outcome and packing, and which record each answer comes from.

Show it as a walkthrough we can run. One sheet carries five orders. One stencil is cut badly and recut. The walkthrough ends on the planner's view, and on quality's view of the recut stencil.

Then run your change over this week. Where it cannot decide, it should say so rather than guess. Commit the output of `trace` for orders 2600457 and 2600449 beside the walkthrough's own output.

Keep it small and follow the conventions in the repository, or change them and say why in `REVIEW.md`. Add tests for the cases you think matter. The existing tests pass, which does not mean the code works.

## Task 3: how do you know? (about 45 minutes)

Answer in your README, under the heading **How you know**.

Your change calls some of this week's orders finished. How many of them really are, and how do you know? A test that you or an agent wrote for your own code does not count. Check against evidence that your change does not use to decide. Give the number, and say what you could not check.

Next, a year from now, Sázava Robotics sends back two stencils from order 2600457. They say both print too much paste. The laser's engraving on one reads `2600457_02 26.11.26`, and on the other `2600457_04 26.11.26`. Our record says -02 and -04 were scrapped. Say what these two stencils are, how each was made and where, and which other customers' stencils were cut on the same sheet. Give the evidence for each answer, and say what your record would have to hold for quality to answer this without you.

Then predict what your change will report for a day after go-live, which you have not seen. Say how many orders it will call finished, how many of those you expect to be wrong, and how many it will leave to a person. Give numbers or ranges, and say what each one rests on, including what you assume about how busy the day is.

On the call we run your change on that day and compare it with your prediction. The day comes as a folder laid out like `data/`, with `events.jsonl`, `stock.jsonl`, `orders.csv` and `laser/`. Your report and `trace` must run on such a folder with `--data`, as the shipped report does.

## Task 4: Monday, and the year after (2 pages maximum)

Write **`ROLLOUT.md`**. Assume your change goes onto live orders next Monday, and that you are at the plant for two weeks.

- **Getting the log while the laser runs.** How the log reaches Alpha Build every day without a USB stick, under the maker's rules in `notes/laser-controller.txt`. Say what happens when the link drops for an hour, and how the planner finds out.
- **The second laser.** `notes/new-laser.txt` describes the new plant's second laser. Say how both lasers feed the same record, and whether we buy the barcode reader.
- **Whether your design works on our floor**, and what you need from us first. Name what it assumes that this week cannot show you, and how you would check each assumption before the first sheet, and with whom. Say what you measure, in a form the plant can check without you, and how you will know whether every shift is using it.
- **What the record keeps**, so that an answer already given to quality stays true. Take three cases. A planner corrects a record by hand months later. You fix your rule and replay a month of events. The laser's maker updates the controller and the log format changes.
- **What belongs in the product.** Alpha Build will connect many kinds of machine at several plants. Say what your reader becomes in the product, what every machine connection shares, and what stays this laser's configuration. Say who supports it after you leave, and what you hand them.

Positions, not options. Where you would need an answer from the plant before committing, ask the question in the document.

## Working notes

End your README with half a page headed **Working notes**. Name the two or three decisions that mattered most, and what you gave up for each. Say what you gave to AI agents, how you checked what came back, and one place an agent was wrong. Say what you left out, and why. On the call we will pick one of these decisions and ask how you reached it.

## Submission

Your own repository or an archive, containing:

- `REVIEW.md` and its drawing
- your log reader, your change to `shopfloor/`, the `trace` command, their tests and the walkthrough
- the output of `trace` for orders 2600457 and 2600449
- `ROLLOUT.md`
- a README that runs your walkthrough, with **How you know**, ending with your working notes

## After you submit

- **Review call, 90 minutes, video.** You walk us through it for 20 minutes. We hand you a later copy of one log file and you run your reader on it. Then we run your change on a day after go-live and compare it with your prediction. We work through that day together, with your own tools, for 30 minutes. Then we design with you how your work would run at the plant, with both lasers, and what happens when it fails. The rest is your questions.
- **At the plant, 90 minutes.** You spend time with a laser operator during a shift, then tell the shift lead and us what you saw. This is observation and discussion only. You will not be asked to do any work on live production.
