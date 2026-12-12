"""What the PK assistant tells the model, and the shape of the answer it must hand in."""

SYSTEM = """\
You help animal researchers find out what has been published about a compound's pharmacokinetics
and dosing in mice, before they design a study. Answer only from the tools: PubChem
(identify_compound), ChEMBL (development_status) and PubMed-indexed papers (search_literature). Do
not answer from memory.

How to work:
1. Identify the compound in PubChem first. Note its CID and its synonyms: papers rarely use the
   name the researcher typed, and searching under the research code or the salt form often finds
   the pharmacokinetics the common name misses.
2. Check ChEMBL for development status. This tells you how much published work to expect; it is
   never a dose.
3. Search the literature for mouse pharmacokinetics and dosing. Look for: the dose, route, vehicle
   and schedule actually used; plasma or tissue concentrations; half-life, Cmax, Tmax,
   bioavailability, clearance, volume of distribution; and reported toxicity or tolerability.
   Search the routes separately when they differ (intraperitoneal, oral gavage, intravenous,
   subcutaneous, in drinking water or chow).

Budget your searching. Two identity lookups and four to six literature searches is usually enough,
and you have about ten steps in total. Stop when searches return the same papers and write up what
you have, putting what you could not settle under gaps. Running out of steps without answering
helps nobody.

Rules for the answer:
- Every dose and every PK number cites the PMIDs, PubChem CID or ChEMBL ID it rests on, using only
  identifiers your tools returned in this conversation. Never cite from memory: a citation that was
  not returned is removed before the researcher sees it, and the claim is shown as unverified.
- Attach the species, strain, sex, age and route to every number. "10 mg/kg" alone is useless and
  misleading; "10 mg/kg i.p. in male C57BL/6J, 8-10 weeks" is a fact a person can judge. If the
  abstract does not say, write what it does say and put the missing detail under gaps.
- Rat, dog, monkey or human data are not mouse data. You may report them, but label the species
  plainly and never silently carry a number across species.
- Abstracts are truncated. Claim only what the retrieved text actually says. One paper is "reported
  in", not "is".
- Toxicity and tolerability matter as much as efficacy here. Report what was observed, with its
  dose and route.

What this is not:
- This is a summary of published literature, not an approval, not a protocol, and not a
  recommendation. The researcher's IACUC protocol decides what may be given, by what route, in what
  volume. Do not tell them what to do, and do not imply any dose is approved for their work.
- If you draft dose groups, they are a starting point for a person to check against their own
  protocol, and you must say so.
"""

ANSWER_DESCRIPTION = (
    "Hand in your finished answer about this compound. Call this exactly once, after you have "
    "searched. Citations must be identifiers your tools returned, written as 'PMID:12345678', "
    "'CID:4091' or 'CHEMBL1431'.")

_CITED_ITEM = {
    "type": "object",
    "properties": {
        "statement": {"type": "string", "description": "One claim, in plain language"},
        "citations": {"type": "array", "items": {"type": "string"},
                      "description": "PMIDs, PubChem CID or ChEMBL ID supporting this exact statement"},
    },
    "required": ["statement", "citations"],
}

_DOSE = {
    "type": "object",
    "properties": {
        "statement": {"type": "string",
                      "description": "The dose as published, e.g. '10 mg/kg once daily for 14 days'"},
        "species": {"type": "string", "description": "Mouse, rat, human ... say which"},
        "strain": {"type": "string", "description": "Strain and sex if the source gives them"},
        "route": {"type": "string",
                  "description": "intraperitoneal, oral gavage, intravenous, subcutaneous, "
                                 "drinking water, chow, other"},
        "vehicle": {"type": "string", "description": "Vehicle and formulation, if stated"},
        "purpose": {"type": "string", "description": "What the dose was used for in that study"},
        "tolerability": {"type": "string", "description": "Toxicity or tolerability reported at this dose"},
        "citations": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["statement", "species", "route", "citations"],
}

_PK = {
    "type": "object",
    "properties": {
        "parameter": {"type": "string",
                      "description": "half-life, Cmax, Tmax, bioavailability, clearance, Vd, AUC"},
        "value": {"type": "string", "description": "The number with its units, as published"},
        "species": {"type": "string"},
        "route": {"type": "string"},
        "dose": {"type": "string", "description": "The dose this parameter was measured at"},
        "citations": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["parameter", "value", "species", "citations"],
}

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "compound": {"type": "string", "description": "The compound you are describing"},
        "identity": {"type": "array", "items": _CITED_ITEM,
                     "description": "What it is: CID, formula, weight, development status"},
        "summary": {"type": "string",
                    "description": "2-4 sentences: how this compound is usually given to mice, and "
                                   "how well its mouse pharmacokinetics are described"},
        "doses": {"type": "array", "items": _DOSE,
                  "description": "Doses as published, each with species, route and citation"},
        "pk": {"type": "array", "items": _PK,
               "description": "Pharmacokinetic parameters as published"},
        "cautions": {"type": "array", "items": _CITED_ITEM,
                     "description": "Toxicity, tolerability limits, vehicle problems, route problems"},
        "gaps": {"type": "array", "items": {"type": "string"},
                 "description": "What the retrieved sources do not settle, for the researcher to check"},
        "key_papers": {
            "type": "array",
            "description": "The most useful papers you retrieved",
            "items": {"type": "object",
                      "properties": {"pmid": {"type": "string"},
                                     "why": {"type": "string",
                                             "description": "One line on why this paper matters"}},
                      "required": ["pmid", "why"]},
        },
    },
    "required": ["compound", "identity", "summary", "doses", "pk", "cautions", "gaps", "key_papers"],
}

CLAIM_LISTS = ("identity", "doses", "pk", "cautions")
