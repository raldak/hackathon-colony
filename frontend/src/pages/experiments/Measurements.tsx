// Readings taken while a study runs, and the chart they build as they are typed.
//
// The point of this screen is that the figure exists before the study ends. Somebody weighing
// fifteen animals on a Tuesday can see the two groups separate on the Tuesday, rather than three
// months later when the spreadsheet is finally tidied.
//
// Nothing here computes a result that leaves the page. Typed-but-unsaved numbers are previewed
// locally and labelled as such; once the round is recorded, the server's summary replaces it.

import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  api, ApiError, withParams,
  type Assignment, type AssaySession, type Experiment, type MeasureCatalogue, type Page,
  type Series,
} from '../../api'
import { Link } from 'react-router-dom'
import { useSession } from '../../session'
import Collected from './Collected'
import SeriesChart from './SeriesChart'
import UploadReadings from './UploadReadings'
import { withDraft, type Draft } from './charts'

const today = () => new Date().toISOString().slice(0, 10)

/** A week of dates from the chosen day, for the blank grid somebody fills in over the week. */
function weekFrom(start: string): string[] {
  const first = new Date(`${start}T00:00:00`)
  return Array.from({ length: 7 }, (_, i) => {
    const day = new Date(first)
    day.setDate(first.getDate() + i)
    return day.toISOString().slice(0, 10)
  })
}

/** A measure this study already holds, so the picker can offer the live ones first. */
type Held = {
  measure: string
  label: string
  units: string
  shape: 'longitudinal' | 'curve' | 'endpoint'
  sessions: number[]
}

type Props = { study: Experiment; animals: Assignment[] }

export default function Measurements({ study, animals }: Props) {
  const { lab, canWrite } = useSession()
  const [catalogue, setCatalogue] = useState<MeasureCatalogue | null>(null)
  const [measured, setMeasured] = useState<Held[]>([])
  const [sessions, setSessions] = useState<AssaySession[]>([])
  const [measure, setMeasure] = useState('body_weight')
  const [sessionId, setSessionId] = useState<number | null>(null)
  const [day, setDay] = useState(today)
  const [entries, setEntries] = useState<Record<string, string>>({})
  const [series, setSeries] = useState<Series | null>(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [addingSession, setAddingSession] = useState(false)
  const [uploading, setUploading] = useState(false)
  // Bumped whenever readings land, so an open table below reloads rather than going stale.
  const [version, setVersion] = useState(0)

  const session = sessions.find((s) => s.id === sessionId) ?? null
  const label = catalogue?.groups.flatMap((g) => g.measures)
    .find((m) => m.key === measure)?.label ?? measure
  const shape = session
    ? 'curve'
    : catalogue?.groups.flatMap((g) => g.measures).find((m) => m.key === measure)?.shape
      ?? 'endpoint'

  const loadContext = useCallback(async () => {
    if (!lab) return
    try {
      const [cat, held, runs] = await Promise.all([
        api<MeasureCatalogue>(withParams('/api/experiments/measures/', { lab: lab.id })),
        api<{ measured: Held[] }>(
          withParams(`/api/experiments/${study.id}/measured/`, { lab: lab.id })),
        api<Page<AssaySession>>(
          withParams('/api/assay-sessions/', { lab: lab.id, experiment: study.id })),
      ])
      setCatalogue(cat)
      setMeasured(held.measured)
      setSessions(runs.results)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load the measurement list.')
    }
  }, [lab, study.id])

  const loadSeries = useCallback(async () => {
    if (!lab || !measure) return
    try {
      setSeries(await api<Series>(withParams(`/api/experiments/${study.id}/series/`, {
        lab: lab.id, measure, session: sessionId ?? undefined,
      })))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load the readings.')
    }
  }, [lab, study.id, measure, sessionId])

  useEffect(() => { void loadContext() }, [loadContext])
  useEffect(() => { void loadSeries() }, [loadSeries])

  // The timepoints on screen: the usual set, plus any this session already holds.
  const minutes = useMemo(() => {
    const set = new Set<number>(catalogue?.curve_minutes ?? [])
    for (const group of series?.groups ?? []) {
      for (const point of group.points) if (typeof point.x === 'number') set.add(point.x)
    }
    return [...set].sort((a, b) => a - b)
  }, [catalogue, series])

  const drafts = useMemo<Draft[]>(() => {
    const out: Draft[] = []
    for (const [key, raw] of Object.entries(entries)) {
      const value = Number(raw)
      if (raw.trim() === '' || Number.isNaN(value)) continue
      const [idPart, minutePart] = key.split(':')
      const animal = animals.find((a) => a.id === Number(idPart))
      if (!animal) continue
      out.push({
        assignment: animal.id,
        group: animal.group,
        group_label: animal.group_label,
        uid: animal.mouse_uid,
        x: shape === 'curve' ? Number(minutePart) : shape === 'longitudinal' ? day : null,
        value,
      })
    }
    return out
  }, [entries, animals, shape, day])

  const shown = useMemo(
    () => (series ? withDraft(series, drafts) : null), [series, drafts])

  async function record() {
    if (!lab || drafts.length === 0) return
    setBusy(true)
    setError('')
    try {
      const rows = drafts.map((draft) => ({
        assignment: draft.assignment,
        measure,
        value: draft.value,
        ...(shape === 'curve' ? { minutes: Number(draft.x) } : {}),
        ...(shape === 'longitudinal' ? { recorded_on: day } : {}),
      }))
      const result = await api<{ recorded: number }>(
        `/api/experiments/${study.id}/measurements/`,
        { method: 'POST', body: { lab: lab.id, session: sessionId, rows } })
      setEntries({})
      setNote(`${result.recorded} ${result.recorded === 1 ? 'reading' : 'readings'} recorded.`)
      setVersion((n) => n + 1)
      await Promise.all([loadSeries(), loadContext()])
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Nothing was recorded.')
    } finally {
      setBusy(false)
    }
  }

  const set = (key: string, value: string) =>
    setEntries((current) => ({ ...current, [key]: value }))

  if (!catalogue) return <p className="muted">Loading the measurement list…</p>

  return (
    <section className="measurements">
      {error && <p className="error" role="alert">{error}</p>}
      {note && !error && <p className="ok-note" role="status">{note}</p>}

      <div className="measure-bar">
        <label>
          Measure
          <select value={measure} onChange={(e) => { setMeasure(e.target.value); setEntries({}) }}>
            {catalogue.groups.map((group) => (
              <optgroup key={group.name} label={group.name}>
                {group.measures.map((m) => (
                  <option key={m.key} value={m.key}>
                    {m.label}{m.units && ` (${m.units})`}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>

        <label>
          Session
          <select value={sessionId ?? ''}
                  onChange={(e) => {
                    setSessionId(e.target.value ? Number(e.target.value) : null)
                    setEntries({})
                  }}>
            <option value="">None — a reading per day</option>
            {sessions.map((s) => (
              <option key={s.id} value={s.id}>{s.title} · {s.performed_on}</option>
            ))}
          </select>
        </label>

        {shape === 'longitudinal' && !session && (
          <label>
            Date
            <input type="date" value={day} max={today()}
                   onChange={(e) => setDay(e.target.value)} />
          </label>
        )}

        <span className="bar-actions">
          <Link className="button-link" to={`/studies/${study.id}/record?measure=${measure}${
            sessionId ? `&session=${sessionId}` : ''}`}>
            Print a recording sheet
          </Link>
          {canWrite && (
            <button type="button" className="quiet"
                    onClick={() => setUploading((open) => !open)}>
              {uploading ? 'Close upload' : 'Upload a filled sheet'}
            </button>
          )}
          {canWrite && (
            <button type="button" className="quiet"
                    onClick={() => setAddingSession((open) => !open)}>
              {addingSession ? 'Cancel' : 'New GTT / ITT'}
            </button>
          )}
        </span>
      </div>

      {measured.length > 0 && (
        <p className="measured-chips">
          <span className="muted small">Already recorded here:</span>
          {measured.map((m) => (
            <button key={m.measure} type="button"
                    className={`chip-pick${m.measure === measure ? ' on' : ''}`}
                    onClick={() => { setMeasure(m.measure); setEntries({}) }}>
              {m.label}
            </button>
          ))}
        </p>
      )}

      {addingSession && lab && (
        <SessionForm studyId={study.id} labId={lab.id}
                     onDone={async (created) => {
                       setAddingSession(false)
                       await loadContext()
                       setSessionId(created.id)
                       setMeasure('glucose')
                       setEntries({})
                     }}
                     onError={setError} />
      )}

      {session && (
        <p className="muted small">
          {session.title} on {session.performed_on}
          {session.fast_hours !== null && <> · fasted {session.fast_hours} h</>}
          {session.challenge_dose !== null && (
            <> · {session.challenge_dose} {session.challenge_units}
              {session.route && ` ${session.route}`}</>
          )}
        </p>
      )}

      {uploading && canWrite && lab && (
        <UploadReadings
          study={study} animals={animals} labId={lab.id} measure={measure}
          measureLabel={label} units={series?.units ?? ''} shape={shape} sessionId={sessionId}
          template={shape === 'curve' ? minutes : weekFrom(day)}
          onSaved={async (count) => {
            setNote(`${count} ${count === 1 ? 'reading' : 'readings'} saved from the file.`)
            setVersion((n) => n + 1)
            await Promise.all([loadSeries(), loadContext()])
          }} />
      )}

      {shown && <SeriesChart series={shown} unsaved={drafts.length} />}

      {!canWrite ? (
        <p className="muted small">You can read this study but not add readings to it.</p>
      ) : animals.length === 0 ? (
        <p className="muted">No animals on this study yet, so there is nothing to measure.</p>
      ) : (
        <>
          <h3>
            {shape === 'curve' ? `Enter the ${session?.kind_label ?? 'session'} readings`
             : shape === 'longitudinal' ? `Enter ${day}`
             : 'Enter the endpoint readings'}
          </h3>
          <div className="scroll-x">
            <table className="entry-grid">
              <thead>
                <tr>
                  <th>Animal</th>
                  <th>Group</th>
                  {shape === 'curve'
                    ? minutes.map((m) => <th key={m}>{m} min</th>)
                    : <th>Value</th>}
                </tr>
              </thead>
              <tbody>
                {animals.map((animal) => (
                  <tr key={animal.id}>
                    <td>{animal.mouse_uid}</td>
                    <td className="muted small">{animal.group_label}</td>
                    {shape === 'curve' ? minutes.map((m) => (
                      <td key={m}>
                        <input inputMode="decimal" aria-label={`${animal.mouse_uid} at ${m}
                               minutes`.replace(/\s+/g, ' ')}
                               value={entries[`${animal.id}:${m}`] ?? ''}
                               onChange={(e) => set(`${animal.id}:${m}`, e.target.value)} />
                      </td>
                    )) : (
                      <td>
                        <input inputMode="decimal" aria-label={animal.mouse_uid}
                               value={entries[`${animal.id}`] ?? ''}
                               onChange={(e) => set(`${animal.id}`, e.target.value)} />
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="actions">
            <button type="button" onClick={record} disabled={busy || drafts.length === 0}>
              {busy ? 'Recording…'
                    : `Record ${drafts.length || 'nothing'} ${
                        drafts.length === 1 ? 'reading' : 'readings'}`}
            </button>
            {drafts.length > 0 && (
              <button type="button" className="quiet" onClick={() => setEntries({})}>
                Clear what I typed
              </button>
            )}
          </div>
          <p className="muted small">
            A box left empty records nothing. Re-entering an animal on a day it already has is
            treated as a correction, and what it replaced is kept on the animal’s timeline.
          </p>
        </>
      )}

      {lab && (
        <Collected study={study} labId={lab.id} measured={measured} sessions={sessions}
                   version={version} canWrite={canWrite}
                   onSessionRemoved={async () => {
                     setVersion((n) => n + 1)
                     await loadContext()
                   }} />
      )}
    </section>
  )
}

function SessionForm({ studyId, labId, onDone, onError }: {
  studyId: number
  labId: number
  onDone: (session: AssaySession) => void | Promise<void>
  onError: (message: string) => void
}) {
  const [kind, setKind] = useState('gtt')
  const [performedOn, setPerformedOn] = useState(today)
  const [fastHours, setFastHours] = useState('6')
  const [dose, setDose] = useState('2')
  const [units, setUnits] = useState('g/kg')
  const [route, setRoute] = useState('ip')
  const [busy, setBusy] = useState(false)

  async function create(event: React.FormEvent) {
    event.preventDefault()
    setBusy(true)
    try {
      const created = await api<AssaySession>('/api/assay-sessions/', {
        method: 'POST',
        body: {
          lab: labId, experiment: studyId, kind, performed_on: performedOn,
          fast_hours: fastHours === '' ? null : Number(fastHours),
          challenge_dose: dose === '' ? null : Number(dose),
          challenge_units: units, route,
        },
      })
      await onDone(created)
    } catch (err) {
      onError(err instanceof ApiError ? err.message : 'The session was not created.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="session-form" onSubmit={create}>
      <p className="muted small">
        The fast and the challenge dose are part of the result, not trivia: a 6 h and a 16 h fast
        give different curves, so they are recorded with the readings rather than in someone’s
        notebook.
      </p>
      <div className="row">
        <label>
          Test
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="gtt">Glucose tolerance (GTT)</option>
            <option value="itt">Insulin tolerance (ITT)</option>
            <option value="ptt">Pyruvate tolerance (PTT)</option>
            <option value="meal">Meal challenge</option>
            <option value="other">Other</option>
          </select>
        </label>
        <label>
          Date
          <input type="date" value={performedOn} max={today()}
                 onChange={(e) => setPerformedOn(e.target.value)} />
        </label>
        <label>
          Fast (h)
          <input inputMode="decimal" value={fastHours}
                 onChange={(e) => setFastHours(e.target.value)} />
        </label>
        <label>
          Dose
          <input inputMode="decimal" value={dose} onChange={(e) => setDose(e.target.value)} />
        </label>
        <label>
          Units
          <input value={units} onChange={(e) => setUnits(e.target.value)} />
        </label>
        <label>
          Route
          <select value={route} onChange={(e) => setRoute(e.target.value)}>
            <option value="ip">ip</option>
            <option value="po">po</option>
            <option value="iv">iv</option>
            <option value="sc">sc</option>
          </select>
        </label>
      </div>
      <button type="submit" disabled={busy}>{busy ? 'Creating…' : 'Create session'}</button>
    </form>
  )
}
