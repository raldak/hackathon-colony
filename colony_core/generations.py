"""
Backcross / intercross generation nomenclature (N and F numbers).

Conventions used by MGI and JAX:
    F1          cross of two different inbred strains (F1 == N1)
    N(k+1)      an Nk animal crossed back to the recipient inbred strain
    NkF1        intercross of two Nk animals; NkF(m+1) from two NkFm animals
    congenic    by convention, at N10 or later
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PATTERN = re.compile(r"^(?:N(?P<n>\d+))?(?:F(?P<f>\d+))?$")


@dataclass(frozen=True)
class Generation:
    n: int = 1                  # backcross generations (N1 == F1)
    f: int = 0                  # intercross generations since the last backcross
    inbred: str | None = None   # set for parental inbred stock, e.g. purchased C57BL/6J
    approximate: bool = False   # parents came from different generations ("*")

    @classmethod
    def parse(cls, text: str | None) -> Generation | None:
        t = (text or "").strip().upper()
        approximate = t.endswith("*")
        m = _PATTERN.match(t.rstrip("*"))
        if not m or not (m["n"] or m["f"]):
            return None
        if m["n"] is None:                         # pure F notation: F1 == N1, F2 == N1F1
            f = int(m["f"])
            return cls(n=1, f=f - 1, approximate=approximate) if f >= 1 else None
        n = int(m["n"])
        return cls(n=n, f=int(m["f"] or 0), approximate=approximate) if n >= 1 else None

    def __str__(self) -> str:
        if self.inbred:
            return self.inbred
        text = f"F{self.f + 1}" if self.n == 1 else f"N{self.n}" + (f"F{self.f}" if self.f else "")
        return text + ("*" if self.approximate else "")

    @property
    def is_congenic(self) -> bool:
        return not self.inbred and self.n >= 10


def offspring_generation(sire: Generation | None, dam: Generation | None) -> Generation | None:
    """Generation of the pups of sire x dam (None if either parent's is unknown).

    An inbred parent is assumed to be the recipient background, so the cross counts
    as a backcross; record an outcross to a different strain by hand.
    """
    if sire is None or dam is None:
        return None
    if sire.inbred and dam.inbred:
        return Generation(inbred=sire.inbred) if sire.inbred == dam.inbred else Generation(n=1, f=0)
    if sire.inbred or dam.inbred:
        carrier = dam if sire.inbred else sire
        return Generation(n=carrier.n + 1, f=0, approximate=carrier.approximate)
    mismatch = (sire.n, sire.f) != (dam.n, dam.f)
    return Generation(n=min(sire.n, dam.n), f=max(sire.f, dam.f) + 1,
                      approximate=mismatch or sire.approximate or dam.approximate)
