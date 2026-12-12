// Studies in this lab, newest first, with a short form to start a new one.

import { useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, withParams, type Experiment, type Page } from '../../api'
import { useSession } from '../../session'

const STATUS_LABEL: Record<Experiment['status'], string> = {
  draft: 'Draft',
  running: 'Running',
  complete: 'Complete',
  abandoned: 'Abandoned',
}

export default function ExperimentList() {
  const { lab } = useSession()
  const [experiments, setExperiments] = useState<Experiment[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [code, setCode] = useState('')
  const [title, setTitle] = useState('')
  const [saving, setSaving] = useState(false)

  async function load() {
    if (!lab) return
    try {
      const page = await api<Page<Experiment>>(withParams('/api/experiments/', { lab: lab.id }))
      setExperiments(page.results)
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load studies.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lab?.id])

  async function create(event: FormEvent) {
    event.preventDefault()
    if (!code.trim() || !title.trim() || saving || !lab) return
    setSaving(true)
    setError('')
    try {
      // The lab goes with the request: an account in more than one lab can't be guessed at.
      await api<Experiment>('/api/experiments/', {
        method: 'POST',
        body: { lab: lab.id, code: code.trim(), title: title.trim() },
      })
      setCode('')
      setTitle('')
      await load()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not create the study.')
    } finally {
      setSaving(false)
    }
  }

  if (loading) return <p className="center muted">Loading…</p>

  return (
    <section>
      <h1>Studies <span className="muted">{lab?.name}</span></h1>
      {error && <p className="error" role="alert">{error}</p>}

      <form onSubmit={create} className="new-study">
        <div className="ask-row">
          <input value={code} onChange={(e) => setCode(e.target.value)}
                 placeholder="Code, e.g. PK-2026-03" maxLength={30} aria-label="Study code" />
          <input value={title} onChange={(e) => setTitle(e.target.value)}
                 placeholder="Title" maxLength={200} aria-label="Study title" />
          <button type="submit" disabled={saving || !code.trim() || !title.trim()}>
            {saving ? 'Creating…' : 'New study'}
          </button>
        </div>
      </form>

      {experiments.length === 0 ? (
        <p className="muted">No studies yet. Create one above, then build its cohort.</p>
      ) : (
        <ul className="study-list">
          {experiments.map((experiment) => (
            <li key={experiment.id}>
              <Link to={`/studies/${experiment.id}`}>
                <strong>{experiment.code}</strong> {experiment.title}
              </Link>
              <div className="muted small">
                <span className={`chip status-${experiment.status}`}>
                  {STATUS_LABEL[experiment.status]}
                </span>
                {' '}{experiment.groups.length} group{experiment.groups.length === 1 ? '' : 's'}
                {' · '}{experiment.on_study} on study
                {experiment.starts_on && ` · from ${experiment.starts_on}`}
                {experiment.blinded && ' · blinded'}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
