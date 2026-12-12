import { describe, expect, it } from 'vitest'
import type { Series } from '../../api'
import { areaUnderCurve, pretty, summarize, ticks, withDraft, xPositions, yRange } from './charts'

const series = (over: Partial<Series> = {}): Series => ({
  measure: 'body_weight',
  label: 'Body weight',
  units: 'g',
  shape: 'longitudinal',
  blinded: false,
  auc_basis: null,
  groups: [],
  ...over,
})

describe('summarize', () => {
  it('matches values worked by hand', () => {
    // 2, 4, 6: mean 4, SD 2, SEM 2/sqrt(3).
    const result = summarize([2, 4, 6])
    expect(result.n).toBe(3)
    expect(result.mean).toBeCloseTo(4)
    expect(result.sd).toBeCloseTo(2)
    expect(result.sem).toBeCloseTo(1.1547, 4)
  })

  it('leaves the spread undefined for one animal rather than calling it zero', () => {
    expect(summarize([42])).toEqual({ n: 1, mean: 42, sd: null, sem: null })
  })

  it('agrees with the server, which is the whole point of writing it twice', () => {
    // The Python test asserts these same three numbers for the same input.
    const result = summarize([2, 4, 6])
    expect([result.mean, result.sd]).toEqual([4, 2])
  })
})

describe('areaUnderCurve', () => {
  it('works out a rectangle', () => {
    expect(areaUnderCurve([[0, 100], [60, 100]])).toBeCloseTo(6000)
  })

  it('works out a glucose curve trapezoid by trapezoid', () => {
    // 1650 + 3375 + 6750 + 13500.
    expect(areaUnderCurve([[0, 100], [15, 120], [30, 330], [60, 120], [120, 330]]))
      .toBeCloseTo(25275)
  })

  it('has no area under a single point', () => {
    expect(areaUnderCurve([[0, 100]])).toBeNull()
  })
})

describe('withDraft', () => {
  const base = series({
    groups: [{
      group: 1, label: 'Vehicle', code: '', is_control: true,
      points: [{ x: '2026-12-11', values: [20], n: 1, mean: 20, sd: null, sem: null }],
      animals: [{ assignment: 10, uid: 'M-1', x: '2026-12-11', value: 20 }],
    }],
  })

  it('returns the series untouched when nothing has been typed', () => {
    expect(withDraft(base, [])).toBe(base)
  })

  it('moves the group mean as a second animal is typed', () => {
    const shown = withDraft(base, [{ assignment: 11, group: 1, group_label: 'Vehicle',
                                     uid: 'M-2', x: '2026-12-11', value: 30 }])
    const point = shown.groups[0].points[0]
    expect(point.n).toBe(2)
    expect(point.mean).toBeCloseTo(25)
  })

  it('treats retyping one animal as a correction, not a second reading', () => {
    const shown = withDraft(base, [{ assignment: 10, group: 1, group_label: 'Vehicle',
                                     uid: 'M-1', x: '2026-12-11', value: 26 }])
    const point = shown.groups[0].points[0]
    expect(point.n).toBe(1)
    expect(point.mean).toBeCloseTo(26)
  })

  it('opens a new group for a draft in an arm with no saved readings', () => {
    const shown = withDraft(base, [{ assignment: 20, group: 2, group_label: 'Treated',
                                     uid: 'M-9', x: '2026-12-11', value: 18 }])
    expect(shown.groups.map((g) => g.label)).toEqual(['Vehicle', 'Treated'])
  })

  it('recomputes the area under a curve as the session is typed', () => {
    const curve = series({
      shape: 'curve',
      groups: [{ group: 1, label: 'Vehicle', code: '', is_control: true, points: [],
                 animals: [] }],
    })
    const shown = withDraft(curve, [
      { assignment: 10, group: 1, group_label: 'Vehicle', uid: 'M-1', x: 0, value: 100 },
      { assignment: 10, group: 1, group_label: 'Vehicle', uid: 'M-1', x: 60, value: 100 },
    ])
    expect(shown.groups[0].auc).toBeCloseTo(6000)
  })
})

describe('xPositions', () => {
  it('spaces days by how far apart they really are', () => {
    const weights = series({
      groups: [{
        group: 1, label: 'Vehicle', code: '', is_control: true, animals: [],
        points: [
          { x: '2026-12-01', values: [], n: 0, mean: 20, sd: null, sem: null },
          { x: '2026-12-02', values: [], n: 0, mean: 21, sd: null, sem: null },
          { x: '2026-12-09', values: [], n: 0, mean: 25, sd: null, sem: null },
        ],
      }],
    })
    // A week of no weighing is a week-wide gap on the axis, not one more even step.
    expect(xPositions(weights).map((c) => c.at)).toEqual([0, 1, 8])
  })

  it('reads minutes straight off a curve', () => {
    const curve = series({
      shape: 'curve',
      groups: [{
        group: 1, label: 'V', code: '', is_control: true, animals: [],
        points: [
          { x: 60, values: [], n: 0, mean: 1, sd: null, sem: null },
          { x: 0, values: [], n: 0, mean: 1, sd: null, sem: null },
        ],
      }],
    })
    expect(xPositions(curve).map((c) => c.at)).toEqual([0, 60])
  })
})

describe('yRange', () => {
  it('keeps the error bars inside the frame', () => {
    const one = series({
      groups: [{
        group: 1, label: 'V', code: '', is_control: true, animals: [],
        points: [{ x: '2026-12-01', values: [], n: 3, mean: 100, sd: 10, sem: 5 }],
      }],
    })
    const [low, high] = yRange(one)
    expect(low).toBeLessThan(95)
    expect(high).toBeGreaterThan(105)
  })

  it('gives a flat line somewhere to sit', () => {
    const flat = series({
      groups: [{
        group: 1, label: 'V', code: '', is_control: true, animals: [],
        points: [{ x: '2026-12-01', values: [10], n: 1, mean: 10, sd: null, sem: null }],
      }],
    })
    const [low, high] = yRange(flat)
    expect(high).toBeGreaterThan(low)
  })
})

describe('ticks', () => {
  it('picks round numbers', () => {
    expect(ticks(0, 100)).toEqual([0, 25, 50, 75, 100])
  })

  it('does not run away on a flat range', () => {
    expect(ticks(5, 5)).toEqual([5])
  })
})

describe('pretty', () => {
  it('shows a dash rather than a stray NaN', () => {
    expect(pretty(null)).toBe('—')
    expect(pretty(Number.NaN)).toBe('—')
  })

  it('keeps enough digits to tell two readings apart', () => {
    expect(pretty(24.36)).toBe('24.36')
    expect(pretty(1234.5)).toBe('1235')
  })
})
