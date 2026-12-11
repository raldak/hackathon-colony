---
name: review-pitfalls
description: Recurring colony-domain review findings from the Phase 0 review (2026-12-11); recheck these on every colony/ change
metadata:
  type: project
---

Phase 0 review on 2026-12-11 found these. Recheck each time, because they are easy to reintroduce:

- Litter location: rules (wean, overlap) used `litter.mating.cage`. When a dam is moved out to deliver, the litter is with `litter.dam.cage`.
- Wean task `due_on` = birth + wean_age_days, while the label stays "due" until wean_latest_age_days. As a result, past-due dates show up on tasks labelled "due". Ask whether the P28 limit is inclusive.
- wean_litter links the single sire and infers genotypes even when record_litter flagged "pregnant on arrival" (born < gestation_days after pairing).
- Workflow services (wean_litter, record_exit, end_mating) don't select_for_update the row they check. A double submit creates duplicate pups.
- Admin allows deleting Mouse/Mating/Litter. GenotypeInline bypasses canonicalization.
- API PATCH can change Mouse.sex/dob/protocol, Locus.inheritance, and Allele.symbol/locus directly. Changing these invalidates stored genotypes, and an Allele PATCH can point it at another lab's locus.
- run_rules writes Task rows outside services and emits no events.

**Why:** these are the places where tests passed but the biology or compliance was wrong.
**How to apply:** grep for these patterns first when reviewing services.py, rules.py, api.py, or admin.py.

Open lab-policy questions as of 2026-12-11 (no answers yet): do pups count toward protocol limits at birth or at weaning; is P28 inclusive; are trios with two litters allowed; is genotyping due from birth/tail clip or from weaning; does late weaning need a reason.
