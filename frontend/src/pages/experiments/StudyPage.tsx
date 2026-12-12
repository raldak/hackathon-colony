// One study: its groups, the animals on it, and the day-to-day work — dose, see what's due,
// collect, store. Every write goes to a service endpoint; nothing is edited in place here.

import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  api, ApiError, withParams, type Assignment, type Experiment, type Page,
} from '../../api'
import { useSession } from '../../session'
import CohortBuilder from './CohortBuilder'
import GroupEditor from './GroupEditor'
import AnimalRow from './AnimalRow'
import Measurements from './Measurements'

export default function StudyPage() {
  const { id } = useParams()
  const { lab } = useSession()
  const [study, setStudy] = useState<Experiment | null>(null)
  const [animals, setAnimals] = useState<Assignment[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [building, setBuilding] = useState(false)
  const [editingDesign, setEditingDesign] = useState(false)

  const load = useCallback(async () => {
    if (!id) return
    try {
      const [experiment, assignments] = await Promise.all([
        api<Experiment>(`/api/experiments/${id}/`),
        api<Page<Assignment>>(withParams('/api/assignments/', { experiment: id, lab: lab?.id })),
      ])
      setStudy(experiment)
      setAnimals(assignments.results)
      setError('')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load the study.')
    } finally {
      setLoading(false)
    }
  }, [id, lab?.id])

  useEffect(() => {
    void load()
  }, [load])

  // Every write names its lab: an account in more than one lab can't be guessed at.
  async function act(path: string, body: Record<string, unknown> = {}) {
    setError('')
    try {
      await api(path, { method: 'POST', body: { lab: lab?.id, ...body } })
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'That did not work.')
    }
  }

  if (loading) return <p className="center muted">Loading…</p>
  if (!study) return <p className="error">{error || 'Study not found.'}</p>

  const onStudy = animals.filter((a) => a.status === 'assigned')
  const dropped = animals.filter((a) => a.status !== 'assigned')

  return (
    <section className="study">
      <h1>{study.code} <span className="muted">{study.title}</span></h1>
      {error && <p className="error" role="alert">{error}</p>}

      <StudyHeader study={study} onStart={() => act(`/api/experiments/${study.id}/start/`)}
                   onClose={() => act(`/api/experiments/${study.id}/close/`,
                                      { status: 'complete' })} />

      <h2>
        Design
        <button type="button" className="inline" onClick={() => setEditingDesign((open) => !open)}>
          {editingDesign ? 'Done' : 'Edit groups and timepoints'}
        </button>
      </h2>
      {editingDesign
        ? <GroupEditor study={study} onChanged={load} />
        : <GroupTable study={study} />}

      <h2>
        Animals on study ({onStudy.length})
        {study.status !== 'complete' && study.status !== 'abandoned' && (
          <button type="button" className="inline" onClick={() => setBuilding((open) => !open)}>
            {building ? 'Close cohort builder' : 'Build cohort'}
          </button>
        )}
      </h2>

      {building && (
        <CohortBuilder study={study} onCommitted={() => { setBuilding(false); void load() }} />
      )}

      {onStudy.length === 0 ? (
        <p className="muted">Nobody assigned yet.</p>
      ) : (
        <table className="animals">
          <thead>
            <tr><th>Animal</th><th>Group</th><th>Cage</th><th>Doses</th><th /></tr>
          </thead>
          <tbody>
            {onStudy.map((assignment) => (
              <AnimalRow key={assignment.id} assignment={assignment} study={study}
                         onChanged={load} onError={setError} />
            ))}
          </tbody>
        </table>
      )}

      <h2>Readings</h2>
      <p className="muted small">
        Weights, intake, tolerance tests and endpoint chemistry. The chart redraws as the numbers
        go in, so the study can be watched while it runs rather than read once it is over.
      </p>
      <Measurements study={study} animals={onStudy} />

      {dropped.length > 0 && <DroppedTable animals={dropped} />}
    </section>
  )
}

function StudyHeader({ study, onStart, onClose }: {
  study: Experiment
  onStart: () => void
  onClose: () => void
}) {
  return (
    <div className="study-header">
      <div>
        <span className={`chip status-${study.status}`}>{study.status}</span>
        {study.compound && <> · {study.compound}</>}
        {study.starts_on && <> · from {study.starts_on}</>}
        {study.blinded && <> · <strong>blinded</strong></>}
      </div>
      {study.randomization_seed ? (
        <p className="muted small">
          Randomized with seed <code>{study.randomization_seed}</code>
          {study.randomized_on && ` on ${new Date(study.randomized_on).toLocaleDateString()}`}.
          Keep this: it is what makes the split reproducible.
        </p>
      ) : (
        <p className="muted small">Not randomized yet.</p>
      )}
      <div className="actions">
        {study.status === 'draft' && <button type="button" onClick={onStart}>Start study</button>}
        {study.status === 'running' && (
          <button type="button" onClick={onClose}>Close study</button>
        )}
        {/* Printing is useful at every stage, including a draft somebody wants to read on paper
            before it starts, so this button is never hidden behind a status. */}
        <Link className="button-link" to={`/studies/${study.id}/sheet`}>Print bench sheet</Link>
        {/* The methods section, written from the records — including the parts the records
            cannot answer, which are listed rather than invented. */}
        <Link className="button-link" to={`/studies/${study.id}/arrive`}>Methods (ARRIVE)</Link>
      </div>
    </div>
  )
}

function GroupTable({ study }: { study: Experiment }) {
  if (study.groups.length === 0) {
    return <p className="muted">No groups yet. Add them in the admin, then build the cohort.</p>
  }
  return (
    <table className="groups">
      <thead>
        <tr><th>Group</th><th>Treatment</th><th>Dose</th><th>Route</th><th>n</th></tr>
      </thead>
      <tbody>
        {study.groups.map((group) => (
          <tr key={group.id}>
            <td>
              {group.label}
              {group.is_control && <span className="muted small"> control</span>}
            </td>
            <td>{group.treatment || <span className="muted">—</span>}</td>
            <td>{group.dose === null ? <span className="muted">—</span>
                                     : `${group.dose} ${group.dose_units}`}</td>
            <td>{group.route === 'none' ? <span className="muted">—</span> : group.route}</td>
            <td>
              {group.assigned}
              {group.target_n > 0 && <span className="muted"> / {group.target_n}</span>}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// Dropped animals stay on screen: a study has to be able to report them.
function DroppedTable({ animals }: { animals: Assignment[] }) {
  return (
    <>
      <h2>Left the study ({animals.length})</h2>
      <p className="muted small">
        Kept on purpose — exclusions and their reasons belong in the final report.
      </p>
      <table className="animals">
        <thead>
          <tr><th>Animal</th><th>Group</th><th>Status</th><th>When</th><th>Reason</th></tr>
        </thead>
        <tbody>
          {animals.map((assignment) => (
            <tr key={assignment.id}>
              <td>{assignment.mouse_uid}</td>
              <td>{assignment.group_label}</td>
              <td>{assignment.status}</td>
              <td>{assignment.ended_on}</td>
              <td>{assignment.exclusion_reason || <span className="muted">—</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}
