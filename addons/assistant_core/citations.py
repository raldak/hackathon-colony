"""
Grounding check: every citation in an answer must name a record the tools returned in this request.

Citations the model invented (or mistyped) are removed and listed in `problems`; a claim left with
no valid citation is marked unsupported so the screen can show it as unverified.
"""

from __future__ import annotations

import re

# The identifier kinds the sources hand back: PubMed, MGI, PubChem and ChEMBL. A bare number is
# read as a PMID, because that is the only one the model writes without its prefix.
ID_PATTERN = re.compile(r"\b(?:PMID:?\s*(\d{4,9})|(MGI:\d{3,9})|(CID:?\s*\d{1,9})|(CHEMBL\d{1,9}))\b",
                        re.IGNORECASE)


def normalize(raw: str) -> str | None:
    text = str(raw).strip()
    if re.fullmatch(r"\d{4,9}", text):
        return f"PMID:{text}"
    match = ID_PATTERN.fullmatch(text) or ID_PATTERN.search(text)
    if not match:
        return None
    if match.group(1):
        return f"PMID:{match.group(1)}"
    if match.group(2):
        return match.group(2).upper()
    if match.group(3):                      # CID 4091, CID:4091, cid: 4091 -> CID:4091
        return "CID:" + re.sub(r"\D", "", match.group(3))
    return match.group(4).upper()


def validate(answer: dict, allowed: set[str], claim_lists: tuple[str, ...]) -> tuple[dict, list[str]]:
    """Return (answer with only valid citations, problems found)."""
    problems: list[str] = []
    for list_name in claim_lists:
        for item in answer.get(list_name) or []:
            kept = []
            for raw in item.get("citations") or []:
                cid = normalize(raw)
                if cid and cid in allowed:
                    if cid not in kept:
                        kept.append(cid)
                else:
                    problems.append(f"removed citation '{raw}': not among the records the sources returned")
            item["citations"] = kept
            item["supported"] = bool(kept)
    for list_name in ("key_papers",):
        valid = []
        for paper in answer.get(list_name) or []:
            cid = normalize(paper.get("pmid", ""))
            if cid and cid in allowed:
                valid.append({**paper, "pmid": cid.split(":", 1)[1]})
            else:
                problems.append(f"removed key paper '{paper.get('pmid')}': not among the records returned")
        answer[list_name] = valid
    # IDs written into free text must also be real.
    for field in ("summary",):
        for match in ID_PATTERN.finditer(answer.get(field) or ""):
            cid = normalize(match.group(0))
            if cid not in allowed:
                problems.append(f"the {field} mentions {match.group(0)}, which no source returned")
    return answer, problems
