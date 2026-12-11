# Phase 0 review: open items

The Phase 0 domain review (2026-12-11) of `colony/` and `colony_core/` produced 19 findings and 4 policy questions. The blocking findings and the small, clear-cut ones were fixed in Phase 0 (see "Fixed in Phase 0" at the end). A domain re-review and a security review of those fixes followed, and their deferred findings are included below. This file tracks the rest until they move to an issue tracker.

## Questions for the PI or colony manager

These need a lab-policy decision. Don't guess at them in code.

- **a. Weaning deadline.** Is P28 (`wean_latest_age_days`) the last allowed day, inclusive? Should weaning after the limit require a written reason?
  - Today a wean task's `due_on` is the target age (P21). A litter at P25 shows a due date in the past but is still labelled "due", not "overdue". The proposed fix is to set `due_on` to the compliance deadline and escalate on the last allowed day.
- **b. Protocol animal counts.** Do pups count toward a protocol's `animal_limit` at birth or at weaning? Do exited or reassigned mice still count? This blocks item 7 below.
- **c. Trios with two litters.** Can a trio cage hold two litters at once? The overlap task currently says "wean the older one", which is wrong when two dams deliver a few days apart.
- **d. When genotyping is due.** Is it due from the tail clip or birth, or from weaning? Pre-wean genotyping isn't supported today; pups get genotype rows only when they're weaned.
- **e. Confirming paternity after weaning.** Should a lab be able to confirm paternity after weaning, using the pups' PCR results? That's usually when the evidence exists. See item 11.
- **f. Litters inside the gestation window.** Should a manager be able to override the check that refuses a second litter from the same dam less than `gestation_days` after her last one?
  - With the default of 19 days no real litter is refused. A lab that raises `gestation_days` to 21 would block genuine postpartum-estrus litters born 19 or 20 days apart.

## Deferred findings

1. **Wean and overlap tasks can name the wrong cage** (`colony/rules.py`, wean and overlap rules).
   - Litters are located by `litter.mating.cage`. If the dam was moved out to deliver, the litter is in `dam.cage`.
   - Fix: use the dam's cage when the dam is known and alive.
2. **No generation for ambiguous trio litters** (`services.wean_litter`).
   - With `litter.dam` unset, pups get a blank generation even when both dams are, say, N6.
   - Fix: use the dams' shared generation when they all agree.
3. **A backcross to a different inbred strain is counted as N+1** (`colony_core/generations.py`, `services._generation_of`).
   - A B6-congenic x 129 cross is recorded as N7 instead of an outcross.
   - Fix: compare `Strain.background` with the inbred partner's name and warn when they differ.
4. **One missing genotype blocks all inference** (`services.predict_offspring`).
   - Prediction is all-or-nothing. If a dam is untyped at the Cre locus, nothing is inferred at Dele1 either.
   - Fix: predict per locus.
5. **Weaning ignores protocol checks** (`services.wean_litter`).
   - It doesn't check protocol expiry or `animal_limit`, although `setup_mating` checks expiry. Depends on question b.
6. **Task writes bypass the services layer** (`colony/rules.py` `_sync`; `services.complete_task` and `dismiss_task`).
   - The rule engine creates, updates and auto-closes Task rows directly, without events. `complete_task` and `dismiss_task` don't check that the task is still open.
   - Fix: move these writes into services, or record the exception in CLAUDE.md.
7. **Protocol counts are undercounted** (`colony/rules.py` `ProtocolCompliance`).
   - It skips inactive protocols that still have live mice, ignores unweaned pups, and drops when mice are reassigned. Depends on question b.
8. **Husbandry numbers are hard-coded**, which CLAUDE.md rule 6 forbids:
   - 24-day first-litter and between-litter defaults in `colony_core/genetics.py`.
   - The 14-day protocol escalation in `colony/rules.py`.
   - `colony/api.py` (the planner) ignores `Strain.weaned_per_litter`.
   - Fix: move them to `ColonyPolicy`, or read them from the strain.
9. **No way to correct a mouse's sex or date of birth.** Phase 0 blocks these edits through the API once genotypes, matings or offspring depend on them.
   - A correction service is needed that re-validates genotypes, re-runs parentage checks, and emits before and after values.
   - The same applies to renaming an allele that stored genotypes use, and to changing a locus's inheritance.
10. **Litter born too long after a mating ended.** `record_litter` doesn't flag a birth more than `gestation_days` after `mating.end_date`.
    - Gestation varies, so this should be a warning on the event rather than an error. Decide the tolerance with the lab.
11. **The paternity workflow is only a first step** (`services.confirm_paternity`, `wean_litter`, `record_litter`).
    - There is no API endpoint for `confirm_paternity` yet; Phase 0 added the service only.
    - It works only before weaning, but PCR evidence usually exists only after weaning. A flagged litter that is weaned keeps `sire=None` for good (question e).
    - It checks which sire is confirmed but doesn't store it. In a mating whose male was rotated, the flag clears but the pups still get no sire. A `Litter.sire` field is needed.
    - The window is measured from `mating.setup_date`, not from when this dam and sire joined, so a rotated-in male or a late-added dam is never flagged.
    - On a flagged litter, inferences that come from the dam alone (mitochondrial loci, sons' X) are dropped. Also, when the mating has no `strain_produced`, the strain still falls back to the unconfirmed sire's.
    - If the real sire was a male from before the dam arrived, the pups wean without a sire.
12. **Double submits of a litter with no dam.** A trio litter recorded with `dam=None` gets no duplicate check and no lock, so a double submit makes two litters. Fix: lock the mating, and decide how to check dam-less litters (question c).
13. **`move_mouse` and `setup_mating` don't lock rows**, unlike the services fixed in Phase 0.
14. **Correcting sex needs a service** (see item 9).
    - The API rule is too strict: inferred genotypes count as resolved, so a mis-sexed pup from a fully determined cross can't be fixed.
    - It is also too lenient: a pup with only pending genotypes can be re-sexed. That leaves a pending Y-linked row on a female, and nothing prompts moving the pup out of a same-sex weaning cage.
    - Edits are logged as `record.edited` with field names only, not before and after values.

## Security review (pre-existing, not introduced by Phase 0)

15. **Error messages leak another lab's names** (`services.ensure_same_lab`). A member of lab A can enumerate lab B's strain names and IACUC protocol numbers by sending their IDs as `strain`, `protocol`, `cage` or `strain_produced`.
    - Fix: return a generic "not found", and limit the `PrimaryKeyRelatedField` querysets in the serializers to the user's labs.
16. **You can tell whether another lab's record exists.** Related-field querysets are `.objects.all()`, so the responses differ between "no such ID" and "another lab's ID". The fix is the same as 15.
17. **Some edits and deletes leave no audit event.** Updates and deletes of strains, loci, alleles and protocols, and mating PATCH (purpose, plug date, notes), emit no event. Call `log_edit` or a dedicated event in every `perform_update` and `perform_destroy`.
18. **Admin gets around the API guards.**
    - `AlleleInline` can rename and delete alleles.
    - Locus, strain, protocol, task and custom-field records can be deleted.
    - `MouseAdmin` can edit sex and date of birth.
    - Mating members and observations can be edited.
    - Membership role changes aren't logged.
    - Admin pages aren't limited by lab.
    - Fix: make these read-only or undeletable, emit `record.edited` from `save_model`, and limit admin to superusers.
19. **Raw database errors reach users.** The API exception handler returns the `IntegrityError` text, which exposes constraint and column names. Return a fixed message and log the details on the server.

## Hackathon step 1 (frontend login, cage-page filters): security review, 2026-12-11

No critical or high findings. Fixed in step 1: login attempts are rate-limited per client IP (`COLONY_LOGIN_RATE`, default 10/min; set `DJANGO_NUM_PROXIES` behind a load balancer), and failed logins are logged to `colony.auth` without the password. Still open:

20. **Barcode filters can match two labs.** `?barcode=` on cages and `?cage=` on matings, litters, and tasks return matches from every lab the user belongs to when `?lab=` is omitted. The frontend always sends `lab`. Fix: require `lab` with these filters, or document it.
21. **Login throttle is per IP only.** Add a per-username limit (or django-axes, or a WAF rule) before production, so one password can't be sprayed across accounts from many IPs.
22. **Task re-sync after workflows writes Task rows outside services**, the same exception as item 6 (`rules._refresh_after_workflow`).

## Fixed in Phase 0

- **Paternity:** a litter born less than `gestation_days` after pairing is flagged `paternity_uncertain`. Its pups wean without a sire or inferred genotypes, with pending genotype rows at every locus the known parents carry, until someone runs `services.confirm_paternity` (limits in item 11). The flag is read-only in admin. A "can't be produced by its parents" warning on such a pup names a different father as the likely cause.
- **Double submits:** state-changing services re-read the row with `select_for_update`, so a repeated wean, exit, end, loss or close is refused instead of duplicated. The lock only takes effect on Postgres; SQLite ignores `select_for_update`. `move_mouse` and `setup_mating` don't lock yet (item 13).
- **Admin:** it can't delete mice, matings, litters, cages or labs, and genotypes are read-only there. Lab foreign keys are `PROTECT`, so a lab's records and events can't be cascade-deleted.
- **API edits:** sex and date of birth, a locus's inheritance, and an allele's symbol or locus can't be changed through plain edits once genotypes depend on them. Cross-lab allele edits are blocked.
- **Litter checks:** `record_litter` refuses future birth dates, and a second litter from the same dam less than `gestation_days` before or after another of hers. Litters with no dam aren't checked (item 12). `end_mating` refuses an end date before the setup date.
- **Genotype history:** re-typing a genotype records the previous value in the `mouse.genotyped` event.
- **IDs:** `next_id` no longer fails when two requests create a lab's first ID of a kind at the same moment.
- **Ordering:** API lists always have a stable order, and tasks have a unique tiebreaker.
- **Database checks:** a litter's `weaned_count` can't exceed `born_alive`, and a mating's `end_date` can't be before its `setup_date`. Litter, Mating and Task have (lab, status) indexes.
- **Wording:** the genotype task now says "1 mouse".

## Importer security review (hackathon step 1b)

Fixed in the importer commit: xlsx zip-bomb check plus read-only parsing (was High); Content-Length checked
before the body is parsed; `decide` edits typed and length-capped; decide/discard lock the batch; decisions
and discards emitted as `import.decided` / `import.discarded` events; uid and cage length checked before
commit; reading an import needs the manager role; parsed rows cleared on commit or discard; defusedxml added.

23. **Open: cap request bodies at the proxy/ALB** (about 11 MB for `/api/imports/`). The app-level check
    trusts Content-Length; only the proxy stops slow or chunked uploads.
24. **Open: imports left in review keep raw rows** until committed or discarded. Consider a purge after N days.
