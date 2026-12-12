// The sheet you carry to the scale, and the file you bring back.
//
// Unlike the bench sheet, this one is designed to be typed back in: the column headings it prints
// are exactly the headings the upload reads, so a filled sheet transcribes straight into a
// spreadsheet with no decisions in between. One grid, two directions.
//
// It prints from the browser for the same reasons the bench sheet does — a print stylesheet on a
// plain table survives a lab printer better than anything generated.

import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import {
  api, ApiError, withParams,
  type Assignment, type AssaySession, type Experiment, type MeasureCatalogue, type Page,
} from '../../api'
import { useSession } from '../../session'

const SPARE_ROWS = 2

const isoDay = (date: Date) => date.toISOString().slice(0, 10)

export default function RecordSheet() {
  const { id } = useParams()
  const [params, setParams] = useSearchParams()
  const { lab } = useSession()
  const [study, setStudy] = useState<Experiment | null>(null)
  const [animals, setAnimals] = useState<Assignment[]>([])
  const [catalogue, setCatalogue] = useState<MeasureCatalogue | null>(null)
  const [sessions, setSessions] = useState<AssaySession[]>([])
  const [error, setError] = useState('')

  const measure = params.get('measure') || 'body_weight'
  const sessionId = params.get('session') ? Number(params.get('session')) : null
  const days = Math.min(Math.max(Number(params.get('days') || 7), 1), 14)
  const from = params.get('from') || isoDay(new Date())

  const load = useCallback(async () => {
    if (!id || !lab) return
    try {
      const [experiment, assignments, cat, runs] = await Promise.all([
        api<Experiment>(`/api/experiments/${id}/`),
        api<Page<Assignment>>(withParams('/api/assignments/', { experiment: id, lab: lab.id })),
        api<MeasureCatalogue>(withParams('/api/experiments/measures/', { lab: lab.id })),
        api<Page<AssaySession>>(
          withParams('/api/assay-sessions/', { lab: lab.id, experiment: id })),
      ])
      setStudy(experiment)
      setAnimals(assignments.results.filter((a) => a.status === 'assigned'))
      setCatalogue(cat)
      setSessions(runs.results)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load the study.')
    }
  }, [id, lab])

  useEffect(() => { void load() }, [load])

  const all = useMemo(() => catalogue?.groups.flatMap((g) => g.measures) ?? [], [catalogue])
  const chosen = all.find((m) => m.key === measure)
  const session = sessions.find((s) => s.id === sessionId) ?? null
  const shape = session ? 'curve' : chosen?.shape ?? 'endpoint'

  // The columns, and the headings the upload will read back.
  const columns = useMemo(() => {
    if (shape === 'curve') {
      return (catalogue?.curve_minutes ?? [])
        .map((m) => ({ head: String(m), show: `${m} min`, sub: String(m) }))
    }
    if (shape === 'longitudinal') {
      const start = new Date(`${from}T00:00:00`)
      return Array.from({ length: days }, (_, i) => {
        const day = new Date(start)
        day.setDate(start.getDate() + i)
        // The full date is the heading, not a prettier short form: whoever types this sheet up
        // should copy what is printed, and 12-11 is two different days in two countries.
        return { head: isoDay(day),
                 show: isoDay(day),
                 sub: day.toLocaleDateString(undefined, { weekday: 'short' }) }
      })
    }
    return [{ head: 'value', show: chosen?.units || 'value', sub: 'value' }]
  }, [shape, catalogue, days, from, chosen])

  if (error) return <p className="error" role="alert">{error}</p>
  if (!study || !catalogue) return <p className="center muted">Loading…</p>

  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params)
    next.set(key, value)
    if (key === 'session' && value === '') next.delete('session')
    setParams(next, { replace: true })
  }

  const title = session
    ? `${session.title} — ${chosen?.label ?? measure}`
    : chosen?.label ?? measure

  return (
    <section className={`sheet-page${columns.length > 3 ? ' wide-sheet' : ''}`}>
      <div className="sheet-controls no-print">
        <Link to={`/studies/${study.id}`} className="back">← Back to the study</Link>
        <label>
          Measure
          <select value={measure} onChange={(e) => set('measure', e.target.value)}>
            {catalogue.groups.map((group) => (
              <optgroup key={group.name} label={group.name}>
                {group.measures.map((m) => (
                  <option key={m.key} value={m.key}>{m.label}</option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
        <label>
          Session
          <select value={sessionId ?? ''} onChange={(e) => set('session', e.target.value)}>
            <option value="">None — a column per day</option>
            {sessions.map((s) => (
              <option key={s.id} value={s.id}>{s.title} · {s.performed_on}</option>
            ))}
          </select>
        </label>
        {shape === 'longitudinal' && (
          <>
            <label>
              From
              <input type="date" value={from} onChange={(e) => set('from', e.target.value)} />
            </label>
            <label>
              Days
              <input type="number" min={1} max={14} value={days}
                     onChange={(e) => set('days', e.target.value)} />
            </label>
          </>
        )}
        <button type="button" onClick={() => window.print()}>Print this sheet</button>
        <p className="muted small">
          The headings print as the upload reads them, so a filled sheet types straight back in:
          the animal, then one column per {shape === 'curve' ? 'timepoint' : 'date'}. The{' '}
          <code>#</code>, group, cage and notes columns are for whoever is holding it — the upload
          ignores them.
          {columns.length > 3 && ' This many columns prints best in landscape.'}
        </p>
      </div>

      <article className="bench-sheet">
        <header>
          <div>
            <h1>{study.code}</h1>
            <p className="sheet-title">{title}{chosen?.units && ` · ${chosen.units}`}</p>
          </div>
          <dl className="sheet-meta">
            <div><dt>Printed</dt><dd>{new Date().toLocaleDateString()}</dd></div>
            <div><dt>Protocol</dt><dd>{study.protocol_number || '—'}</dd></div>
            <div><dt>Workspace</dt><dd>{study.lab_name}</dd></div>
            {session && <div><dt>Fast</dt>
              <dd>{session.fast_hours === null ? '—' : `${session.fast_hours} h`}</dd></div>}
            {session && session.challenge_dose !== null && (
              <div><dt>Challenge</dt>
                <dd>{session.challenge_dose} {session.challenge_units} {session.route}</dd></div>
            )}
          </dl>
        </header>

        <div className="sheet-signoff">
          <span>Recorded by <u>&nbsp;</u></span>
          <span>Scale / meter <u>&nbsp;</u></span>
          {session
            ? <span>Challenge given at <u>&nbsp;</u></span>
            : <span>Time <u>&nbsp;</u></span>}
          <span>Checked by <u>&nbsp;</u></span>
        </div>

        <h2>Animals ({animals.length})</h2>
        <table className="sheet-animals record-grid">
          <thead>
            <tr>
              <th className="n">#</th>
              <th>animal</th>
              <th>Group</th>
              <th>Cage</th>
              {columns.map((column) => (
                <th key={column.head} className="blank">
                  {column.show}
                  <div className="sub">{column.sub}</div>
                </th>
              ))}
              <th className="blank wide">Notes</th>
            </tr>
          </thead>
          <tbody>
            {animals.map((animal, index) => (
              <tr key={animal.id}>
                <td className="n">{index + 1}</td>
                <td><strong>{animal.mouse_uid}</strong></td>
                <td>{study.blinded
                  ? study.groups.find((g) => g.id === animal.group)?.code || animal.group_label
                  : animal.group_label}</td>
                <td>{animal.cage_barcode || '—'}</td>
                {columns.map((column) => <td key={column.head} className="blank" />)}
                <td className="blank wide" />
              </tr>
            ))}
            {Array.from({ length: SPARE_ROWS }, (_, i) => (
              <tr key={`spare-${i}`} className="spare">
                <td className="n">{animals.length + i + 1}</td>
                <td className="blank" /><td className="blank" /><td className="blank" />
                {columns.map((column) => <td key={column.head} className="blank" />)}
                <td className="blank wide" />
              </tr>
            ))}
          </tbody>
        </table>

        <h2>Anything that happened</h2>
        <div className="sheet-notes" />

        <footer className="sheet-footer">
          <span>{study.code} · {title} · printed {new Date().toLocaleString()}</span>
          <span>
            Paper is the draft. The reading counts once it is uploaded or typed in, where it gets
            a date and a name against it.
          </span>
        </footer>
      </article>
    </section>
  )
}
