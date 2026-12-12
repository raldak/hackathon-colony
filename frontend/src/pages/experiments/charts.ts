// The arithmetic and the scales behind the study charts. No React here, so it can be tested
// as what it is: maths.
//
// The summary statistics are the server's job (so a figure and an export cannot disagree about
// what the mean was). The one exception is `withDraft` below, which previews readings that have
// been typed but not yet saved. That preview is labelled as a preview on screen, and the moment
// the round is recorded the server's numbers replace it.

import type { Series, SeriesGroup, SeriesPoint } from '../../api'

/** Six hues, assigned in this order and never cycled.
 *
 * Validated for colour-vision deficiency: the worst adjacent pair is ΔE 11.8 under protanopia,
 * clear of the 8 floor. Three of them fall below 3:1 against white, which is why every series is
 * also named — in the legend, at the end of its line, and in the table under the chart. Nobody
 * has to tell these apart by colour alone.
 */
export const SERIES_COLOURS = [
  '#257de0', '#f47230', '#00b894', '#f2a600', '#9b5de5', '#d6336c',
] as const

/** Groups past the sixth are not given an invented seventh hue; they live in the table. */
export const MAX_DRAWN_GROUPS = SERIES_COLOURS.length

export function colourFor(index: number): string {
  return SERIES_COLOURS[index % SERIES_COLOURS.length]
}

export type Draft = {
  assignment: number
  group: number
  group_label: string
  uid: string
  x: string | number | null
  value: number
}

export function summarize(values: number[]): Omit<SeriesPoint, 'x' | 'values'> {
  const n = values.length
  if (n === 0) return { n: 0, mean: null, sd: null, sem: null }
  const mean = values.reduce((a, b) => a + b, 0) / n
  // A single animal has a mean but no spread. Reporting SD 0 would draw an error bar of zero
  // height, which says "no variation measured" when what happened is "variation not measurable".
  if (n === 1) return { n: 1, mean, sd: null, sem: null }
  const variance = values.reduce((a, b) => a + (b - mean) ** 2, 0) / (n - 1)
  const sd = Math.sqrt(variance)
  return { n, mean, sd, sem: sd / Math.sqrt(n) }
}

/** Trapezoidal area under a curve, on the raw baseline — the same rule the server uses. */
export function areaUnderCurve(points: [number, number][]): number | null {
  const sorted = points.filter(([x, y]) => x !== null && y !== null).sort((a, b) => a[0] - b[0])
  if (sorted.length < 2) return null
  let total = 0
  for (let i = 1; i < sorted.length; i += 1) {
    const [x0, y0] = sorted[i - 1]
    const [x1, y1] = sorted[i]
    total += ((x1 - x0) * (y0 + y1)) / 2
  }
  return total
}

const sameX = (a: SeriesPoint['x'], b: Draft['x']) => String(a) === String(b)

/** Fold unsaved readings into a series so the chart moves as the numbers are typed.
 *
 * A typed value replaces the saved one for the same animal and x — the entry grid is showing a
 * correction in progress, and two dots for one animal at one x would quietly shift the mean.
 */
export function withDraft(series: Series, drafts: Draft[]): Series {
  if (drafts.length === 0) return series

  const groups = new Map<number, SeriesGroup>()
  for (const group of series.groups) {
    groups.set(group.group, {
      ...group,
      points: group.points.map((p) => ({ ...p, values: [...p.values] })),
      animals: group.animals.map((a) => ({ ...a })),
    })
  }

  for (const draft of drafts) {
    let group = groups.get(draft.group)
    if (!group) {
      group = {
        group: draft.group,
        label: draft.group_label,
        code: '',
        is_control: false,
        points: [],
        animals: [],
      }
      groups.set(draft.group, group)
    }
    group.animals = group.animals.filter(
      (a) => !(a.assignment === draft.assignment && sameX(a.x, draft.x)))
    group.animals.push({ assignment: draft.assignment, uid: draft.uid, x: draft.x,
                         value: draft.value })
  }

  // Rebuild every point from the animal-level values, so a replacement is counted once.
  const rebuilt: SeriesGroup[] = []
  for (const group of groups.values()) {
    const buckets = new Map<string, { x: SeriesPoint['x']; values: number[] }>()
    for (const animal of group.animals) {
      const key = String(animal.x)
      const bucket = buckets.get(key) ?? { x: animal.x, values: [] }
      bucket.values.push(animal.value)
      buckets.set(key, bucket)
    }
    const points = [...buckets.values()]
      .map(({ x, values }) => ({ x, values: [...values].sort((a, b) => a - b),
                                 ...summarize(values) }))
      .sort(byX)
    const next: SeriesGroup = { ...group, points }
    if (series.shape === 'curve') {
      next.auc = areaUnderCurve(
        points.filter((p) => p.mean !== null).map((p) => [Number(p.x), p.mean as number]))
    }
    rebuilt.push(next)
  }

  // Keep the study's own group order, with any group that only has drafts appended.
  const order = new Map(series.groups.map((g, i) => [g.group, i]))
  rebuilt.sort((a, b) => (order.get(a.group) ?? 999) - (order.get(b.group) ?? 999))
  return { ...series, groups: rebuilt }
}

function byX(a: { x: SeriesPoint['x'] }, b: { x: SeriesPoint['x'] }): number {
  if (a.x === null) return b.x === null ? 0 : 1
  if (b.x === null) return -1
  if (typeof a.x === 'number' && typeof b.x === 'number') return a.x - b.x
  return String(a.x) < String(b.x) ? -1 : String(a.x) > String(b.x) ? 1 : 0
}

/** Where each x sits on the axis.
 *
 * Days are spaced by how far apart they really are, not evenly: a gap in a weighing run is part
 * of the data, and evenly spaced labels would hide it.
 */
export function xPositions(series: Series): { x: SeriesPoint['x']; at: number; label: string }[] {
  const seen = new Map<string, SeriesPoint['x']>()
  for (const group of series.groups) {
    for (const point of group.points) seen.set(String(point.x), point.x)
  }
  const values = [...seen.values()].sort((a, b) => byX({ x: a }, { x: b }))

  if (series.shape === 'curve') {
    return values.map((x) => ({ x, at: Number(x), label: `${Number(x)}` }))
  }
  if (series.shape === 'longitudinal') {
    const days = values.map((x) => Date.parse(`${x}T00:00:00Z`) / 86_400_000)
    const first = days.length > 0 ? days[0] : 0
    return values.map((x, i) => ({ x, at: days[i] - first, label: shortDate(String(x)) }))
  }
  return values.map((x, i) => ({ x, at: i, label: '' }))
}

export function shortDate(iso: string): string {
  const parts = iso.split('-')
  return parts.length === 3 ? `${Number(parts[2])}/${Number(parts[1])}` : iso
}

/** A y range that fits the data with a little air, and never a fake zero baseline.
 *
 * Lines are read for the shape of the change, so cropping to the data is honest here — unlike a
 * bar, whose length only means anything from zero. Error bars are included in the extent so a
 * whisker is never clipped by the frame.
 */
export function yRange(series: Series): [number, number] {
  const values: number[] = []
  for (const group of series.groups) {
    for (const point of group.points) {
      if (point.mean !== null) {
        const spread = point.sem ?? 0
        values.push(point.mean - spread, point.mean + spread)
      }
      values.push(...point.values)
    }
  }
  if (values.length === 0) return [0, 1]
  let low = Math.min(...values)
  let high = Math.max(...values)
  if (low === high) {
    low -= Math.abs(low) * 0.1 || 1
    high += Math.abs(high) * 0.1 || 1
  }
  const pad = (high - low) * 0.1
  return [low - pad, high + pad]
}

/** Four or five round numbers covering a range — 0, 50, 100 rather than 3.7, 41.2, 78.7. */
export function ticks(low: number, high: number, wanted = 5): number[] {
  const span = high - low
  if (!(span > 0)) return [low]
  const rough = span / (wanted - 1)
  const magnitude = 10 ** Math.floor(Math.log10(rough))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * magnitude).find((s) => s >= rough)
             ?? 10 * magnitude
  const out: number[] = []
  for (let v = Math.ceil(low / step) * step; v <= high + step / 1000; v += step) {
    out.push(Number(v.toFixed(10)))
  }
  return out
}

/** Enough digits to tell readings apart, and no more. */
export function pretty(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—'
  // A round number stays round: an axis reading 100.0 looks like a precision nobody claimed.
  if (Number.isInteger(value) && Math.abs(value) < 100_000) return String(value)
  const size = Math.abs(value)
  if (size >= 1000) return value.toFixed(0)
  if (size >= 100) return value.toFixed(1)
  if (size >= 1) return value.toFixed(2).replace(/\.?0+$/, '')
  return value.toPrecision(2)
}
