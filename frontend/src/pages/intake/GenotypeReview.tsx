// What the file said, lined up against the colony, with the call still yours to make.
// Rows with a problem start unticked; the value in each box is what gets recorded, not the guess.

import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, ApiError, type GenotypeProposal, type GenotypeRow, type Reading } from '../../api'
import { useSession } from '../../session'

export default function GenotypeReview({ reading, onDone }: {
  reading: Reading
  onDone: () => void
}) {
  const { lab } = useSession()
  const queryClient = useQueryClient()
  const proposal = reading.proposal as GenotypeProposal
  const [rows, setRows] = useState<GenotypeRow[]>(proposal.rows)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState<Reading['result'] | null>(null)

  const ticked = rows.filter((r) => r.include && r.mouse && r.locus && r.value.trim())
  const edit = (index: number, change: Partial<GenotypeRow>) =>
    setRows(rows.map((row, i) => (i === index ? { ...row, ...change } : row)))

  async function apply() {
    setBusy(true)
    setError('')
    try {
      const body = { rows: ticked.map((r) => ({ mouse: r.mouse, locus: r.locus, value: r.value.trim(),
                                                animal: r.animal, date: r.date, method: 'reported' })) }
      const response = await api<{ result: Reading['result'] }>(
        `/api/readings/${reading.id}/apply/?lab=${lab?.id}`, { method: 'POST', body })
      setDone(response.result)
      for (const key of ['mice', 'cage', 'cages', 'tasks']) {
        queryClient.invalidateQueries({ queryKey: [key] })
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'That could not be applied.')
    } finally {
      setBusy(false)
    }
  }

  if (done) return <Applied result={done} onDone={onDone} />

  return (
    <section className="stack">
      <div className="page-head">
        <h1>What the file says</h1>
        <span className="muted">{reading.filename}</span>
      </div>
      <p className="muted">
        {proposal.rows.length} results from {proposal.assays.length} assay
        {proposal.assays.length === 1 ? '' : 's'}, animals read from “{proposal.animal_column}”.
        Check each one. Only ticked rows are recorded, with whatever is in the box.
      </p>
      {proposal.problems.length > 0 && (
        <ul className="warn-list">{proposal.problems.map((p) => <li key={p}>{p}</li>)}</ul>
      )}

      <table className="read-table">
        <thead>
          <tr>
            <th scope="col"><span className="visually-hidden">Record this</span></th>
            <th scope="col">Animal</th>
            <th scope="col">Assay</th>
            <th scope="col">The file said</th>
            <th scope="col">Record as</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={`${row.row}-${row.assay}`} className={row.problems.length ? 'has-problem' : ''}>
              <td>
                <input type="checkbox" checked={row.include}
                       disabled={!row.mouse || !row.locus}
                       aria-label={`Record ${row.animal} at ${row.assay}`}
                       onChange={(e) => edit(index, { include: e.target.checked })} />
              </td>
              <th scope="row">
                {row.mouse_uid ?? <span className="warn">{row.animal}</span>}
                <div className="muted small">row {row.row}</div>
              </th>
              <td>
                {row.locus_symbol ?? <span className="warn">{row.assay}</span>}
                {row.alleles.length > 0 && (
                  <div className="muted small">{row.alleles.join(', ')}</div>
                )}
              </td>
              <td>
                <strong>{row.reported || '—'}</strong>
                {row.meaning && <div className="muted small">{row.meaning}</div>}
              </td>
              <td>
                <input value={row.value} disabled={!row.mouse || !row.locus}
                       aria-label={`Genotype for ${row.animal} at ${row.assay}`}
                       placeholder="e.g. fl/+"
                       onChange={(e) => edit(index, { value: e.target.value, include: true })} />
                {row.why && !row.value && <div className="muted small">{row.why}</div>}
                {row.existing && (
                  <div className="muted small">already on file: {row.existing.value}</div>
                )}
                {row.problems.map((p) => <div key={p} className="warn small">{p}</div>)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {error && <p className="error" role="alert">{error}</p>}
      <div className="row sticky-actions">
        <button type="button" onClick={apply} disabled={busy || ticked.length === 0}>
          {busy ? 'Recording…' : `Record ${ticked.length} result${ticked.length === 1 ? '' : 's'}`}
        </button>
        <button type="button" className="secondary" onClick={onDone}>Leave it for now</button>
      </div>
    </section>
  )
}

export function Applied({ result, onDone }: { result: Reading['result']; onDone: () => void }) {
  const recorded = result.recorded ?? result.moved ?? []
  const skipped = result.skipped ?? []
  return (
    <section className="stack narrow-page">
      <h1>Done</h1>
      <p>{recorded.length} recorded{skipped.length > 0 && `, ${skipped.length} left out`}.</p>
      {recorded.length > 0 && (
        <ul className="plain">
          {recorded.map((row, i) => (
            <li key={i}>
              <strong>{row.animal}</strong>
              {row.locus ? ` — ${row.locus}: ${row.value}` : ` → ${row.to}`}
            </li>
          ))}
        </ul>
      )}
      {skipped.length > 0 && (
        <>
          <h2>Left out</h2>
          <ul className="warn-list">
            {skipped.map((row, i) => <li key={i}><strong>{row.animal}</strong> — {row.why}</li>)}
          </ul>
        </>
      )}
      <div className="row"><button type="button" onClick={onDone}>Back</button></div>
    </section>
  )
}
