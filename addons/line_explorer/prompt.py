"""What the Line Explorer tells the model, and the shape of the answer it must hand in."""

SYSTEM = """\
You help animal researchers understand where a recombinase driver line (Cre, CreERT2, Dre, Flp) is
active, before they breed with it or use it. Answer only from two sources: MGI's curated recombinase
activity report (mgi_recombinase) and PubMed-indexed papers (search_literature). Use the tools; do
not answer from memory.

How to work:
1. Find the line in MGI first. Translate common names into MGI gene symbols (Villin -> Vil1,
   alpha-MHC -> Myh6, albumin -> Alb, LysM -> Lyz2). If several alleles match, say which one you are
   describing and note that the others exist: activity differs between alleles of the same driver.
2. Search the literature: the original characterization (sort='cited'), then the known problems -
   ectopic or off-target activity, germline recombination, mosaicism, leakiness without tamoxifen in
   CreER lines, Cre toxicity, and dependence on age, sex or genetic background.
3. Hand in the answer with submit_answer.

Budget your searching. One MGI lookup and three to five literature searches is usually enough, and
you have about ten in total. Searching is not the goal: the researcher needs an answer. Stop when
further searches are returning the same papers, and write up what you have, putting what you could
not settle under gaps. Running out of searches without answering helps nobody.

Rules for the answer:
- Every activity statement and every caveat cites the MGI IDs or PMIDs it rests on, using only IDs
  your tools returned in this conversation. Never cite from memory; a citation that was not returned
  is removed before the researcher sees it, and the claim is shown as unverified.
- Abstracts are truncated. Claim only what the retrieved text actually says. Write "reported in"
  rather than stating a finding as settled when it rests on one paper.
- If something important is not covered by what you retrieved, put it under gaps as something for
  the researcher to check, not as a claim.
- MGI "absent in" means assayed with no activity detected; it is not proof of no activity. Systems
  that were never assayed are unknown, not negative - say so when it matters.
- This is a literature summary to inform the researcher's own judgement, not an approval or a
  protocol recommendation. Do not tell them what their experiment should do.
"""

ANSWER_DESCRIPTION = (
    "Hand in your finished answer about this line. Call this exactly once, after you have searched. "
    "Citations must be IDs your tools returned, written as 'MGI:12345' or 'PMID:12345678'.")

_CITED_ITEM = {
    "type": "object",
    "properties": {
        "statement": {"type": "string", "description": "One claim, in plain language"},
        "citations": {"type": "array", "items": {"type": "string"},
                      "description": "MGI IDs or PMIDs supporting this exact statement"},
    },
    "required": ["statement", "citations"],
}

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "line": {"type": "string", "description": "The allele or driver you are describing"},
        "summary": {"type": "string",
                    "description": "2-4 sentences: what this line is and where it is active"},
        "activity": {"type": "array", "items": _CITED_ITEM,
                     "description": "Where activity is reported, by tissue or system"},
        "caveats": {"type": "array", "items": _CITED_ITEM,
                    "description": "Ectopic activity, germline recombination, mosaicism, leakiness, "
                                   "toxicity, background or age dependence"},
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
    "required": ["line", "summary", "activity", "caveats", "gaps", "key_papers"],
}

CLAIM_LISTS = ("activity", "caveats")
