"""The tissues a necropsy usually collects, grouped the way a person works down the bench.

This is a starting list to click, not a closed vocabulary. `Sample.tissue` stays free text, so
anything missing can still be typed, and typing it does not make the sample second class. The list
only exists so the common ninety per cent is one tap instead of one spelling decision.

Species-agnostic on purpose. The organs below are shared by every rodent the app serves, so the
same list works in a mouse workspace and a rat one. Anything species-specific belongs in a lab's
own additions, not here.

Order inside a group follows the order organs normally come out, which is also the order a
dissector reads them off a sheet. Keep it that way: a list sorted alphabetically reads fine on a
screen and badly at a bench.
"""

from __future__ import annotations

# (group, [tissue, ...]). The strings are what lands in Sample.tissue, so they are lower case and
# spelled the way a lab writes them in a notebook.
CATALOGUE: list[tuple[str, list[str]]] = [
    ("Blood and fluids", [
        "plasma", "serum", "whole blood", "urine", "bile", "CSF",
    ]),
    ("Thoracic", [
        "heart", "lung", "thymus", "aorta",
    ]),
    ("Abdominal", [
        "liver", "spleen", "pancreas", "kidney", "adrenal gland", "bladder",
    ]),
    ("Gastrointestinal", [
        "stomach", "duodenum", "jejunum", "ileum", "caecum", "colon", "rectum",
        "mesenteric lymph node", "faeces", "caecal contents",
    ]),
    ("Nervous system", [
        "brain", "cerebellum", "hippocampus", "cortex", "spinal cord", "sciatic nerve",
        "retina", "eye",
    ]),
    ("Musculoskeletal", [
        "skeletal muscle", "gastrocnemius", "quadriceps", "diaphragm", "femur", "tibia",
        "bone marrow",
    ]),
    ("Endocrine and reproductive", [
        "thyroid", "pituitary", "testis", "epididymis", "ovary", "uterus", "placenta",
    ]),
    ("Other", [
        "skin", "tail", "ear punch", "white adipose", "brown adipose", "tumour",
        "lymph node", "salivary gland",
    ]),
]

#: Flat set of everything in the catalogue, for checking whether a tissue was typed or clicked.
KNOWN: frozenset[str] = frozenset(t for _, group in CATALOGUE for t in group)

#: Tissues that are usually fixed rather than frozen. Used only to pre-tick the histology box in
#: the collection dialog — never to refuse a choice. Plenty of labs snap-freeze brain.
USUALLY_FIXED: frozenset[str] = frozenset({
    "eye", "retina", "skin", "placenta", "tumour", "spinal cord",
})


def groups() -> list[dict]:
    """The catalogue in the shape the collection dialog wants."""
    return [{"name": name,
             "tissues": [{"name": t, "usually_fixed": t in USUALLY_FIXED} for t in tissues]}
            for name, tissues in CATALOGUE]
