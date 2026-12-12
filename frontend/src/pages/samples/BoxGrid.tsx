// Look inside a box: what is in each square, without moving anything.

import { useEffect, useState } from 'react'
import { api, withParams, type Box, type Square } from '../../api'
import { useSession } from '../../session'

export default function BoxGrid({ box, onClose }: { box: Box; onClose: () => void }) {
  const { lab } = useSession()
  const [squares, setSquares] = useState<Square[]>([])
  const [picked, setPicked] = useState<Square | null>(null)

  useEffect(() => {
    let cancelled = false
    async function load() {
      if (!lab) return
      const body = await api<{ squares: Square[] }>(
        withParams(`/api/boxes/${box.id}/contents/`, { lab: lab.id }))
      if (!cancelled) setSquares(body.squares)
    }
    void load()
    return () => { cancelled = true }
  }, [box.id, lab])

  return (
    <div className="overlay" role="dialog" aria-label={`Contents of ${box.name}`}>
      <div className="dialog">
        <h2>{box.name}</h2>
        <p className="muted small">
          {box.freezer_name} / {box.rack_name} · {box.used} of {box.capacity} squares used
        </p>

        <div className="box-grid" style={{ gridTemplateColumns: `repeat(${box.columns}, 1fr)` }}>
          {squares.map((square) => (
            <button
              key={square.position}
              type="button"
              className={`square ${square.sample !== null ? 'taken' : ''}`}
              onClick={() => setPicked(square.sample !== null ? square : null)}
              title={square.sample !== null
                ? `${square.uid} — ${square.tissue} from ${square.mouse_uid}`
                : `${square.position} is free`}
            >
              {square.position}
            </button>
          ))}
        </div>

        {picked && (
          <p className="picked-square">
            <strong>{picked.position}</strong> — {picked.uid}: {picked.tissue} from {picked.mouse_uid}
          </p>
        )}

        <div className="dialog-actions">
          <button type="button" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  )
}
