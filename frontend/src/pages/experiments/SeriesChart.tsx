// One measure, drawn the way that measure wants to be drawn.
//
// Lines over days, a curve with its area for a tolerance test, and a dot per animal for an
// endpoint. Plain SVG: a chart is a few hundred lines of geometry, and a charting library would
// be a dependency to keep current for the rest of the app's life.
//
// Every series is named three times — legend, the end of its line, and the table underneath — so
// nobody has to tell two groups apart by colour alone.

import { useId, useState } from 'react'
import type { Series, SeriesGroup } from '../../api'
import { colourFor, MAX_DRAWN_GROUPS, pretty, ticks, xPositions, yRange } from './charts'

const W = 760
const H = 340
const PAD = { top: 18, right: 124, bottom: 46, left: 62 }
const PLOT = { w: W - PAD.left - PAD.right, h: H - PAD.top - PAD.bottom }

type Props = {
  series: Series
  /** How many of the readings on screen have been typed but not yet recorded. */
  unsaved?: number
}

export default function SeriesChart({ series, unsaved = 0 }: Props) {
  const [view, setView] = useState<'chart' | 'table'>('chart')
  const drawn = series.groups.slice(0, MAX_DRAWN_GROUPS)
  const spare = series.groups.length - drawn.length
  const axis = `${series.label}${series.units ? ` (${series.units})` : ''}`
  const empty = series.groups.every((g) => g.points.length === 0)

  return (
    <figure className="chart">
      <figcaption>
        <span>
          <strong>{axis}</strong>
          {series.blinded && <span className="chip small"> blinded</span>}
          {unsaved > 0 && (
            <span className="chip small warn-chip"> {unsaved} not yet recorded</span>
          )}
        </span>
        <span className="view-switch" role="group" aria-label="How to show the readings">
          <button type="button" className={view === 'chart' ? 'on' : ''}
                  onClick={() => setView('chart')}>Chart</button>
          <button type="button" className={view === 'table' ? 'on' : ''}
                  onClick={() => setView('table')}>Table</button>
        </span>
      </figcaption>

      {empty ? (
        <p className="muted center pad">No readings yet. They appear here as they are entered.</p>
      ) : view === 'table' ? (
        <SeriesTable series={series} />
      ) : series.shape === 'endpoint' ? (
        <DotPlot series={series} groups={drawn} />
      ) : (
        <LinePlot series={series} groups={drawn} />
      )}

      {spare > 0 && (
        <p className="muted small">
          {spare} further {spare === 1 ? 'group is' : 'groups are'} in the table. Past six lines a
          chart stops being readable, so the extras are not given invented colours.
        </p>
      )}
      {series.shape === 'curve' && series.auc_basis && (
        <p className="muted small">
          Area under the curve is {series.auc_basis}, computed from the group means — say so in
          the figure legend, because the incremental area is a different number.
        </p>
      )}
    </figure>
  )
}

/** Where to write each line's name, nudged apart so two names never land on each other.
 *
 * Text stays in the ink colour rather than the series colour — a coloured word is harder to read
 * than a black one, and the swatch beside it in the legend already carries the identity.
 */
function endLabels(
  groups: SeriesGroup[],
  column: (key: string) => { at: number } | undefined,
  xAt: (at: number) => number,
  yAt: (value: number) => number,
): { group: number; text: string; x: number; y: number }[] {
  const placed = groups
    .map((group) => {
      const last = group.points
        .filter((p) => p.mean !== null)
        .map((p) => ({ ...p, at: column(String(p.x))?.at ?? 0 }))
        .sort((a, b) => a.at - b.at)
        .at(-1)
      return last
        ? { group: group.group, text: group.label, x: xAt(last.at) + 12,
            y: yAt(last.mean as number) }
        : null
    })
    .filter((label): label is { group: number; text: string; x: number; y: number } =>
      label !== null)
    .sort((a, b) => a.y - b.y)

  for (let i = 1; i < placed.length; i += 1) {
    const gap = placed[i].y - placed[i - 1].y
    if (gap < 15) placed[i].y = placed[i - 1].y + 15
  }
  return placed
}

function Legend({ groups }: { groups: SeriesGroup[] }) {
  if (groups.length < 2) return null
  return (
    <ul className="chart-legend">
      {groups.map((group, i) => (
        <li key={group.group}>
          <span className="swatch" style={{ background: colourFor(i) }} aria-hidden="true" />
          {group.label}
          {group.is_control && <span className="muted small"> control</span>}
        </li>
      ))}
    </ul>
  )
}

function LinePlot({ series, groups }: { series: Series; groups: SeriesGroup[] }) {
  const [hover, setHover] = useState<number | null>(null)
  const clip = useId()
  const columns = xPositions(series)
  const [low, high] = yRange(series)

  const spread = (columns.at(-1)?.at ?? 0) - (columns[0]?.at ?? 0)
  const xAt = (at: number) =>
    PAD.left + (spread === 0 ? PLOT.w / 2 : ((at - columns[0].at) / spread) * PLOT.w)
  const yAt = (value: number) =>
    PAD.top + PLOT.h - ((value - low) / (high - low)) * PLOT.h
  const column = (key: string) => columns.find((c) => String(c.x) === key)

  // Crowded day axes get every other label rather than a pile of overlapping text.
  const every = Math.ceil(columns.length / 9)

  return (
    <>
      <Legend groups={groups} />
      <div className="chart-plot">
        <svg viewBox={`0 0 ${W} ${H}`} role="img"
             aria-label={`${series.label} by group, ${columns.length} timepoints`}
             onMouseLeave={() => setHover(null)}>
          <defs>
            <clipPath id={clip}>
              <rect x={PAD.left} y={PAD.top - 6} width={PLOT.w} height={PLOT.h + 12} />
            </clipPath>
          </defs>

          {ticks(low, high).map((value) => (
            <g key={value}>
              <line x1={PAD.left} x2={PAD.left + PLOT.w} y1={yAt(value)} y2={yAt(value)}
                    className="grid" />
              <text x={PAD.left - 10} y={yAt(value)} className="axis-text" textAnchor="end"
                    dominantBaseline="middle">{pretty(value)}</text>
            </g>
          ))}
          <line x1={PAD.left} x2={PAD.left + PLOT.w} y1={PAD.top + PLOT.h} y2={PAD.top + PLOT.h}
                className="axis-line" />

          {columns.map((c, i) => (
            // Counted from the end, so the most recent day always gets a label and no two
            // labels end up a pixel apart.
            ((columns.length - 1 - i) % every === 0) && (
              <text key={String(c.x)} x={xAt(c.at)} y={PAD.top + PLOT.h + 22}
                    className="axis-text" textAnchor="middle">{c.label}</text>
            )
          ))}
          <text x={PAD.left + PLOT.w / 2} y={H - 6} className="axis-text" textAnchor="middle">
            {series.shape === 'curve' ? 'minutes after the challenge' : 'date'}
          </text>

          {hover !== null && (
            <line x1={xAt(columns[hover].at)} x2={xAt(columns[hover].at)} y1={PAD.top}
                  y2={PAD.top + PLOT.h} className="crosshair" />
          )}

          <g clipPath={`url(#${clip})`}>
            {groups.map((group, gi) => {
              const drawable = group.points
                .filter((p) => p.mean !== null)
                .map((p) => ({ ...p, at: column(String(p.x))?.at ?? 0 }))
                .sort((a, b) => a.at - b.at)
              const path = drawable
                .map((p, i) => `${i === 0 ? 'M' : 'L'}${xAt(p.at)} ${yAt(p.mean as number)}`)
                .join(' ')
              return (
                <g key={group.group} stroke={colourFor(gi)} fill={colourFor(gi)}>
                  <path d={path} fill="none" strokeWidth={2} strokeLinejoin="round"
                        strokeLinecap="round" />
                  {drawable.map((p) => (
                    <g key={String(p.x)}>
                      {p.sem !== null && (
                        <line x1={xAt(p.at)} x2={xAt(p.at)}
                              y1={yAt((p.mean as number) - p.sem)}
                              y2={yAt((p.mean as number) + p.sem)} strokeWidth={1.5} />
                      )}
                      <circle cx={xAt(p.at)} cy={yAt(p.mean as number)} r={4.5}
                              stroke="#fff" strokeWidth={2} />
                    </g>
                  ))}
                </g>
              )
            })}
          </g>

          {/* Outside the clip on purpose: the name of a line sits past the end of the plot, and
              the first version of this clipped every label away. */}
          {groups.length <= 4 && endLabels(groups, column, xAt, yAt).map((label) => (
            <text key={label.group} x={label.x} y={label.y} className="series-label"
                  dominantBaseline="middle">
              {label.text}
            </text>
          ))}

          {columns.map((c, i) => (
            <rect key={String(c.x)} x={xAt(c.at) - PLOT.w / (columns.length * 2) - 1}
                  y={PAD.top} width={PLOT.w / columns.length + 2} height={PLOT.h}
                  fill="transparent" onMouseEnter={() => setHover(i)} />
          ))}
        </svg>

        {hover !== null && (
          <Tooltip at={xAt(columns[hover].at) / W} heading={
            series.shape === 'curve' ? `${columns[hover].label} min` : String(columns[hover].x)}>
            {groups.map((group, gi) => {
              const point = group.points.find((p) => String(p.x) === String(columns[hover].x))
              if (!point || point.mean === null) return null
              return (
                <li key={group.group}>
                  <span className="swatch" style={{ background: colourFor(gi) }} />
                  {group.label}: <strong>{pretty(point.mean)}</strong>
                  {point.sem !== null && <> ± {pretty(point.sem)}</>}
                  <span className="muted"> n={point.n}</span>
                </li>
              )
            })}
          </Tooltip>
        )}
      </div>

      {series.shape === 'curve' && groups.some((g) => g.auc != null) && (
        <table className="auc">
          <caption>Area under the curve</caption>
          <thead><tr><th>Group</th><th>AUC</th></tr></thead>
          <tbody>
            {groups.map((group, gi) => (
              <tr key={group.group}>
                <td>
                  <span className="swatch" style={{ background: colourFor(gi) }} />
                  {group.label}
                </td>
                <td>{pretty(group.auc ?? null)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}

/** One dot per animal, with the group mean across them.
 *
 * Never a bar of means on its own: a six-animal group where one animal carries the difference
 * looks exactly like a six-animal group where all six moved, and that is the whole question.
 */
function DotPlot({ series, groups }: { series: Series; groups: SeriesGroup[] }) {
  const [hover, setHover] = useState<{ gi: number; uid: string; value: number } | null>(null)
  const [low, high] = yRange(series)
  const band = PLOT.w / Math.max(groups.length, 1)
  const centre = (gi: number) => PAD.left + band * gi + band / 2
  const yAt = (value: number) => PAD.top + PLOT.h - ((value - low) / (high - low)) * PLOT.h

  return (
    <div className="chart-plot">
      <svg viewBox={`0 0 ${W} ${H}`} role="img"
           aria-label={`${series.label}, one point per animal in each group`}
           onMouseLeave={() => setHover(null)}>
        {ticks(low, high).map((value) => (
          <g key={value}>
            <line x1={PAD.left} x2={PAD.left + PLOT.w} y1={yAt(value)} y2={yAt(value)}
                  className="grid" />
            <text x={PAD.left - 10} y={yAt(value)} className="axis-text" textAnchor="end"
                  dominantBaseline="middle">{pretty(value)}</text>
          </g>
        ))}
        <line x1={PAD.left} x2={PAD.left + PLOT.w} y1={PAD.top + PLOT.h} y2={PAD.top + PLOT.h}
              className="axis-line" />

        {groups.map((group, gi) => {
          const point = group.points[0]
          const animals = group.animals
          return (
            <g key={group.group}>
              {point?.mean != null && (
                <>
                  <line x1={centre(gi) - 26} x2={centre(gi) + 26} y1={yAt(point.mean)}
                        y2={yAt(point.mean)} stroke={colourFor(gi)} strokeWidth={2.5} />
                  {point.sem !== null && (
                    <line x1={centre(gi)} x2={centre(gi)} y1={yAt(point.mean - point.sem)}
                          y2={yAt(point.mean + point.sem)} stroke={colourFor(gi)}
                          strokeWidth={1.5} />
                  )}
                </>
              )}
              {animals.map((animal, ai) => {
                // Spread side to side by position in the list, not at random: a chart that
                // rearranges itself every render is one nobody trusts. The spread is centred on
                // the group's mean bar, in rows of five once there are more animals than that.
                const row = Math.min(animals.length - Math.floor(ai / 5) * 5, 5)
                const offset = ((ai % 5) - (row - 1) / 2) * 11
                return (
                  <circle key={`${animal.assignment}-${ai}`} cx={centre(gi) + offset}
                          cy={yAt(animal.value)} r={5} fill={colourFor(gi)} fillOpacity={0.75}
                          stroke="#fff" strokeWidth={1.5}
                          onMouseEnter={() => setHover({ gi, uid: animal.uid,
                                                         value: animal.value })}>
                    <title>{animal.uid}: {pretty(animal.value)} {series.units}</title>
                  </circle>
                )
              })}
              <text x={centre(gi)} y={PAD.top + PLOT.h + 22} className="axis-text"
                    textAnchor="middle">{group.label}</text>
              <text x={centre(gi)} y={PAD.top + PLOT.h + 38} className="axis-text muted-text"
                    textAnchor="middle">n={point?.n ?? 0}</text>
            </g>
          )
        })}
      </svg>

      {hover && (
        <Tooltip at={centre(hover.gi) / W} heading={hover.uid}>
          <li>{pretty(hover.value)} {series.units}</li>
        </Tooltip>
      )}
    </div>
  )
}

function Tooltip({ at, heading, children }: {
  at: number
  heading: string
  children: React.ReactNode
}) {
  return (
    <div className="chart-tip" style={{ left: `${Math.min(Math.max(at, 0.08), 0.82) * 100}%` }}>
      <p className="tip-head">{heading}</p>
      <ul>{children}</ul>
    </div>
  )
}

/** The same numbers as a table — what gets read into a notebook, and what a screen reader reads.
 *
 * It is also why the palette is allowed to use hues that sit under 3:1 against white: no reading
 * on this page is available only as a coloured mark.
 */
function SeriesTable({ series }: { series: Series }) {
  const columns = xPositions(series)
  return (
    <div className="scroll-x">
      <table className="series-table">
        <thead>
          <tr>
            <th>Group</th>
            {series.shape !== 'endpoint' && <th />}
            {columns.map((c) => (
              <th key={String(c.x)}>
                {series.shape === 'curve' ? `${c.label} min`
                 : series.shape === 'longitudinal' ? String(c.x) : 'value'}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {series.groups.map((group, gi) => (
            <tr key={group.group}>
              <th scope="row">
                <span className="swatch" style={{ background: colourFor(gi) }} />
                {group.label}
              </th>
              {series.shape !== 'endpoint' && <td className="muted small">mean ± SEM (n)</td>}
              {columns.map((c) => {
                const point = group.points.find((p) => String(p.x) === String(c.x))
                if (!point || point.mean === null) return <td key={String(c.x)}>—</td>
                return (
                  <td key={String(c.x)}>
                    {pretty(point.mean)}
                    {point.sem !== null && <> ± {pretty(point.sem)}</>}
                    <span className="muted"> ({point.n})</span>
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
