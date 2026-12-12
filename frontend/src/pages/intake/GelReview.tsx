// The bands the reader could see, lane by lane, next to the call you make from them.
// The value column starts empty on purpose: reading a picture is not calling a genotype.

import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, ApiError, type GelProposal, type GelRow, type Reading } from '../../api'
import { useSession } from '../../session'
import { Applied } from './GenotypeReview'

export default function GelReview({ reading, onDone }: { reading: Reading; onDone: () => void }) {
  const { lab } = useSession()
  const queryClient = useQueryClient()
  const proposal = reading.proposal as GelProposal
  const [rows, setRows] = useState<GelRow[]>(proposal.rows)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState<Reading['result'] | null>(null)

  const ticked = rows.filter((r) => r.include && r.mouse && r.locus && r.value.trim())
  const edit = (index: number, change: Partial<GelRow>) =>
    setRows(rows.map((row, i) => (i === index ? { ...row, ...change } : row)))

  async function apply() {
    setBusy(true)
    setError('')
    try {
      const body = { rows: ticked.map((r) => ({ mouse: r.mouse, locus: r.locus,
                                                value: r.value.trim(), animal: r.label,
                                                method: 'PCR' })) }
      const response = await api<{ result: Reading['result'] }>(
        `/api/readings/${reading.id}/apply/?lab=${lab?.id}`, { method: 'POST', body })
      setDone(response.result)
      queryClient.invalidateQueries({ queryKey: ['mice'] })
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
        <h1>What the gel shows</h1>
        <span className="muted">{reading.filename}</span>
      </div>
      <p className="card muted">
        {proposal.overall}
        {proposal.ladder_lane > 0 && ` Ladder read in lane ${proposal.ladder_lane}.`}
      </p>
      <p className="muted">
        These are the bands the reader could see. Which band means which allele is your call —
        type the genotype for the lanes you are sure of and leave the rest.
      </p>
      {proposal.unreadable.length > 0 && (
        <ul className="warn-list">{proposal.unreadable.map((p) => <li key={p}>{p}</li>)}</ul>
      )}

      <table className="read-table">
        <thead>
          <tr>
            <th scope="col"><span className="visually-hidden">Record this</span></th>
            <th scope="col">Lane</th>
            <th scope="col">Sample</th>
            <th scope="col">Bands seen</th>
            <th scope="col">Your call{proposal.locus_symbol && ` at ${proposal.locus_symbol}`}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={row.lane} className={row.problems.length ? 'has-problem' : ''}>
              <td>
                <input type="checkbox" checked={row.include}
                       disabled={!row.mouse || !row.locus}
                       aria-label={`Record lane ${row.lane}`}
                       onChange={(e) => edit(index, { include: e.target.checked })} />
              </td>
              <th scope="row">
                {row.lane}
                <div className="muted small">{row.role.replace('_', ' ')}</div>
              </th>
              <td>
                {row.mouse_uid ?? <span className={row.label ? 'warn' : 'muted'}>{row.label || '—'}</span>}
              </td>
              <td>
                {row.bands.length === 0
                  ? <span className="muted">no bands</span>
                  : <ul className="plain small">
                      {row.bands.map((band, i) => (
                        <li key={i}>
                          {band.size_bp ? `${band.size_bp} bp` : band.position} · {band.intensity}
                        </li>
                      ))}
                    </ul>}
                <div className="muted small">read with {row.confidence} confidence</div>
                {row.problems.map((p) => <div key={p} className="warn small">{p}</div>)}
              </td>
              <td>
                <input value={row.value} disabled={!row.mouse || !row.locus}
                       aria-label={`Genotype for lane ${row.lane}`} placeholder="e.g. fl/+"
                       onChange={(e) => edit(index, { value: e.target.value, include: true })} />
                {row.alleles.length > 0 && (
                  <div className="muted small">{row.alleles.join(', ')}</div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {error && <p className="error" role="alert">{error}</p>}
      <div className="row sticky-actions">
        <button type="button" onClick={apply} disabled={busy || ticked.length === 0}>
          {busy ? 'Recording…' : `Record ${ticked.length} call${ticked.length === 1 ? '' : 's'}`}
        </button>
        <button type="button" className="secondary" onClick={onDone}>Leave it for now</button>
      </div>
    </section>
  )
}
