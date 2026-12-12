// A printable list of animals: who is in the colony, with room to write beside each one.
//
// The study sheet's sibling. This one is for the work that is not a study — a weighing round, a
// health check, tail snips, a cull list, a cage-change day. Filter to a cage or a strain, print,
// take it to the rack.
//
// Same rule as the bench sheet: printed is what the app knows, blank is what the room knows. The
// blank columns are deliberately generic ("Weight (g)", "Observation") because what a person is
// walking the rack for changes every week, and a column headed for one job is dead weight on the
// other six.

import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, ApiError, withParams, type Mouse, type Page } from '../../api'
import { useSession } from '../../session'
import { ageLabel } from '../CagePage'

const SPARE_ROWS = 2

export default function ColonySheet() {
  const { lab } = useSession()
  const [mice, setMice] = useState<Mouse[]>([])
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [cage, setCage] = useState('')
  const [sex, setSex] = useState<'all' | 'M' | 'F'>('all')
  const [purpose, setPurpose] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    try {
      // Living animals only. A printed list is for work in front of you, and a sheet padded with
      // animals that are gone wastes the reader's attention at a rack.
      const body = await api<Page<Mouse>>(withParams('/api/mice/', {
        lab: lab?.id, status: 'alive', page_size: 500,
      }))
      setMice(body.results)
      setError('')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not load the animals.')
    } finally {
      setLoading(false)
    }
  }, [lab?.id])

  useEffect(() => { void load() }, [load])

  const rows = mice.filter((m) => {
    if (sex !== 'all' && m.sex !== sex) return false
    if (cage.trim() && (m.cage_barcode || '').toLowerCase() !== cage.trim().toLowerCase()) {
      return false
    }
    return true
  })

  const today = new Date().toLocaleDateString(undefined,
    { weekday: 'long', year: 'numeric', month: 'long', day: 'numeric' })
  const cages = [...new Set(mice.map((m) => m.cage_barcode).filter(Boolean))].sort()

  return (
    <section className="sheet-page">
      <div className="sheet-controls no-print">
        <Link to="/cages" className="back">← Back to cages</Link>
        <label>
          Cage
          <select value={cage} onChange={(e) => setCage(e.target.value)}>
            <option value="">Every cage</option>
            {cages.map((c) => <option key={c} value={c as string}>{c}</option>)}
          </select>
        </label>
        <label>
          Sex
          <select value={sex} onChange={(e) => setSex(e.target.value as 'all' | 'M' | 'F')}>
            <option value="all">All</option>
            <option value="M">Males</option>
            <option value="F">Females</option>
          </select>
        </label>
        <label>
          What is this sheet for
          <input value={purpose} onChange={(e) => setPurpose(e.target.value)}
                 placeholder="e.g. weekly weights, tail snips" />
        </label>
        <button type="button" onClick={() => window.print()} disabled={rows.length === 0}>
          Print this list
        </button>
      </div>

      {error && <p className="error" role="alert">{error}</p>}
      {loading && <p className="center muted">Loading…</p>}

      <article className="bench-sheet">
        <header>
          <div>
            <h1>{purpose.trim() || 'Animal list'}</h1>
            <p className="sheet-title">
              {cage ? `Cage ${cage}` : 'Whole workspace'}
              {sex !== 'all' && ` · ${sex === 'M' ? 'males' : 'females'}`}
            </p>
          </div>
          <dl className="sheet-meta">
            <div><dt>Date</dt><dd>{today}</dd></div>
            <div><dt>Workspace</dt><dd>{lab?.name}</dd></div>
            <div><dt>Animals</dt><dd>{rows.length}</dd></div>
          </dl>
        </header>

        <div className="sheet-signoff">
          <span>Done by <u>&nbsp;</u></span>
          <span>Room <u>&nbsp;</u></span>
          <span>Time <u>&nbsp;</u></span>
        </div>

        <table className="sheet-animals">
          <thead>
            <tr>
              <th className="n">#</th>
              <th>Animal ID</th>
              <th>Ear tag</th>
              <th>Sex</th>
              <th>Age</th>
              <th>Line</th>
              <th>Cage</th>
              <th className="blank">Weight (g)</th>
              <th className="blank">Init.</th>
              <th className="blank wide">Observation</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((mouse, index) => (
              <tr key={mouse.id}>
                <td className="n">{index + 1}</td>
                <td><strong>{mouse.uid}</strong></td>
                <td>{mouse.ear_tag || '—'}</td>
                <td>{mouse.sex}</td>
                <td>{mouse.age_days === null ? '—' : ageLabel(mouse.age_days)}</td>
                <td>{mouse.strain_name || '—'}</td>
                <td>{mouse.cage_barcode || '—'}</td>
                <td className="blank" /><td className="blank" /><td className="blank wide" />
              </tr>
            ))}
            {rows.length > 0 && Array.from({ length: SPARE_ROWS }, (_, i) => (
              <tr key={`spare-${i}`} className="spare">
                <td className="n">{rows.length + i + 1}</td>
                <td className="blank" /><td className="blank" /><td className="blank" />
                <td className="blank" /><td className="blank" /><td className="blank" />
                <td className="blank" /><td className="blank" /><td className="blank wide" />
              </tr>
            ))}
          </tbody>
        </table>

        {rows.length === 0 && !loading && (
          <p className="muted">Nothing matches those filters.</p>
        )}

        <h2>Notes</h2>
        <div className="sheet-notes" />

        <footer className="sheet-footer">
          <span>{lab?.name} · printed {new Date().toLocaleString()}</span>
          <span>Anything written here still has to be entered in the app.</span>
        </footer>
      </article>
    </section>
  )
}
