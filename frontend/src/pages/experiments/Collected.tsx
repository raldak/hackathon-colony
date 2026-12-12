// What this study has actually collected: the sessions that were run, and every reading in them.
//
// The charts above summarize. This is the other half, and a study needs both: a group mean is
// what you show, and the animal-by-animal table is what you check it against when a reviewer asks
// — or when a curve looks wrong and the question is which animal did it.

import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  api, ApiError, withParams, type AssaySession, type Experiment, type Series,
} from '../../api'
import { colourFor, pretty, shortDate, xPositions } from './charts'

type Held = {
  measure: string
  label: string
  units: string
  shape: 'longitudinal' | 'curve' | 'endpoint'
  sessions: number[]
}

type Props = {
  study: Experiment
  labId: number
  measured: Held[]
  sessions: AssaySession[]
  /** Changes when readings are saved, so an open table reloads instead of going stale. */
  version: number
  onSessionRemoved: () => void | Promise<void>
  canWrite: boolean
}

export default function Collected({ study, labId, measured, sessions, version,
                                    onSessionRemoved, canWrite }: Props) {
  const [error, setError] = useState('')

  // One row per measure, and a separate row for each session a curve was read in: a GTT in week 2
  // and a GTT in week 8 are two results, not one table.
  const rows: { key: string; held: Held; session: AssaySession | null }[] = []
  for (const held of measured) {
    if (held.sessions.length === 0) {
      rows.push({ key: held.measure, held, session: null })
    }
    for (const id of held.sessions) {
      const session = sessions.find((s) => s.id === id) ?? null
      rows.push({ key: `${held.measure}-${id}`, held, session })
    }
  }

  async function removeSession(session: AssaySession) {
    setError('')
    try {
      await api(withParams(`/api/assay-sessions/${session.id}/`, { lab: labId }),
                { method: 'DELETE' })
      await onSessionRemoved()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'That session was not removed.')
    }
  }

  return (
    <section className="collected">
      <h3>Sessions run on this study</h3>
      {error && <p className="error" role="alert">{error}</p>}
      {sessions.length === 0 ? (
        <p className="muted small">
          No tolerance tests yet. One is created above, and it carries its fast and its challenge
          dose with it.
        </p>
      ) : (
        <div className="scroll-x">
          <table className="series-table">
            <thead>
              <tr>
                <th>Test</th><th>Date</th><th>Fast</th><th>Challenge</th><th>Readings</th><th />
              </tr>
            </thead>
            <tbody>
              {sessions.map((session) => (
                <tr key={session.id}>
                  <th scope="row">{session.kind_label}{session.label && ` · ${session.label}`}</th>
                  <td>{session.performed_on}</td>
                  <td>{session.fast_hours === null ? '—' : `${session.fast_hours} h`}</td>
                  <td>
                    {session.challenge_dose === null ? '—'
                      : `${session.challenge_dose} ${session.challenge_units} ${session.route}`}
                  </td>
                  <td>{session.readings}</td>
                  <td className="row-actions">
                    <Link to={`/studies/${study.id}/record?measure=glucose&session=${session.id}`}>
                      Print sheet
                    </Link>
                    {canWrite && session.readings === 0 && (
                      <button type="button" className="link"
                              onClick={() => removeSession(session)}>Remove</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h3>What has been collected</h3>
      {rows.length === 0 ? (
        <p className="muted small">Nothing recorded on this study yet.</p>
      ) : (
        <ul className="collected-list">
          {rows.map((row) => (
            <CollectedTable key={row.key} study={study} labId={labId} held={row.held}
                            session={row.session} version={version} />
          ))}
        </ul>
      )}
    </section>
  )
}

/** One measure's readings, animal by animal. Fetched when it is opened, not before. */
function CollectedTable({ study, labId, held, session, version }: {
  study: Experiment
  labId: number
  held: Held
  session: AssaySession | null
  version: number
}) {
  const [open, setOpen] = useState(false)
  const [series, setSeries] = useState<Series | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try {
      setSeries(await api<Series>(withParams(`/api/experiments/${study.id}/series/`, {
        lab: labId, measure: held.measure, session: session?.id,
      })))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load those readings.')
    }
  }, [study.id, labId, held.measure, session?.id])

  useEffect(() => { if (open) void load() }, [open, load, version])

  const columns = series ? xPositions(series) : []
  const rows = series
    ? series.groups.flatMap((group, gi) => {
        const byAnimal = new Map<string, Map<string, number>>()
        for (const animal of group.animals) {
          const cells = byAnimal.get(animal.uid) ?? new Map<string, number>()
          cells.set(String(animal.x), animal.value)
          byAnimal.set(animal.uid, cells)
        }
        return [...byAnimal.entries()].map(([uid, cells]) => ({
          uid, cells, group: group.label, colour: colourFor(gi),
        }))
      })
    : []

  function download() {
    if (!series) return
    const head = ['animal', 'group',
                  ...columns.map((c) => (series.shape === 'endpoint' ? 'value' : String(c.x)))]
    const body = rows.map((row) => [
      row.uid, row.group,
      ...columns.map((c) => {
        const value = row.cells.get(String(c.x))
        return value === undefined ? '' : String(value)
      }),
    ])
    const csv = [head, ...body].map((line) => line.join(',')).join('\n')
    const blob = new Blob([`${csv}\n`], { type: 'text/csv' })
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = `${study.code}-${held.measure}${session ? `-${session.performed_on}` : ''}.csv`
    link.click()
    URL.revokeObjectURL(link.href)
  }

  const heading = session
    ? `${held.label} · ${session.kind_label} ${session.performed_on}`
    : held.label

  return (
    <li className="collected-item">
      <button type="button" className="collected-head" aria-expanded={open}
              onClick={() => setOpen((was) => !was)}>
        <span className="disclosure" aria-hidden="true">{open ? '▾' : '▸'}</span>
        <strong>{heading}</strong>
        <span className="muted small">
          {held.units} · {held.shape === 'curve' ? 'time course'
                          : held.shape === 'longitudinal' ? 'day by day' : 'one per animal'}
        </span>
      </button>

      {open && (
        error ? <p className="error">{error}</p>
        : !series ? <p className="muted small">Loading…</p>
        : rows.length === 0 ? <p className="muted small">No readings here.</p>
        : (
          <>
            <div className="scroll-x">
              <table className="series-table">
                <thead>
                  <tr>
                    <th>Animal</th>
                    <th>Group</th>
                    {columns.map((c) => (
                      <th key={String(c.x)}>
                        {series.shape === 'curve' ? `${c.label} min`
                         : series.shape === 'longitudinal' ? shortDate(String(c.x))
                         : held.units || 'value'}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={`${row.group}-${row.uid}`}>
                      <th scope="row">{row.uid}</th>
                      <td>
                        <span className="swatch" style={{ background: row.colour }} />
                        {row.group}
                      </td>
                      {columns.map((c) => {
                        const value = row.cells.get(String(c.x))
                        return (
                          <td key={String(c.x)}>
                            {value === undefined ? '—' : pretty(value)}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="actions">
              <button type="button" className="quiet" onClick={download}>Download as CSV</button>
              <Link className="button-link"
                    to={`/studies/${study.id}/record?measure=${held.measure}${
                      session ? `&session=${session.id}` : ''}`}>
                Print a blank sheet
              </Link>
            </div>
            <p className="muted small">
              Only animals still on the study are counted in the charts above. A reading from an
              excluded animal stays in the record and leaves the figure — which is the behaviour
              a reviewer will ask about, so it is worth knowing it is deliberate.
            </p>
          </>
        )
      )}
    </li>
  )
}
