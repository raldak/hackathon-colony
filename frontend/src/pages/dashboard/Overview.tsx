// The colony at a glance: how many animals, how full the racks are, what is due this week, and
// which cages need a person today.
//
// Three decisions shaped this file.
//
// Every bar is a count of records, so the bars are plain and the numbers sit beside them. There
// is no estimate, no projection and no trend line, because the app would have to invent the
// denominator for any of those and a dashboard that guesses is one nobody can cite in a protocol
// renewal.
//
// Every chart has a table behind a toggle. Colour alone never carries the meaning — the sex
// split is labelled as well as coloured, and the full numbers are one click away for anyone who
// reads better in rows, is colourblind, or wants to copy a figure into a report.
//
// The thresholds are the lab's, not ours. Age band labels arrive from the server carrying the
// policy numbers that drew them ("Weanling (P21–P41)"), so a lab that weans at P24 sees its own
// boundaries, and nobody has to wonder which rulebook the chart is using.

import { useState } from 'react'
import { Link } from 'react-router-dom'
import { colourFor } from '../experiments/charts'
import type { Overview } from '../../api'

const SEX_SERIES = [
  { key: 'F' as const, label: 'Female' },
  { key: 'M' as const, label: 'Male' },
  { key: 'U' as const, label: 'Not recorded' },
]

const STAGE_TONE: Record<string, string> = {
  overdue: 'error',
  due: 'warn',
  upcoming: 'ok',
}

/** A toggle every chart carries, so the numbers are always reachable as text. */
function ChartFrame({ title, note, legend, table, children }: {
  title: string
  note?: string
  legend?: { label: string; colour: string }[]
  table: React.ReactNode
  children: React.ReactNode
}) {
  const [asTable, setAsTable] = useState(false)
  return (
    <section className="panel chart-panel">
      <div className="panel-head">
        <h3>{title}</h3>
        <span className="view-switch" role="group" aria-label={`How to show ${title.toLowerCase()}`}>
          <button type="button" className={asTable ? '' : 'on'} onClick={() => setAsTable(false)}>
            Chart
          </button>
          <button type="button" className={asTable ? 'on' : ''} onClick={() => setAsTable(true)}>
            Table
          </button>
        </span>
      </div>
      <div className="panel-body">
        {legend && legend.length > 1 && (
          <ul className="chart-legend" aria-hidden={asTable}>
            {legend.map((item) => (
              <li key={item.label}>
                <span className="swatch" style={{ background: item.colour }} />
                {item.label}
              </li>
            ))}
          </ul>
        )}
        {asTable ? table : children}
        {note && <p className="muted small">{note}</p>}
      </div>
    </section>
  )
}

/** One horizontal bar, drawn in CSS. Width is a share of the largest row, never of a guessed total. */
function Bar({ value, of, colour, title }: { value: number; of: number; colour: string; title: string }) {
  const share = of > 0 ? (value / of) * 100 : 0
  return (
    <span className="bar-track" title={title}>
      <span className="bar-fill" style={{ width: `${share}%`, background: colour }} />
    </span>
  )
}

function AgeChart({ rows }: { rows: Overview['by_age'] }) {
  const widest = Math.max(1, ...rows.map((row) => row.n))
  const legend = SEX_SERIES
    .map((series, index) => ({ label: series.label, colour: colourFor(index), key: series.key }))
    .filter((item) => rows.some((row) => row[item.key] > 0))

  return (
    <ChartFrame
      title="Animals by age"
      note="Bands come from this lab's weaning, breeding and retirement ages."
      legend={legend}
      table={
        <table className="series-table">
          <thead>
            <tr><th>Band</th>{SEX_SERIES.map((s) => <th key={s.key}>{s.label}</th>)}<th>Total</th></tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.key}>
                <th scope="row">{row.label}</th>
                {SEX_SERIES.map((s) => <td key={s.key}>{row[s.key]}</td>)}
                <td><b>{row.n}</b></td>
              </tr>
            ))}
          </tbody>
        </table>
      }
    >
      <ul className="bar-rows">
        {rows.map((row) => (
          <li key={row.key}>
            <span className="bar-label">{row.label}</span>
            <span className="bar-stack">
              {SEX_SERIES.map((series, index) => (
                row[series.key] > 0 && (
                  <span key={series.key} className="bar-seg"
                        style={{
                          flexGrow: row[series.key],
                          background: colourFor(index),
                        }}
                        title={`${series.label}: ${row[series.key]}`} />
                )
              ))}
              <span className="bar-rest" style={{ flexGrow: Math.max(0, widest - row.n) }} />
            </span>
            <span className="bar-value">{row.n}</span>
          </li>
        ))}
      </ul>
    </ChartFrame>
  )
}

function OccupancyChart({ cages }: { cages: Overview['cages'] }) {
  const widest = Math.max(1, ...cages.occupancy.map((row) => row.n))
  const full = cages.places > 0 ? Math.round((cages.housed / cages.places) * 100) : 0

  return (
    <ChartFrame
      title="Cage occupancy"
      note={`${cages.housed} animals in ${cages.places} places — ${full}% full. A cage with no limit of its own counts ${cages.default_limit}.`}
      table={
        <table className="series-table">
          <thead><tr><th>Animals in the cage</th><th>Cages</th></tr></thead>
          <tbody>
            {cages.occupancy.map((row) => (
              <tr key={row.animals}>
                <th scope="row">{row.label}</th>
                <td>{row.n}</td>
              </tr>
            ))}
          </tbody>
        </table>
      }
    >
      <ul className="bar-rows">
        {cages.occupancy.map((row) => (
          <li key={row.animals}>
            <span className="bar-label">{row.label}</span>
            <Bar value={row.n} of={widest} colour={colourFor(0)}
                 title={`${row.n} cage${row.n === 1 ? '' : 's'} with ${row.label}`} />
            <span className="bar-value">{row.n}</span>
          </li>
        ))}
      </ul>
      <p className="chart-footnote">
        <b>{cages.empty}</b> empty · <b>{cages.at_limit}</b> at their limit ·{' '}
        <b className={cages.over_limit ? 'over' : undefined}>{cages.over_limit}</b> over
      </p>
    </ChartFrame>
  )
}

function StrainChart({ rows }: { rows: Overview['by_strain'] }) {
  const shown = rows.slice(0, 8)
  const rest = rows.slice(8)
  const widest = Math.max(1, ...shown.map((row) => row.n))

  return (
    <ChartFrame
      title="Animals by strain"
      note={rest.length ? `${rest.length} more strain${rest.length === 1 ? '' : 's'} with ${rest.reduce((sum, row) => sum + row.n, 0)} animals between them.` : undefined}
      table={
        <table className="series-table">
          <thead><tr><th>Strain</th><th>Animals</th></tr></thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.label}><th scope="row">{row.label}</th><td>{row.n}</td></tr>
            ))}
          </tbody>
        </table>
      }
    >
      <ul className="bar-rows">
        {shown.map((row) => (
          <li key={row.label}>
            <span className="bar-label" title={row.label}>{row.label}</span>
            <Bar value={row.n} of={widest} colour={colourFor(2)} title={`${row.label}: ${row.n}`} />
            <span className="bar-value">{row.n}</span>
          </li>
        ))}
      </ul>
    </ChartFrame>
  )
}

function WeanList({ rows, policy }: { rows: Overview['weaning']; policy: Overview['policy'] }) {
  return (
    <section className="panel">
      <div className="panel-head">
        <h3>Weaning this week</h3>
        {rows.length > 0 && <span className="pill">{rows.length}</span>}
      </div>
      <div className="panel-body">
        {rows.length === 0 ? (
          <p className="empty">
            Nothing is due in the next seven days. Litters appear here from P
            {policy.wean_age_days - 3}, and count as overdue after P{policy.wean_latest_age_days}.
          </p>
        ) : (
          <table className="series-table">
            <thead>
              <tr><th>Cage</th><th>Born</th><th>Age</th><th>Pups</th><th>Due</th><th>Stage</th></tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.litter}>
                  <th scope="row">
                    {row.cage ? <Link to={`/cages/${row.cage}`}>{row.cage}</Link> : '—'}
                  </th>
                  <td>{row.birth_date}</td>
                  <td>P{row.age_days}</td>
                  <td>{row.pups || '—'}</td>
                  <td>{row.due_on}</td>
                  <td><span className={`chip ${STAGE_TONE[row.stage] ?? ''}`}>{row.stage}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  )
}

function AtRisk({ rows }: { rows: Overview['at_risk'] }) {
  return (
    <section className="panel">
      <div className="panel-head">
        <h3>Cages that need attention</h3>
        {rows.length > 0 && <span className="pill warn">{rows.length}</span>}
      </div>
      <div className="panel-body">
        {rows.length === 0 ? (
          <p className="empty">
            No cage is flagged. This list is the urgent and high-priority tasks the daily rules
            raised, grouped by cage — it never flags a cage the task list has not.
          </p>
        ) : (
          <ul className="risk-list">
            {rows.map((row) => (
              <li key={row.cage_id}>
                <Link to={`/cages/${row.cage}`} className="risk-cage">{row.cage}</Link>
                <ul>
                  {row.reasons.map((reason) => (
                    <li key={reason.task} className="muted small">{reason.title}</li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}

export default function OverviewPanels({ data }: { data: Overview }) {
  const { totals } = data
  return (
    <>
      <ul className="tiles">
        <li><span className="tile-figure">{totals.mice_alive}</span><span className="muted small">animals alive</span></li>
        <li><span className="tile-figure">{totals.active_cages}</span><span className="muted small">active cages</span></li>
        <li><span className="tile-figure">{totals.active_matings}</span><span className="muted small">matings running</span></li>
        <li><span className="tile-figure">{totals.nursing_litters}</span><span className="muted small">litters nursing</span></li>
        <li><span className="tile-figure">{totals.open_tasks}</span><span className="muted small">tasks open</span></li>
      </ul>

      <div className="chart-grid">
        <AgeChart rows={data.by_age} />
        <OccupancyChart cages={data.cages} />
        <StrainChart rows={data.by_strain} />
      </div>

      <div className="chart-grid">
        <WeanList rows={data.weaning} policy={data.policy} />
        <AtRisk rows={data.at_risk} />
      </div>
    </>
  )
}
