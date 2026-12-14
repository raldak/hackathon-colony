# Feature guide

A closer look at each part of Colony: what it does, and the rules it keeps so the records stay trustworthy. For setup, see the [README](../README.md).

## Importing a spreadsheet

The **Import** tab (manager role) takes a colony workbook (.xlsx) or .csv, such as a lab's genotyping log with a breeding-pair sheet. Nothing is written until a person has reviewed it:

1. The reader finds the header rows and recognizes columns by name (Mouse ID, Sex, DOB, MOM/DAD ID, `<gene> Genotype`, Status, Event Date, Cage #, Breeding Cage #, Project, Notes). Merged Cage # cells are filled down, and stacked pair tables with title rows are read as one sheet.
2. **Value checks**: each distinct value is interpreted once (for example `Cre+` → `Tg/?`, `fail` → pending re-genotyping, `Transferred` → moved between cages). Guesses are yellow until confirmed.
3. **Rows**: every mouse, founder parent, and breeding pair is green (ready), yellow (confirm), or red (fix or skip), with the reason: duplicates, disagreements with another sheet, missing exit dates, parents of the wrong sex, genotypes the recorded parents can't produce, lost ear tags, and more. Rows can be edited in the import without changing the spreadsheet, confirmed one by one or by kind, or skipped.
4. **Commit** writes everything in one transaction through `colony.services` (`import_mouse`, `record_genotype`, `mark_genotype_pending`, `setup_mating`, `record_litter`, `record_wean_history`, `close_cage`), so the normal checks and the audit trail apply. Cages left with no live mice are closed on their last exit date.

Real exports belong in `imports/` (git-ignored); tests use synthetic workbooks only.

## Line Explorer

The **Lines** tab answers one question: where is a recombinase driver line (Cre, CreERT2, Dre, Flp) active, and what is known to go wrong with it? Ask for a line (`Vil1-cre`) or a question about one.

The assistant may use two read-only tools: MGI's curated recombinase activity report, and PubMed-indexed papers through Europe PMC. It then hands in a structured answer, and the server checks it before anyone sees it:

- Every citation must name a record those tools returned **in that request**. Invented or mistyped IDs are removed, the removal is shown, and a claim left with no citation is marked unverified.
- Alongside the written answer, the page shows the MGI table and the paper list unchanged, straight from the sources, so the answer can be checked against them.
- MGI's "assayed, none found" is kept distinct from "never assayed"; the page says so.

Answers are cached for a day per question. What leaves the app is the typed question and public identifiers only — never a colony record, mouse ID, lab name or person. It is a reading aid, not advice about an experiment, and not an approval.

## Studies and cohorts

The **Studies** tab runs an in vivo experiment from cohort to freezer box.

**Building a cohort.** Set filters (sex, age, how many per group) and the app lists who could be used — and, for everyone else, why not: an active breeder, an animal already on another study, the wrong protocol. Those reasons stay on screen rather than the animal quietly vanishing from the list.

It then *proposes* a split. Nothing is written until a person confirms it. The split is stratified first (sex, litter, cage) and randomized inside each stratum, so one group can't end up with all the males; weight is handled by ranking animals and dealing them out of small blocks, which keeps group means close without making the split predictable. Where the result is weak — uneven groups, fewer animals than asked for, a group of one — it says so instead of looking tidy.

Every split runs from a **seed**, which is saved on the study. The same animals, groups and seed give the same split again, so the method section can be written honestly and a reviewer can check it.

**Running it.** Record each dose as it is actually given; the timepoints then count from that moment, so a dose given late moves its own collections. Collect a sample against a timepoint and it keeps the link back to the dose, so "how long after dosing was this really taken?" has an answer. Samples go into a square of a box, one sample per square; using a sample up frees the square.

Animals that leave the study are **excluded with a required reason** and stay on screen — a study has to be able to report its dropouts, not lose them.

## Readings and metabolic studies

A study's **Readings** section is where weights, intake and assay results go in while the study is
still running, and where the figure builds as they are typed.

Three shapes, and the measure decides which: **longitudinal** (body weight, food and water intake,
lean and fat mass, tumour volume) draws a line per group over days; **curve** (glucose or insulin in
a GTT, ITT or PTT) draws a time course with the area under it; **endpoint** (ALT, AST, ALP,
cholesterol, triglycerides, BUN, creatinine) draws one dot per animal with the group mean — never a
bar of means alone, which hides both n and the spread. A measure the catalogue does not know is
treated as an endpoint, because one dot per animal invents no structure the data does not have.

A tolerance test is a **session**, which carries its fast and its challenge dose with the readings:
a 6-hour and a 16-hour fast are different experiments. The area under the curve is trapezoidal on
the raw baseline and the app says so, because the incremental area is a different number and papers
rarely state which they used.

Re-recording the same animal, measure and day **overwrites and is logged as a correction** with
what it replaced — a second weighing is a correction, not a second data point. A round of readings
is all-or-nothing: half a weighing round written looks complete and is not. Summary statistics
(mean, SD, SEM, n) are computed on the server so the figure on screen and the export cannot
disagree; SD of a single animal is undefined rather than zero.

**On paper and back.** Print a recording sheet for a measure or a session — animals down the side,
dates or timepoints across the top, boxes to write in — fill it at the bench, then upload it as CSV
or paste it from a spreadsheet. The sheet's column headings are the ones the upload reads, and its
`#`, group, cage and notes columns are ignored on the way back. The upload shows every animal,
column and value before anything is sent, and a row it cannot place stops the whole file rather
than being skipped: a silently dropped row is how a group ends up with n=4 under a figure that says
n=6. Dates must be written `2026-12-11`; `11/12/2026` is refused rather than guessed.

## The methods section, written from the records

Every study has a **Methods (ARRIVE)** button. It drafts the ten essential items of ARRIVE 2.0
(Percie du Sert et al., PLoS Biology 2020) from what the study actually holds: the groups with
their doses and routes, the number of animals in each, the allocation and the seed it ran from,
who was excluded and why, the outcome measures and how they were recorded, the doses as they were
actually given, the species, strain, sex, age and weight of the animals, and the summary statistics
the figures use.

Two rules make it worth having:

- **No language model is involved.** Every sentence is assembled from database rows by ordinary
  Python, so the same study gives the same words every time and each item names the records it was
  built from.
- **A fact the records do not hold is listed as a gap, never written as prose.** The app does not
  know whether a power calculation was done, who was blinded, what the light cycle was, or which
  statistical test the analysis will use — so it asks for them. A study with no randomisation
  recorded gets an empty Randomisation item and a gap saying so, rather than the word "randomised".

The draft and its gaps copy together, so a pasted methods section cannot look finished when it is
not. It is a draft to check and finish, not a submission.

## The dashboard

The first screen answers the questions a Monday meeting usually spends twenty minutes
reconciling: animals by age, sex and strain; how full the racks are; what weans this week; and
which cages need a person. The figures refresh while you work, so two people quoting the screen
quote the same number.

Every threshold is the lab's own. Age bands are drawn at the policy's weaning age, minimum
breeding age and retirement age, and each band carries the number that drew it in its label, so a
lab that weans at P24 sees its own boundaries. A cage is measured against its own `max_occupancy`
and only falls back to the lab default when it has none.

Three things it will not do. It never invents an age for an animal whose date of birth nobody
recorded — those are counted under "age not recorded" rather than quietly called adults. It never
clamps a crowded cage to full; over the limit is reported as over. And "needs attention" is not a
second opinion: it is the urgent and high-priority tasks the daily rules already raised, grouped
by cage, so the dashboard and the task list can never disagree about the same cage.

## The colony sheet

Animals, cages and matings in a grid for people who arrived from a spreadsheet: click a header to
sort, type in the filter row to narrow on several columns at once, double-click a cell to edit,
Enter to commit, Escape to put it back. Select rows and set one column across all of them.

It is a view onto the API, not a second way into the database. Every cell sends the request the
detail page would send, so a sex that genotypes depend on is still refused, a date of birth owned
by a litter is still refused, and a cage change goes to the move endpoint and lands in the
animal's history as a move. The server's reason appears in the cell it belongs to. Bulk edit is a
loop over single rows: fifty rows with three illegal ones write forty-seven and name the three.

Refreshed every fifteen seconds — the honest version of "live", and a number you can read in the
source rather than a socket that drops quietly.

## The calendar

A month of the colony, worked out from the records every time it is opened rather than stored, so
it cannot drift out of step with them. Births, matings set up, weans coming, litters expected from
a timed mating, protocol expiries, and every open task carrying a date.

Facts and predictions are drawn differently and labelled. A birth happened; a wean date is
arithmetic on the lab's weaning age; an expected litter is arithmetic on a gestation figure that
is really a range. The difference is border style rather than colour, so it survives a printout
and a colourblind reader, and the detail line names the number that produced it.

Tasks can be handed to a named person — only someone who is a member of the workspace, because
work assigned to somebody who cannot open it looks exactly like work somebody is handling.

**On reminders.** "Due now" can raise a desktop notification, once per task per day, if you turn
it on. These are browser notifications: this device, while the app is open in a tab. There is no
service worker and no push service, so nothing reaches a phone with the app closed, and the
button says what it does rather than claiming push.

## Samples, storage and histology

Collect against a timepoint from a clickable catalogue of 56 tissues in the order a dissection
goes, with whatever else the lab has typed before offered alongside. Samples go into a square of a
box, one per square, in a freezer > rack > box tree that can be shared between workspaces.

A **collection schema** is a named set of tissues the lab agreed on beforehand — the standard
necropsy, written down once. Pick a cage and a schema and the whole round goes in at once, which
is two interactions instead of thirty-six while somebody is holding forceps. The schema exists to
stop drift: when each person ticks their own list, one study ends up with "left kidney", "kidney
(L)" and both kidneys in one tube, and nobody notices until the analysis. Editing a schema never
reaches back into samples already in a freezer.

The round is all or nothing. Every sample ID leads with the animal it came from, so a tube found
loose in a box is traceable without the database, and a second sample of the same tissue gets a
suffix rather than a refusal. **Tube labels** print at cryovial size carrying the sample ID, the
animal, the tissue and the date.

A sample can be **prepped for histology**: fixative and time in it, cassette, block, orientation,
stains, sections cut and their thickness. Stages move forwards only — in fixative, processing,
embedded, sectioned, stained — and each step leaves an event behind it.

## Intake: genotyping files, gels and cage cards

The **Intake** tab reads what is already on paper. A genotyping file (Transnetyx, a core facility,
or your own spreadsheet, one column per assay or one row per result). A **photograph of a gel** —
it reports the bands it can see in each lane and recognises water and ladder lanes as controls, not
as lost animals; which band means which allele stays your call. A **photograph of a cage card** —
transcribed and lined up against what is on file.

Every one stops at a proposal: you see what it read, what it would change and what it refused to
guess, and nothing reaches the colony until a person says yes. The photograph is read and then
dropped; it is never stored.

## The cross planner

`/tools/crosses` needs no account and talks to no server. Pick the parents' genotypes at up to
three loci and it gives the Punnett distribution, the chance a pup is what you want, how many pups
and litters you need for a given confidence, and — if the cross is a poor way to get there — better
pairings, found by searching every combination of parents. It warns when a suggested cross gives
100 % of the target, because that means no littermate controls.
