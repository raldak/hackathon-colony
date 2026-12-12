// Mendelian arithmetic for a breeding plan.
//
// Pure functions, no network, no account. The whole point of this module is that someone with a
// floxed line and a Cre driver can work out what a cross gives them, and how many litters that
// means, without signing in to anything or sending their line names anywhere.
//
// What it assumes, in one place so the page can say it out loud:
//
//   * Loci are unlinked. Probabilities multiply. This is wrong, and sometimes badly wrong, when
//     two alleles sit near each other on the same chromosome — recombining a floxed allele away
//     from a knock-in on the same chromosome can take hundreds of pups. The page warns; it cannot
//     check, because it does not know where anyone's alleles are.
//   * Every genotype is equally viable. Embryonic lethality, sub-Mendelian ratios and
//     transmission distortion all exist and all make the real numbers worse than these.
//   * Litter size is an average you supply. Real litters vary a lot, and first litters are small.
//
// None of those are things software should decide. The numbers here are what Mendel predicts,
// which is a planning tool and not a promise.

export type Inheritance = 'autosomal' | 'x_linked'

export type Locus = {
  id: string
  name: string
  /** The allele that is not the one you are tracking, e.g. `+` or `0`. */
  wildtype: string
  /** The allele you are tracking: `fl`, `ko`, `Tg`, `null`. */
  variant: string
  inheritance: Inheritance
}

/** A pair of alleles, kept in display order: variant first, so "fl/+" not "+/fl". */
export type Genotype = string

export type Sex = 'female' | 'male'

/** One possible pup: a genotype per locus, a sex, and how likely it is. */
export type Outcome = {
  genotypes: Record<string, Genotype>
  sex: Sex
  probability: number
}

export type Square = {
  /** The allele each parent contributed, for the axis labels. */
  fromSire: string
  fromDam: string
  genotype: Genotype
  /** Only set for X-linked loci, where the square's sex is fixed by which gamete came from dad. */
  sex?: Sex
}

export type PunnettSquare = {
  locus: Locus
  sireGametes: string[]
  damGametes: string[]
  cells: Square[][]
}

/** Order a pair for display. Variant first; wild-type on its own stays as it is. */
export function pair(locus: Locus, a: string, b: string): Genotype {
  const score = (x: string) => (x === locus.variant ? 0 : 1)
  return score(a) <= score(b) ? `${a}/${b}` : `${b}/${a}`
}

export function genotypesFor(locus: Locus, sex: Sex | 'any' = 'any'): Genotype[] {
  const { wildtype: w, variant: v } = locus
  if (locus.inheritance === 'autosomal') return [`${v}/${v}`, `${v}/${w}`, `${w}/${w}`]
  // X-linked: a male carries one copy and a Y. Writing it `fl/Y` is how it is written on a cage
  // card, and the Y is not optional — "fl" alone reads as a half-finished genotype.
  if (sex === 'male') return [`${v}/Y`, `${w}/Y`]
  if (sex === 'female') return [`${v}/${v}`, `${v}/${w}`, `${w}/${w}`]
  return [`${v}/${v}`, `${v}/${w}`, `${w}/${w}`, `${v}/Y`, `${w}/Y`]
}

/** The alleles a parent of this genotype can pass on, one entry per gamete (so halves count). */
export function gametes(genotype: Genotype): string[] {
  return genotype.split('/')
}

/**
 * The per-locus distribution for one cross.
 *
 * For an X-linked locus the result is keyed by `genotype|sex`, because sex and genotype are not
 * independent there — that is the whole reason X-linkage is worth modelling separately.
 */
function locusDistribution(locus: Locus, sire: Genotype, dam: Genotype,
                           ): Map<string, number> {
  const out = new Map<string, number>()
  const damAlleles = gametes(dam)
  const sireAlleles = gametes(sire)
  const share = 1 / (damAlleles.length * sireAlleles.length)
  for (const fromDam of damAlleles) {
    for (const fromSire of sireAlleles) {
      let key: string
      if (locus.inheritance === 'x_linked') {
        // A pup that got the Y is male and carries only the mother's X.
        const sex: Sex = fromSire === 'Y' ? 'male' : 'female'
        key = sex === 'male' ? `${fromDam}/Y|male` : `${pair(locus, fromDam, fromSire)}|female`
      } else {
        key = pair(locus, fromDam, fromSire)
      }
      out.set(key, (out.get(key) || 0) + share)
    }
  }
  return out
}

export type CrossInput = {
  loci: Locus[]
  /** Genotype per locus id. An X-linked sire's entry must end in `/Y`. */
  sire: Record<string, Genotype>
  dam: Record<string, Genotype>
}

/**
 * Every possible pup and its probability, loci combined.
 *
 * Sex comes from whichever X-linked locus is present; with none, it is a plain half and half.
 * Two X-linked loci would have to be handled together rather than multiplied — they are on the
 * same chromosome, so they are by definition linked — and `problems()` says so rather than
 * letting this function quietly produce a wrong answer.
 */
export function cross({ loci, sire, dam }: CrossInput): Outcome[] {
  // Start sexless with all the probability in one seed. An X-linked locus decides sex as a side
  // effect of which gamete came from the sire; with no X-linked locus, sex is split at the end.
  // Doing it this way round avoids the trap of multiplying an even sex split by a distribution
  // that already contains one, which halves every row.
  let partial: { genotypes: Record<string, Genotype>; sex: Sex | null; probability: number }[] =
    [{ genotypes: {}, sex: null, probability: 1 }]

  for (const locus of loci) {
    const dist = locusDistribution(locus, sire[locus.id], dam[locus.id])
    const next: typeof partial = []
    for (const outcome of partial) {
      for (const [key, p] of dist) {
        if (locus.inheritance === 'x_linked') {
          const [genotype, sex] = key.split('|') as [Genotype, Sex]
          if (outcome.sex === null) {
            next.push({ genotypes: { ...outcome.genotypes, [locus.id]: genotype },
                        sex, probability: outcome.probability * p })
          } else if (outcome.sex === sex) {
            // Sex is already fixed, so this locus contributes only its conditional probability.
            // Two X-linked loci cannot really be combined like this — they are on one chromosome —
            // and problems() refuses the cross rather than letting the number stand.
            next.push({ genotypes: { ...outcome.genotypes, [locus.id]: genotype },
                        sex, probability: outcome.probability * p * 2 })
          }
        } else {
          next.push({ genotypes: { ...outcome.genotypes, [locus.id]: key },
                      sex: outcome.sex, probability: outcome.probability * p })
        }
      }
    }
    partial = next
  }

  const outcomes: Outcome[] = partial.flatMap((o) => (
    o.sex === null
      ? [{ genotypes: o.genotypes, sex: 'female' as Sex, probability: o.probability / 2 },
         { genotypes: o.genotypes, sex: 'male' as Sex, probability: o.probability / 2 }]
      : [{ genotypes: o.genotypes, sex: o.sex, probability: o.probability }]))

  // Fold duplicates: two routes to the same pup are one kind of pup.
  const merged = new Map<string, Outcome>()
  for (const outcome of outcomes) {
    const key = `${outcome.sex}|${JSON.stringify(outcome.genotypes)}`
    const seen = merged.get(key)
    if (seen) seen.probability += outcome.probability
    else merged.set(key, { ...outcome })
  }
  return [...merged.values()]
    .filter((o) => o.probability > 1e-12)
    .sort((a, b) => b.probability - a.probability)
}

/** The square to draw for one locus. */
export function punnett(locus: Locus, sire: Genotype, dam: Genotype): PunnettSquare {
  const sireGametes = gametes(sire)
  const damGametes = gametes(dam)
  const cells = damGametes.map((fromDam) => sireGametes.map((fromSire) => {
    if (locus.inheritance === 'x_linked' && fromSire === 'Y') {
      return { fromSire, fromDam, genotype: `${fromDam}/Y`, sex: 'male' as Sex }
    }
    return {
      fromSire,
      fromDam,
      genotype: pair(locus, fromDam, fromSire),
      ...(locus.inheritance === 'x_linked' ? { sex: 'female' as Sex } : {}),
    }
  }))
  return { locus, sireGametes, damGametes, cells }
}

// ---------------------------------------------------------------------------
// Planning: from a fraction to a number of litters.
// ---------------------------------------------------------------------------

function logChoose(n: number, k: number): number {
  let total = 0
  for (let i = 1; i <= k; i += 1) total += Math.log(n - k + i) - Math.log(i)
  return total
}

/** P(at least `wanted` successes in `pups` tries), each try succeeding with probability `p`. */
export function chanceOfEnough(pups: number, wanted: number, p: number): number {
  if (p <= 0) return 0
  if (p >= 1) return pups >= wanted ? 1 : 0
  if (wanted <= 0) return 1
  if (pups < wanted) return 0
  let below = 0
  for (let k = 0; k < wanted; k += 1) {
    below += Math.exp(logChoose(pups, k) + k * Math.log(p) + (pups - k) * Math.log(1 - p))
  }
  return Math.max(0, Math.min(1, 1 - below))
}

export type Plan = {
  /** The fraction of pups that match what you asked for. */
  fraction: number
  /** How many pups you would expect to have to look at, on average. */
  expectedPups: number
  /** Pups for a `confidence` chance of getting at least `wanted`. */
  pupsForConfidence: number
  /** The same, as litters, rounded up. */
  littersForConfidence: number
  confidence: number
}

/**
 * How much breeding a target fraction implies.
 *
 * Two numbers, because they answer different questions and people conflate them. The expected
 * count (wanted / p) is what you would need on average — it is right half the time, which is a
 * bad basis for booking a procedure room. The confidence count is how many pups make it unlikely
 * you come up short, and it is always the larger of the two.
 */
export function plan(fraction: number, wanted: number, litterSize: number,
                     confidence = 0.95): Plan {
  if (fraction <= 0) {
    return { fraction: 0, expectedPups: Infinity, pupsForConfidence: Infinity,
             littersForConfidence: Infinity, confidence }
  }
  const expectedPups = wanted / fraction
  let pups = Math.max(wanted, 1)
  // Walk up from the expectation. The ceiling stops a pathological fraction spinning forever;
  // past it the honest answer is "this cross is the wrong way to get there", not a bigger number.
  const ceiling = 100000
  while (pups < ceiling && chanceOfEnough(pups, wanted, fraction) < confidence) pups += 1
  return {
    fraction,
    expectedPups,
    pupsForConfidence: pups >= ceiling ? Infinity : pups,
    littersForConfidence: pups >= ceiling || litterSize <= 0
      ? Infinity
      : Math.ceil(pups / litterSize),
    confidence,
  }
}

// ---------------------------------------------------------------------------
// Things worth saying out loud about a cross.
// ---------------------------------------------------------------------------

export type Problem = { severity: 'stop' | 'check'; text: string }

/**
 * Warnings about the cross as set up.
 *
 * Everything here is either arithmetic the page can prove, or a widely documented behaviour of
 * mouse genetics that costs people months when they meet it for the first time. Nothing here is a
 * policy call, a welfare judgement or a decision: each one says what to check and leaves the
 * checking to a person who knows the line.
 */
export function problems(input: CrossInput, outcomes: Outcome[]): Problem[] {
  const found: Problem[] = []
  const { loci, sire, dam } = input

  if (loci.length > 1) {
    found.push({
      severity: 'check',
      text: 'These numbers assume the loci are on different chromosomes and assort independently. '
        + 'If two of your alleles sit on the same chromosome they travel together, and the real '
        + 'yield can be far lower — recombining them apart takes hundreds of pups. Check where '
        + 'your alleles are before you book cage space on this.',
    })
  }

  if (loci.filter((l) => l.inheritance === 'x_linked').length > 1) {
    found.push({
      severity: 'stop',
      text: 'Two X-linked loci are on the same chromosome by definition, so they cannot be '
        + 'combined by multiplying. Work that cross out by hand, or with recombination distance.',
    })
  }

  for (const locus of loci) {
    const sireG = sire[locus.id]
    const damG = dam[locus.id]

    if (locus.inheritance === 'x_linked' && !sireG.endsWith('/Y')) {
      found.push({ severity: 'stop',
                   text: `The sire's ${locus.name} genotype needs a Y: a male carries one X.` })
    }

    // Cre or Flp carried by the mother deletes in her oocytes often enough that it is the first
    // thing to check when a floxed allele comes through already recombined.
    const looksLikeRecombinase = /\b(cre|flp|dre)\b/i.test(locus.name)
      || /^(cre|flp|dre)/i.test(locus.variant)
    if (looksLikeRecombinase && damG.includes(locus.variant)) {
      found.push({
        severity: 'check',
        text: `The dam carries ${locus.variant}. Many Cre and Flp lines are active in the female `
          + 'germ line, which deletes the floxed allele in the oocyte, so pups can arrive already '
          + 'recombined whatever the Punnett square says. Carrying the driver through the sire '
          + 'avoids it for most lines. Check the published behaviour of your driver.',
      })
    }

    const bothHomVariant = sireG === `${locus.variant}/${locus.variant}`
      && damG === `${locus.variant}/${locus.variant}`
    if (bothHomVariant) {
      found.push({
        severity: 'check',
        text: `Both parents are ${locus.variant}/${locus.variant} at ${locus.name}, so every pup `
          + 'will be too. That is efficient, and it also means the cross produces no littermate '
          + 'controls. Where your controls come from is a design question worth settling first.',
      })
    }
  }

  const total = outcomes.reduce((sum, o) => sum + o.probability, 0)
  if (Math.abs(total - 1) > 1e-6) {
    found.push({ severity: 'stop',
                 text: 'The outcomes do not add up to 1 — something in the setup is inconsistent.' })
  }

  return found
}

/** A readable fraction, because "1 in 16" lands better than "6.25%". */
export function asFraction(p: number): string {
  if (p <= 0) return 'never'
  if (p >= 1) return 'every pup'
  const denominator = Math.round(1 / p)
  if (Math.abs(1 / denominator - p) < 1e-9) return `1 in ${denominator}`
  return `${(p * 100).toFixed(1)}%`
}

// ---------------------------------------------------------------------------
// Suggesting a better cross.
// ---------------------------------------------------------------------------

/** How an outcome is identified when you are choosing which pups you want. */
export function outcomeKey(outcome: Outcome, withSex: boolean): string {
  const genotypes = Object.entries(outcome.genotypes).sort()
    .map(([k, v]) => `${k}=${v}`).join(' ')
  return withSex ? `${genotypes} ${outcome.sex}` : genotypes
}

/** The share of pups from one cross that match a set of wanted outcomes. */
export function yieldOf(input: CrossInput, wantedKeys: Set<string>, withSex: boolean): number {
  return cross(input)
    .filter((o) => wantedKeys.has(outcomeKey(o, withSex)))
    .reduce((sum, o) => sum + o.probability, 0)
}

export type Suggestion = {
  sire: Record<string, Genotype>
  dam: Record<string, Genotype>
  fraction: number
  /** True when this is the pairing the user already has on screen. */
  current: boolean
}

/**
 * Every parent pairing that could produce what you asked for, best first.
 *
 * This is the part worth having. Working out the yield of one cross is a Punnett square; working
 * out which cross to set up instead means trying all of them, and that is exactly the arithmetic
 * people do badly in their heads and then breed on for six months.
 *
 * The search is exhaustive rather than clever: three genotypes per autosomal locus per parent is
 * nine pairings, and at most three loci, so under a thousand crosses to evaluate. There is no
 * reason to be smart about a search this small, and an exhaustive one cannot miss an answer.
 *
 * What it does not know is which of these crosses you can actually set up. A cross needing a
 * homozygote you do not have, or that no one has reported as viable, scores perfectly here and is
 * useless in a mouse room. It is a shortlist to choose from, not a recommendation.
 */
export function betterCrosses(loci: Locus[], wantedKeys: Set<string>, withSex: boolean,
                              currentSire: Record<string, Genotype>,
                              currentDam: Record<string, Genotype>,
                              limit = 4): Suggestion[] {
  if (loci.length === 0 || wantedKeys.size === 0) return []

  // One list of (sire genotype, dam genotype) pairs per locus, then the product across loci.
  let pairings: { sire: Record<string, Genotype>; dam: Record<string, Genotype> }[] =
    [{ sire: {}, dam: {} }]
  for (const locus of loci) {
    const sireOptions = genotypesFor(locus, locus.inheritance === 'x_linked' ? 'male' : 'any')
    const damOptions = genotypesFor(locus, locus.inheritance === 'x_linked' ? 'female' : 'any')
    const next: typeof pairings = []
    for (const sofar of pairings) {
      for (const s of sireOptions) {
        for (const d of damOptions) {
          next.push({ sire: { ...sofar.sire, [locus.id]: s },
                      dam: { ...sofar.dam, [locus.id]: d } })
        }
      }
    }
    pairings = next
  }

  const same = (a: Record<string, string>, b: Record<string, string>) =>
    loci.every((l) => a[l.id] === b[l.id])

  return pairings
    .map((p) => ({
      ...p,
      fraction: yieldOf({ loci, sire: p.sire, dam: p.dam }, wantedKeys, withSex),
      current: same(p.sire, currentSire) && same(p.dam, currentDam),
    }))
    .filter((p) => p.fraction > 0)
    .sort((a, b) => b.fraction - a.fraction || Number(b.current) - Number(a.current))
    .slice(0, limit)
}

/** A cross written the way it goes on a cage card: `fl/fl ; Cre/0`. */
export function describe(loci: Locus[], genotypes: Record<string, Genotype>): string {
  return loci.map((l) => genotypes[l.id]).join(' ; ')
}
