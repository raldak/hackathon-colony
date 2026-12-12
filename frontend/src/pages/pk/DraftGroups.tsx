// The dose-group draft, and the one place it can become real.
//
// Saving is deliberate: pick a study, tick the box that says you have checked it against your
// protocol, then save. Until then this is a proposal and nothing exists in the database.

import { useEffect, useState } from 'react'
import { api, ApiError, withParams, type DoseDraft, type Experiment, type Page } from '../../api'
import { Cite } from './Answer'

export default function DraftGroups({ draft, labId }: { draft: DoseDraft; labId: number }) {
  const [studies, setStudies] = useState<Experiment[]>([])
  const [studyId, setStudyId] = useState('')
  const [checked, setChecked] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(0)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!labId) return
    api<Page<Experiment>>(withParams('/api/experiments/', { lab: labId, status: 'planned' }))
      .then((page) => setStudies(page.results))
      .catch(() => setStudies([]))
  }, [labId])

  async function save() {
    if (!studyId || !checked) return
    setSaving(true)
    setError('')
    try {
      let written = 0
      for (const [index, group] of draft.groups.entries()) {
        await api('/api/groups/', {
          method: 'POST',
          body: {
            experiment: Number(studyId), name: group.name, is_control: group.is_control,
            treatment: group.treatment, dose: group.dose, dose_units: group.dose_units,
            route: group.route_code, vehicle: group.vehicle, schedule: group.schedule,
            position: index,
          },
        })
        written += 1
      }
      setSaved(written)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'The groups could not be saved.')
    } finally {
      setSaving(false)
    }
  }

  if (draft.groups.length === 0) {
    return (
      <div className="draft">
        <h2>Dose groups</h2>
        {draft.warnings.map((warning) => <p key={warning} className="warn">{warning}</p>)}
      </div>
    )
  }

  return (
    <div className="draft">
      <h2>Draft dose groups <span className="badge">proposal</span></h2>
      <p className="muted">
        Built from the cited mouse doses above, by {draft.route} only. Nothing is saved until you
        confirm it.
      </p>

      <table className="sample-table">
        <thead>
          <tr><th>Group</th><th>Dose</th><th>Route</th><th>Vehicle</th><th>From</th></tr>
        </thead>
        <tbody>
          {draft.groups.map((group) => (
            <tr key={group.name}>
              <td><strong>{group.name}</strong>{group.is_control && <span className="badge">control</span>}</td>
              <td>{group.dose === null ? '—' : `${group.dose} ${group.dose_units}`}</td>
              <td>{group.route}</td>
              <td className="muted">{group.vehicle || <em>you choose</em>}</td>
              <td>{group.citations.map((id) => <Cite key={id} id={id} />)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {draft.basis.length > 0 && (
        <>
          <h3>Where these numbers came from</h3>
          <ul className="plain">
            {draft.basis.map((row, index) => (
              <li key={index}>
                <strong>{row.statement}</strong>
                <div className="muted small">
                  {[row.strain, row.purpose].filter(Boolean).join(' · ')}
                </div>
                {row.tolerability && <div className="muted small">Tolerability: {row.tolerability}</div>}
                <div>{row.citations.map((id) => <Cite key={id} id={id} />)}</div>
              </li>
            ))}
          </ul>
        </>
      )}

      {draft.warnings.map((warning) => <p key={warning} className="warn">{warning}</p>)}

      <h3>Before you use this</h3>
      <ul className="plain checks">
        {draft.confirm_before_use.map((line) => <li key={line}>{line}</li>)}
      </ul>

      {saved > 0 ? (
        <p className="ok">
          Saved {saved} group{saved === 1 ? '' : 's'} to the study. Open it under Studies to set
          target n, timepoints and the cohort.
        </p>
      ) : (
        <div className="confirm">
          <label>
            Add to study{' '}
            <select value={studyId} onChange={(event) => setStudyId(event.target.value)}>
              <option value="">choose a planned study…</option>
              {studies.map((study) => (
                <option key={study.id} value={study.id}>{study.code} — {study.title}</option>
              ))}
            </select>
          </label>
          <label className="inline-check">
            <input type="checkbox" checked={checked}
                   onChange={(event) => setChecked(event.target.checked)} />
            I have checked these doses, routes and volumes against our approved protocol.
          </label>
          <button type="button" disabled={!studyId || !checked || saving} onClick={save}>
            {saving ? 'Saving…' : 'Save these groups'}
          </button>
          {studies.length === 0 && (
            <p className="muted small">
              No planned study to add them to yet. Create one under Studies first.
            </p>
          )}
          {error && <p className="error">{error}</p>}
        </div>
      )}
    </div>
  )
}
