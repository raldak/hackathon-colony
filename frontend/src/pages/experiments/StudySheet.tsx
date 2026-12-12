// The sheet somebody carries into the procedure room.
//
// Everything the app already knows is printed. Everything the app cannot know — the weight on the
// day, the volume actually drawn, the clock time, who did it, what went oddly — is a ruled blank
// box. That is the whole design: the printed half saves transcription, the blank half is why the
// sheet exists at all.
//
// It prints from the browser. No PDF library, no server render: a print stylesheet on a plain
// table survives a lab printer better than anything generated, and "Print" in the browser is one
// click rather than a download, an open, and a second print dialog.
//
// Deliberately not a form. Nothing typed on paper comes back into the app here. Writing on the
// sheet in the room and entering doses in the app afterwards are two steps on purpose, because
// the app's dose records carry timestamps and an actor and a sheet does not.

import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, ApiError, withParams, type Assignment, type Experiment, type Page } from '../../api'
import { useSession } from '../../session'

// How many blank rows to leave after the animals, for anything taken that day that was not planned.
const SPARE_ROWS = 3

export default function StudySheet() {
  const { id } = useParams()
  const { lab } = useSession()
  const [study, setStudy] = useState<Experiment | null>(null)
  const [animals, setAnimals] = useState<Assignment[]>([])
  const [error, setError] = useState('')
  const [groupFilter, setGroupFilter] = useState<number | 'all'>('all')

  const load = useCallback(async () => {
    if (!id) return
    try {
      const [experiment, assignments] = await Promise.all([
        api<Experiment>(`/api/experiments/${id}/`),
        api<Page<Assignment>>(withParams('/api/assignments/', { experiment: id, lab: lab?.id })),
      ])
      setStudy(experiment)
      setAnimals(assignments.results.filter((a) => a.status === 'assigned'))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load the study.')
    }
  }, [id, lab?.id])

  useEffect(() => { void load() }, [load])

  if (error) return <p className="error" role="alert">{error}</p>
  if (!study) return <p className="center muted">Loading…</p>

  const rows = groupFilter === 'all' ? animals : animals.filter((a) => a.group === groupFilter)
  const today = new Date().toLocaleDateString(undefined,
    { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' })

  return (
    <section className="sheet-page">
      <div className="sheet-controls no-print">
        <Link to={`/studies/${study.id}`} className="back">← Back to the study</Link>
        <label>
          Group
          <select value={groupFilter}
                  onChange={(e) => setGroupFilter(
                    e.target.value === 'all' ? 'all' : Number(e.target.value))}>
            <option value="all">All groups</option>
            {study.groups.map((g) => (
              <option key={g.id} value={g.id}>{g.label}</option>
            ))}
          </select>
        </label>
        <button type="button" onClick={() => window.print()}>Print this sheet</button>
        <p className="muted small">
          {study.blinded
            ? 'This study is blinded, so the sheet prints group codes and no treatments.'
            : 'Prints on one page per ~16 animals. Check your printer is set to portrait.'}
        </p>
      </div>

      <article className="bench-sheet">
        <header>
          <div>
            <h1>{study.code}</h1>
            <p className="sheet-title">{study.title}</p>
          </div>
          <dl className="sheet-meta">
            <div><dt>Date</dt><dd>{today}</dd></div>
            <div><dt>Protocol</dt><dd>{study.protocol_number || '—'}</dd></div>
            <div><dt>Workspace</dt><dd>{study.lab_name}</dd></div>
            {study.lead_name && <div><dt>Lead</dt><dd>{study.lead_name}</dd></div>}
            {study.compound && !study.blinded
              && <div><dt>Test article</dt><dd>{study.compound}</dd></div>}
          </dl>
        </header>

        <div className="sheet-signoff">
          <span>Run by <u>&nbsp;</u></span>
          <span>Room <u>&nbsp;</u></span>
          <span>Start time <u>&nbsp;</u></span>
          <span>End time <u>&nbsp;</u></span>
        </div>

        <h2>Groups</h2>
        <table className="sheet-groups">
          <thead>
            <tr>
              <th>Group</th>
              {!study.blinded && <><th>Treatment</th><th>Dose</th><th>Route</th><th>Vehicle</th></>}
              <th>Schedule</th>
              <th>n</th>
            </tr>
          </thead>
          <tbody>
            {study.groups.map((g) => (
              <tr key={g.id}>
                <td><strong>{study.blinded ? g.code || g.label : g.label}</strong></td>
                {!study.blinded && (
                  <>
                    <td>{g.treatment || '—'}</td>
                    <td>{g.dose === null ? '—' : `${g.dose} ${g.dose_units}`}</td>
                    <td>{g.route === 'none' ? '—' : g.route}</td>
                    <td>{g.vehicle || '—'}</td>
                  </>
                )}
                <td>{g.schedule || '—'}</td>
                <td>{g.assigned}</td>
              </tr>
            ))}
          </tbody>
        </table>

        {study.timepoints.length > 0 && (
          <p className="sheet-timepoints">
            <strong>Timepoints:</strong>{' '}
            {study.timepoints.map((t) => `${t.label}${t.terminal ? ' (terminal)' : ''}`).join(' · ')}
          </p>
        )}

        <h2>Animals ({rows.length})</h2>
        <table className="sheet-animals">
          <thead>
            <tr>
              <th className="n">#</th>
              <th>Animal ID</th>
              <th>Group</th>
              <th>Sex</th>
              <th>Cage</th>
              <th className="blank">Weight (g)</th>
              <th className="blank">Dose vol. (mL)</th>
              <th className="blank">Time dosed</th>
              <th className="blank">Time collected</th>
              <th className="blank">Init.</th>
              <th className="blank wide">Observations</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((a, index) => (
              <tr key={a.id}>
                <td className="n">{index + 1}</td>
                <td>
                  <strong>{a.mouse_uid}</strong>
                  {a.animal_label && <div className="sub">{a.animal_label}</div>}
                </td>
                <td>{study.blinded
                  ? study.groups.find((g) => g.id === a.group)?.code || a.group_label
                  : a.group_label}</td>
                <td>{a.sex}</td>
                <td>{a.cage_barcode || '—'}</td>
                <td className="blank" /><td className="blank" /><td className="blank" />
                <td className="blank" /><td className="blank" /><td className="blank wide" />
              </tr>
            ))}
            {Array.from({ length: SPARE_ROWS }, (_, i) => (
              <tr key={`spare-${i}`} className="spare">
                <td className="n">{rows.length + i + 1}</td>
                <td className="blank" /><td className="blank" /><td className="blank" />
                <td className="blank" /><td className="blank" /><td className="blank" />
                <td className="blank" /><td className="blank" /><td className="blank" />
                <td className="blank wide" />
              </tr>
            ))}
          </tbody>
        </table>

        <h2>Notes from the room</h2>
        <div className="sheet-notes" />

        <footer className="sheet-footer">
          <span>{study.code} · printed {new Date().toLocaleString()}</span>
          <span>
            Anything written here still has to be entered in the app — this sheet is not the record.
          </span>
        </footer>
      </article>
    </section>
  )
}
