// Lines this lab decided it wants, and what happened to each one.
// A search result is a suggestion; this list is the record of what a person decided.

import { useState } from 'react'
import { api, ApiError, type WishListEntry } from '../../api'

const NEXT: Record<string, { to: WishListEntry['status']; label: string }[]> = {
  wanted: [{ to: 'requested', label: 'Mark requested' }, { to: 'dropped', label: 'Drop' }],
  requested: [{ to: 'arrived', label: 'Mark arrived' }, { to: 'dropped', label: 'Drop' }],
  arrived: [],
  dropped: [{ to: 'wanted', label: 'Put back on the list' }],
}

export default function WishList({ entries, canWrite, onChanged }: {
  entries: WishListEntry[]
  canWrite: boolean
  onChanged: () => void | Promise<void>
}) {
  const [error, setError] = useState('')
  const open = entries.filter((entry) => entry.status !== 'dropped')
  const dropped = entries.filter((entry) => entry.status === 'dropped')

  async function move(entry: WishListEntry, status: WishListEntry['status']) {
    try {
      await api(`/api/wish-list/${entry.id}/`, { method: 'PATCH', body: { status } })
      await onChanged()
      setError('')
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not update that entry.')
    }
  }

  return (
    <div className="wish-list">
      <h2>Wish list</h2>
      {error && <p className="error">{error}</p>}
      {entries.length === 0 ? (
        <p className="muted">Nothing saved yet. Search for a line and add it from the results.</p>
      ) : (
        <ul className="plain">
          {[...open, ...dropped].map((entry) => (
            <li key={entry.id} className={entry.status === 'dropped' ? 'dropped' : ''}>
              <strong>{entry.symbol}</strong>
              {entry.allele_name && <span> {entry.allele_name}</span>}
              <span className={`badge status-${entry.status}`}>{entry.status_label}</span>
              <div className="muted small">
                {entry.repository && (
                  entry.order_url
                    ? <a href={entry.order_url} target="_blank" rel="noreferrer">{entry.repository}</a>
                    : <span>{entry.repository}</span>
                )}
                {entry.form && <span> · {entry.form}</span>}
                {entry.added_by_name && <span> · added by {entry.added_by_name}</span>}
              </div>
              {entry.why && <div className="muted small">{entry.why}</div>}
              {canWrite && (
                <div className="row-actions">
                  {(NEXT[entry.status] ?? []).map((step) => (
                    <button key={step.to} type="button" className="quiet"
                            onClick={() => move(entry, step.to)}>
                      {step.label}
                    </button>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
