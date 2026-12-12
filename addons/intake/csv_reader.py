"""Read a genotyping result file the way the platform actually exports it.

Transnetyx, GeneTyper, a core facility's spreadsheet and somebody's own Excel sheet all describe
the same thing differently. Two shapes cover nearly all of them:

* **Wide** — one row per animal, one column per assay::

      Sample Code, Dele1, Cre
      M-0042,      HOM,   POS

* **Tall** — one row per animal per assay::

      Animal ID, Assay, Result
      M-0042,    Dele1, Homozygous

Nothing here decides what a result means. "POS" is a positive call for an assay, not a genotype:
whether that is ``Tg/0`` or ``Tg/Tg`` depends on the assay and the cross, and that is a question
for the person reading it. So this module reports what the file says, pairs it with the lab's own
allele vocabulary, and leaves the call to the screen that shows it.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field

MAX_ROWS = 2000
MAX_BYTES = 2 * 1024 * 1024

# People upload a gel photo or an .xlsx here by mistake all the time; say so rather than trying
# to read the bytes as a table.
IMAGE_SIGNATURES = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF8", b"RIFF", b"BM", b"II*\x00",
                    b"MM\x00*")
WORKBOOK_SIGNATURES = (b"PK\x03\x04", b"\xd0\xcf\x11\xe0")      # .xlsx is a zip, .xls is OLE2

# Column headers that name the animal rather than an assay. Compared case-folded, spaces and
# punctuation stripped, so "Sample Code", "sample_code" and "SampleCode" are one entry.
ANIMAL_HEADERS = {
    "animalid", "animal", "mouseid", "mouse", "ratid", "earatag", "eartag", "tag", "id",
    "samplecode", "samplename", "sampleid", "sample", "uid", "specimenid", "subjectid",
}
ASSAY_HEADERS = {"assay", "test", "target", "gene", "locus", "marker", "probe"}
RESULT_HEADERS = {"result", "genotype", "call", "outcome", "value", "zygosity"}
DATE_HEADERS = {"date", "resultdate", "rundate", "reportdate", "assayeddate", "completed"}

# What a platform writes, and what it means as a count of copies of the tested allele. "Positive"
# with no zygosity is deliberately left as None: a positive Cre PCR does not say Tg/0 or Tg/Tg.
CALLS = {
    "hom": "two copies", "homozygous": "two copies", "+/+": "two copies", "2": "two copies",
    "mut/mut": "two copies", "homo": "two copies",
    "het": "one copy", "heterozygous": "one copy", "+/-": "one copy", "1": "one copy",
    "hemi": "one copy", "hemizygous": "one copy", "heterozygote": "one copy",
    "wt": "no copies", "wildtype": "no copies", "wild type": "no copies", "neg": "no copies",
    "negative": "no copies", "absent": "no copies", "-/-": "no copies", "0": "no copies",
    "none": "no copies", "not detected": "no copies",
    "pos": "present, zygosity not stated", "positive": "present, zygosity not stated",
    "present": "present, zygosity not stated", "detected": "present, zygosity not stated",
    "fail": "no call", "failed": "no call", "undetermined": "no call", "inconclusive": "no call",
    "n/a": "no call", "na": "no call", "no call": "no call", "invalid": "no call", "": "no call",
}


class ReadError(Exception):
    """The file could not be read at all. The message is shown to the person who uploaded it."""


@dataclass
class Result:
    animal: str
    assay: str
    reported: str                 # exactly what the file said
    meaning: str | None           # what that call says about copy number, if it is a known word
    row: int                      # 1-based row in the file, so a person can find it again
    date: str = ""


@dataclass
class Reading:
    shape: str                    # "wide" or "tall"
    animal_column: str
    assays: list[str] = field(default_factory=list)
    results: list[Result] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def _key(header: str) -> str:
    return "".join(ch for ch in (header or "").lower() if ch.isalnum())


def _text(value) -> str:
    return (value or "").strip()


def parse(data: bytes | str, *, filename: str = "") -> Reading:
    """Read the file and report what it says. Raises ReadError if it is not a table at all."""
    if isinstance(data, bytes):
        if len(data) > MAX_BYTES:
            raise ReadError("That file is larger than 2 MB. Export just the results, not the run log.")
        if any(data.startswith(signature) for signature in IMAGE_SIGNATURES):
            raise ReadError("That is a picture, not a results file. If it is a photo of a gel, "
                            "upload it under \u201cread a gel\u201d instead.")
        if any(data.startswith(signature) for signature in WORKBOOK_SIGNATURES):
            raise ReadError("That is an Excel workbook. Save it as CSV first "
                            "(File \u2192 Save As \u2192 CSV) and upload that.")
        if b"\x00" in data[:4096]:
            raise ReadError("That does not look like a text file. Export the results as CSV.")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("latin-1")       # old exports are often Windows-1252
    else:
        text = data

    text = text.strip()
    if not text:
        raise ReadError("That file is empty.")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel                      # one column, or a single row: comma is a fine guess
    rows = list(csv.reader(io.StringIO(text), dialect))
    rows = [row for row in rows if any(_text(cell) for cell in row)]
    if len(rows) < 2:
        raise ReadError(f"{filename or 'That file'} has a header but no results.")
    if len(rows) - 1 > MAX_ROWS:
        raise ReadError(f"That file has {len(rows) - 1} rows; {MAX_ROWS} at a time is the limit.")

    headers = [_text(cell) for cell in rows[0]]
    keys = [_key(h) for h in headers]
    animal_at = next((i for i, k in enumerate(keys) if k in ANIMAL_HEADERS), None)
    if animal_at is None:
        raise ReadError("No column names the animal. One of the columns should be something like "
                        f"\"Animal ID\" or \"Sample Code\"; this file has: {', '.join(headers) or '(none)'}.")

    assay_at = next((i for i, k in enumerate(keys) if k in ASSAY_HEADERS), None)
    result_at = next((i for i, k in enumerate(keys) if k in RESULT_HEADERS), None)
    date_at = next((i for i, k in enumerate(keys) if k in DATE_HEADERS), None)

    if assay_at is not None and result_at is not None:
        return _tall(rows, headers, animal_at, assay_at, result_at, date_at)
    return _wide(rows, headers, keys, animal_at, date_at)


def _call(reported: str) -> str | None:
    return CALLS.get(reported.strip().lower())


def _tall(rows, headers, animal_at, assay_at, result_at, date_at) -> Reading:
    reading = Reading(shape="tall", animal_column=headers[animal_at])
    seen: list[str] = []
    for number, row in enumerate(rows[1:], start=2):
        def cell(index):
            return _text(row[index]) if index is not None and index < len(row) else ""
        animal, assay, reported = cell(animal_at), cell(assay_at), cell(result_at)
        if not animal:
            reading.problems.append(f"Row {number} names no animal, so it was left out.")
            continue
        if not assay:
            reading.problems.append(f"Row {number} ({animal}) names no assay, so it was left out.")
            continue
        if assay not in seen:
            seen.append(assay)
        reading.results.append(Result(animal=animal, assay=assay, reported=reported,
                                      meaning=_call(reported), row=number, date=cell(date_at)))
    reading.assays = seen
    return reading


def _wide(rows, headers, keys, animal_at, date_at) -> Reading:
    skip = {animal_at, date_at} | {i for i, k in enumerate(keys)
                                   if k in ANIMAL_HEADERS | ASSAY_HEADERS | DATE_HEADERS}
    assay_columns = [i for i in range(len(headers)) if i not in skip and headers[i]]
    if not assay_columns:
        raise ReadError("Every column names the animal; none of them holds a result. "
                        "A wide export needs one column per assay.")

    reading = Reading(shape="wide", animal_column=headers[animal_at],
                      assays=[headers[i] for i in assay_columns])
    for number, row in enumerate(rows[1:], start=2):
        animal = _text(row[animal_at]) if animal_at < len(row) else ""
        if not animal:
            reading.problems.append(f"Row {number} names no animal, so it was left out.")
            continue
        when = _text(row[date_at]) if date_at is not None and date_at < len(row) else ""
        for index in assay_columns:
            reported = _text(row[index]) if index < len(row) else ""
            reading.results.append(Result(animal=animal, assay=headers[index], reported=reported,
                                          meaning=_call(reported), row=number, date=when))
    return reading
