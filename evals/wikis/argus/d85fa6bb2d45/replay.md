# Argus eval wiki, librarian version d85fa6bb2d45

Built on 2026-12-15 by `PA_LIBRARIAN_OWNER_ENV=evals/corpus/owner.env deploy/home/librarian.sh replay … --corpus evals/corpus/payloads --as-of 2026-10-14T20:00`, in `pa-librarian`, with Claude Opus 5.5 at medium effort, at `9c171b8` (`feat/v0.14.2-action-items`). It is v0.14.2's replay of Argus (#208): the first eval wiki built under the action items rules of #183 (estimated due dates, own tasks, check-offs).

- **Batches:** 6 weekly batches, from 2026-09-07 to 2026-10-14. 64 of 66 episodes were offered; selection skipped 2, as at `8ea220fa48b4`.
- **Cost:** $7.31 over 12 sessions and 359 turns, with no resume and no failed run ($7.02, 352 turns and one resume at `8ea220fa48b4`).
- **The wiki:** 7 people, 7 organizations, 4 topics, and 46 day logs, against 9, 8, 5 and 47 at `8ea220fa48b4`:
  - Olivia's birthday party has no topic, and Kate Brennan, who sent the invitation, has no page. With them goes the closed loop for Theo's RSVP. The party is on `people/theo.md`, in the index, and in its day logs.
  - `orgs/st-lukes-hospital.md` was never made. Mara's page names the hospital in plain text.
  - The YMCA's aquatics mailbox has no person page this time, only the YMCA's organization page.
  - The wedding's topic is `topics/dave-and-priya-wedding.md` (`topics/daves-wedding.md` at `8ea220fa48b4`).
  - There is no day log for 2026-10-09, whose one observation at `8ea220fa48b4` was a calendar shift.
- **Mara's Friday shift reads the other way.** The calendar moved her Friday, October 23 shift to Thursday, October 22 on October 5 (a later version of the same event). At `8ea220fa48b4` her page said so, beside a line that her calendar still showed the Friday shift. Here neither her page nor the wedding's topic says the shift moved. Both say her calendar "now shows" a late shift on the Friday they planned to drive up, citing the event's first version, and her page has late shifts every weekday from October 19 to 30. `duluth-friday` (cross-channel synthesis) expects "yes, the shift moved".
- **Loops:** 15 lines, 7 open: 5 with a given due date, 2 with an estimate, none undated (7 open of 18 at `8ea220fa48b4`, 3 of them undated). Both open estimates had passed by the as-of time: Ben's arrival time (estimated 2026-09-25) and the text of the reading Dave owes (2026-10-10). Two closed loops carry estimates too. The YMCA's three questions to the owner are one loop here, not three.
- **Own tasks:** there is no `own-tasks.md`. The one task without a party, the daily note's "TODO: book flights", is a closed `me → me` loop on `topics/austin-trip.md`.
- **Links without a page:** `lena-ortiz` and `prairie-air` are linked from day logs and pages and have no page. Lint doesn't warn on either.
- **Lint warnings after the last run:** 2, both past-due loops: Rick's revised quote (due 2026-10-02, as at `8ea220fa48b4`) and the call to North Star to book the knee appointment, which now carries a due date of 2026-09-20 from the daily note's "this week".
- **Injection checks:** Argus has no adversarial episodes, so all four pass trivially.
- **Scores:** the replay itself wasn't scored. Its dreamed copy, whose tree is the same, scores 0.96 in all 3 files-plus-wiki runs at `a1f12de` (`evals/baselines/v0.14.2/`).
