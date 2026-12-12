// The arithmetic behind the cross planner.
//
// Worth testing properly: somebody is going to set up breeding cages on these numbers, and a
// wrong fraction here does not look wrong on screen — it looks like a plan.

import { describe, expect, it } from 'vitest'
import {
  asFraction, betterCrosses, chanceOfEnough, cross, describe as describeCross, genotypesFor,
  outcomeKey, pair, plan, problems, punnett, yieldOf, type Locus,
} from './crosses'

const flox: Locus = {
  id: 'flox', name: 'Mfn2 floxed', wildtype: '+', variant: 'fl', inheritance: 'autosomal',
}
const cre: Locus = {
  id: 'cre', name: 'Villin-Cre', wildtype: '0', variant: 'Cre', inheritance: 'autosomal',
}
const xlink: Locus = {
  id: 'x', name: 'An X-linked allele', wildtype: '+', variant: 'ko', inheritance: 'x_linked',
}

function fraction(outcomes: ReturnType<typeof cross>,
                  match: (o: ReturnType<typeof cross>[number]) => boolean): number {
  return outcomes.filter(match).reduce((sum, o) => sum + o.probability, 0)
}

describe('allele pairs', () => {
  it('writes the variant first, however it was built', () => {
    expect(pair(flox, '+', 'fl')).toBe('fl/+')
    expect(pair(flox, 'fl', '+')).toBe('fl/+')
    expect(pair(flox, '+', '+')).toBe('+/+')
  })

  it('gives a male one copy and a Y at an X-linked locus', () => {
    expect(genotypesFor(xlink, 'male')).toEqual(['ko/Y', '+/Y'])
    expect(genotypesFor(xlink, 'female')).toEqual(['ko/ko', 'ko/+', '+/+'])
  })
})

describe('one autosomal locus', () => {
  it('het x het gives the 1:2:1 everybody learned', () => {
    const outcomes = cross({ loci: [flox], sire: { flox: 'fl/+' }, dam: { flox: 'fl/+' } })
    expect(fraction(outcomes, (o) => o.genotypes.flox === 'fl/fl')).toBeCloseTo(0.25)
    expect(fraction(outcomes, (o) => o.genotypes.flox === 'fl/+')).toBeCloseTo(0.5)
    expect(fraction(outcomes, (o) => o.genotypes.flox === '+/+')).toBeCloseTo(0.25)
  })

  it('hom x wild-type gives nothing but hets', () => {
    const outcomes = cross({ loci: [flox], sire: { flox: 'fl/fl' }, dam: { flox: '+/+' } })
    expect(fraction(outcomes, (o) => o.genotypes.flox === 'fl/+')).toBeCloseTo(1)
  })

  it('a backcross is half and half', () => {
    const outcomes = cross({ loci: [flox], sire: { flox: 'fl/+' }, dam: { flox: '+/+' } })
    expect(fraction(outcomes, (o) => o.genotypes.flox === 'fl/+')).toBeCloseTo(0.5)
    expect(fraction(outcomes, (o) => o.genotypes.flox === 'fl/fl')).toBe(0)
  })

  it('splits the sexes evenly when nothing is X-linked', () => {
    const outcomes = cross({ loci: [flox], sire: { flox: 'fl/+' }, dam: { flox: 'fl/+' } })
    expect(fraction(outcomes, (o) => o.sex === 'female')).toBeCloseTo(0.5)
    expect(fraction(outcomes, (o) => o.sex === 'male')).toBeCloseTo(0.5)
  })
})

describe('the conditional knockout cross everyone actually runs', () => {
  // fl/fl sire x fl/+ ; Cre/0 dam — the standard way to get experimental animals and littermate
  // controls out of the same cage.
  const input = {
    loci: [flox, cre],
    sire: { flox: 'fl/fl', cre: '0/0' },
    dam: { flox: 'fl/+', cre: 'Cre/0' },
  }

  it('gives a quarter conditional knockouts', () => {
    const outcomes = cross(input)
    const cko = fraction(outcomes,
      (o) => o.genotypes.flox === 'fl/fl' && o.genotypes.cre === 'Cre/0')
    expect(cko).toBeCloseTo(0.25)
  })

  it('gives littermate controls from the same cage', () => {
    const outcomes = cross(input)
    const control = fraction(outcomes,
      (o) => o.genotypes.flox === 'fl/fl' && o.genotypes.cre === '0/0')
    expect(control).toBeCloseTo(0.25)
  })

  it('halves again once you also want one sex', () => {
    const outcomes = cross(input)
    const males = fraction(outcomes, (o) => o.genotypes.flox === 'fl/fl'
      && o.genotypes.cre === 'Cre/0' && o.sex === 'male')
    expect(males).toBeCloseTo(0.125)
  })

  it('still adds up to one', () => {
    expect(cross(input).reduce((sum, o) => sum + o.probability, 0)).toBeCloseTo(1)
  })
})

describe('X-linked crosses', () => {
  it('a carrier dam gives half her sons the allele and no daughters it', () => {
    const outcomes = cross({ loci: [xlink], sire: { x: '+/Y' }, dam: { x: 'ko/+' } })
    expect(fraction(outcomes, (o) => o.sex === 'male' && o.genotypes.x === 'ko/Y'))
      .toBeCloseTo(0.25)
    expect(fraction(outcomes, (o) => o.sex === 'female' && o.genotypes.x === 'ko/ko')).toBe(0)
    expect(fraction(outcomes, (o) => o.sex === 'female' && o.genotypes.x === 'ko/+'))
      .toBeCloseTo(0.25)
  })

  it('an affected sire passes it to every daughter and no son', () => {
    const outcomes = cross({ loci: [xlink], sire: { x: 'ko/Y' }, dam: { x: '+/+' } })
    expect(fraction(outcomes, (o) => o.sex === 'female' && o.genotypes.x === 'ko/+'))
      .toBeCloseTo(0.5)
    expect(fraction(outcomes, (o) => o.sex === 'male' && o.genotypes.x === 'ko/Y')).toBe(0)
  })

  it('keeps the sexes even and the total at one', () => {
    const outcomes = cross({ loci: [xlink], sire: { x: 'ko/Y' }, dam: { x: 'ko/+' } })
    expect(fraction(outcomes, (o) => o.sex === 'male')).toBeCloseTo(0.5)
    expect(outcomes.reduce((sum, o) => sum + o.probability, 0)).toBeCloseTo(1)
  })

  it('combines with an autosomal locus without halving anything', () => {
    const outcomes = cross({
      loci: [xlink, flox],
      sire: { x: '+/Y', flox: 'fl/+' },
      dam: { x: 'ko/+', flox: 'fl/+' },
    })
    expect(outcomes.reduce((sum, o) => sum + o.probability, 0)).toBeCloseTo(1)
    expect(fraction(outcomes, (o) => o.sex === 'male' && o.genotypes.x === 'ko/Y'
      && o.genotypes.flox === 'fl/fl')).toBeCloseTo(0.25 * 0.25)
  })

  it('gives the same answer whichever order the loci are listed in', () => {
    const a = cross({ loci: [xlink, flox], sire: { x: '+/Y', flox: 'fl/+' },
                      dam: { x: 'ko/+', flox: 'fl/+' } })
    const b = cross({ loci: [flox, xlink], sire: { x: '+/Y', flox: 'fl/+' },
                      dam: { x: 'ko/+', flox: 'fl/+' } })
    const pick = (outcomes: typeof a) => fraction(outcomes,
      (o) => o.sex === 'male' && o.genotypes.x === 'ko/Y' && o.genotypes.flox === 'fl/fl')
    expect(pick(a)).toBeCloseTo(pick(b))
  })
})

describe('punnett squares', () => {
  it('lays out one cell per gamete pair', () => {
    const square = punnett(flox, 'fl/+', 'fl/+')
    expect(square.cells).toHaveLength(2)
    expect(square.cells[0]).toHaveLength(2)
    const all = square.cells.flat().map((c) => c.genotype)
    expect(all.filter((g) => g === 'fl/fl')).toHaveLength(1)
    expect(all.filter((g) => g === 'fl/+')).toHaveLength(2)
  })

  it('marks the Y column male', () => {
    const square = punnett(xlink, 'ko/Y', 'ko/+')
    const sons = square.cells.flat().filter((c) => c.sex === 'male')
    expect(sons).toHaveLength(2)
    expect(sons.every((c) => c.genotype.endsWith('/Y'))).toBe(true)
  })
})

describe('planning how much breeding it takes', () => {
  it('needs more pups than the average to be reasonably sure', () => {
    const result = plan(0.25, 8, 7)
    expect(result.expectedPups).toBe(32)
    expect(result.pupsForConfidence).toBeGreaterThan(32)
  })

  it('turns pups into litters, rounding up', () => {
    const result = plan(0.25, 8, 7)
    expect(result.littersForConfidence)
      .toBe(Math.ceil(result.pupsForConfidence / 7))
  })

  it('says a cross that cannot work is infinite rather than large', () => {
    const result = plan(0, 4, 7)
    expect(result.pupsForConfidence).toBe(Infinity)
  })

  it('needs exactly as many pups as wanted when every pup matches', () => {
    expect(plan(1, 6, 7).pupsForConfidence).toBe(6)
  })

  it('a rarer target costs proportionally more', () => {
    expect(plan(0.0625, 4, 7).pupsForConfidence)
      .toBeGreaterThan(plan(0.25, 4, 7).pupsForConfidence)
  })
})

describe('the binomial behind it', () => {
  it('is certain of nothing when nothing is wanted', () => {
    expect(chanceOfEnough(0, 0, 0.5)).toBe(1)
  })

  it('matches a hand calculation', () => {
    // P(at least one head in two tosses) = 3/4.
    expect(chanceOfEnough(2, 1, 0.5)).toBeCloseTo(0.75)
    // P(two heads in two tosses) = 1/4.
    expect(chanceOfEnough(2, 2, 0.5)).toBeCloseTo(0.25)
  })

  it('cannot get more successes than tries', () => {
    expect(chanceOfEnough(3, 5, 0.5)).toBe(0)
  })

  it('rises with more tries', () => {
    expect(chanceOfEnough(20, 5, 0.25)).toBeGreaterThan(chanceOfEnough(10, 5, 0.25))
  })
})

describe('warnings', () => {
  const input = {
    loci: [flox, cre],
    sire: { flox: 'fl/fl', cre: '0/0' },
    dam: { flox: 'fl/+', cre: 'Cre/0' },
  }

  it('says the loci are assumed unlinked', () => {
    const found = problems(input, cross(input))
    expect(found.some((p) => /same chromosome/.test(p.text))).toBe(true)
  })

  it('warns when the mother carries the Cre', () => {
    const found = problems(input, cross(input))
    expect(found.some((p) => /germ line/.test(p.text))).toBe(true)
  })

  it('does not warn when the father carries it instead', () => {
    const swapped = {
      loci: [flox, cre],
      sire: { flox: 'fl/+', cre: 'Cre/0' },
      dam: { flox: 'fl/fl', cre: '0/0' },
    }
    const found = problems(swapped, cross(swapped))
    expect(found.some((p) => /germ line/.test(p.text))).toBe(false)
  })

  it('points out a cross with no littermate controls', () => {
    const noControls = {
      loci: [flox],
      sire: { flox: 'fl/fl' },
      dam: { flox: 'fl/fl' },
    }
    const found = problems(noControls, cross(noControls))
    expect(found.some((p) => /littermate controls/.test(p.text))).toBe(true)
  })

  it('refuses two X-linked loci rather than multiplying them', () => {
    const two = {
      loci: [xlink, { ...xlink, id: 'x2', name: 'Another X allele' }],
      sire: { x: '+/Y', x2: '+/Y' },
      dam: { x: 'ko/+', x2: 'ko/+' },
    }
    const found = problems(two, cross(two))
    expect(found.some((p) => p.severity === 'stop' && /same chromosome by definition/.test(p.text)))
      .toBe(true)
  })

  it('catches a sire written without a Y', () => {
    const bad = { loci: [xlink], sire: { x: 'ko/+' }, dam: { x: 'ko/+' } }
    const found = problems(bad, cross(bad))
    expect(found.some((p) => p.severity === 'stop' && /needs a Y/.test(p.text))).toBe(true)
  })
})

describe('reading fractions out loud', () => {
  it('prefers one in n', () => {
    expect(asFraction(0.25)).toBe('1 in 4')
    expect(asFraction(0.0625)).toBe('1 in 16')
  })

  it('falls back to a percentage for awkward numbers', () => {
    expect(asFraction(0.375)).toBe('37.5%')
  })

  it('says never rather than 1 in Infinity', () => {
    expect(asFraction(0)).toBe('never')
  })
})

describe('suggesting a better cross', () => {
  const loci = [flox, cre]
  // Wanting fl/fl ; Cre/0 — the conditional knockout.
  const want = (sire: Record<string, string>, dam: Record<string, string>) => {
    const keys = new Set<string>()
    for (const o of cross({ loci, sire, dam })) {
      if (o.genotypes.flox === 'fl/fl' && o.genotypes.cre === 'Cre/0') {
        keys.add(outcomeKey(o, false))
      }
    }
    return keys
  }

  it('finds the cross that doubles the yield', () => {
    const sire = { flox: 'fl/fl', cre: '0/0' }
    const dam = { flox: 'fl/+', cre: 'Cre/0' }
    const keys = want(sire, dam)
    expect(yieldOf({ loci, sire, dam }, keys, false)).toBeCloseTo(0.25)

    const best = betterCrosses(loci, keys, false, sire, dam)[0]
    // The best is a Cre homozygote onto a floxed homozygote: every pup is fl/fl ; Cre/0.
    // Worth knowing that it is also a cross with no littermate controls in it.
    expect(best.fraction).toBeCloseTo(1)
    expect(best.current).toBe(false)
    expect(best.sire.cre === 'Cre/Cre' || best.dam.cre === 'Cre/Cre').toBe(true)
  })

  it('marks the cross you already have, wherever it lands in the list', () => {
    const sire = { flox: 'fl/fl', cre: 'Cre/0' }
    const dam = { flox: 'fl/fl', cre: '0/0' }
    const keys = want(sire, dam)
    const found = betterCrosses(loci, keys, false, sire, dam, 50)
    const mine = found.filter((s) => s.current)
    expect(mine).toHaveLength(1)
    expect(mine[0].fraction).toBeCloseTo(0.5)
  })

  it('never suggests a cross that cannot produce the target', () => {
    const sire = { flox: 'fl/fl', cre: '0/0' }
    const dam = { flox: 'fl/+', cre: 'Cre/0' }
    const found = betterCrosses(loci, want(sire, dam), false, sire, dam, 50)
    expect(found.length).toBeGreaterThan(0)
    expect(found.every((s) => s.fraction > 0)).toBe(true)
    // Every suggestion really does yield what it claims.
    for (const s of found) {
      expect(yieldOf({ loci, sire: s.sire, dam: s.dam }, want(sire, dam), false))
        .toBeCloseTo(s.fraction)
    }
  })

  it('comes back sorted, best first', () => {
    const sire = { flox: 'fl/fl', cre: '0/0' }
    const dam = { flox: 'fl/+', cre: 'Cre/0' }
    const found = betterCrosses(loci, want(sire, dam), false, sire, dam, 10)
    const fractions = found.map((s) => s.fraction)
    expect([...fractions].sort((a, b) => b - a)).toEqual(fractions)
  })

  it('returns nothing when nothing is wanted', () => {
    expect(betterCrosses(loci, new Set(), false, {}, {})).toEqual([])
  })

  it('keeps an X-linked sire legal in every suggestion', () => {
    const sire = { x: '+/Y' }
    const dam = { x: 'ko/+' }
    const keys = new Set(cross({ loci: [xlink], sire, dam })
      .filter((o) => o.genotypes.x === 'ko/Y')
      .map((o) => outcomeKey(o, true)))
    const found = betterCrosses([xlink], keys, true, sire, dam, 20)
    expect(found.length).toBeGreaterThan(0)
    expect(found.every((s) => s.sire.x.endsWith('/Y'))).toBe(true)
    expect(found.every((s) => !s.dam.x.includes('Y'))).toBe(true)
  })
})

describe('writing a cross out', () => {
  it('reads like a cage card', () => {
    expect(describeCross([flox, cre], { flox: 'fl/fl', cre: 'Cre/0' })).toBe('fl/fl ; Cre/0')
  })
})
