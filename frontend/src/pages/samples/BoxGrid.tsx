// Look inside a box: what is in each square, without moving anything.

import { useEffect, useState } from 'react'
import { api, withParams, type Box, type Square } from '../../api'
import { useSession } from '../../session'

export default function BoxGrid({ box, onClose }: { box: Box; onClose: () => void }) {
  const { lab } = useSession()
  const [squares, setSquares] = useState<Square[]>([])
  const [picked, setPicked] = useState<Square | null>(null)
  const species = new Set(squares.map((s) => s.species).filter((s): s is string => !!s))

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
        {species.size > 1 && (
          <p className="muted small">
            This box holds {[...species].join(' and ')} samples. That is allowed: the box is the
            place, the workspace is whose sample it is.
          </p>
        )}

        <div className="box-grid" style={{ gridTemplateColumns: `repeat(${box.columns}, 1fr)` }}>
          {squares.map((square) => (
            <button
              key={square.position}
              type="button"
              className={`square ${square.sample !== null ? 'taken' : ''}`}
              // A shared box holds more than one species, so a full square is tinted with the
              // species colour of the workspace the tube came from.
              style={square.species_colour ? { borderColor: square.species_colour } : undefined}
              onClick={() => setPicked(square.sample !== null ? square : null)}
              title={square.sample !== null
                ? `${square.uid} — ${square.tissue} from ${square.mouse_uid} (${square.species})`
                : `${square.position} is free`}
            >
              {square.position}
            </button>
          ))}
        </div>

        {picked && (
          <p className="picked-square">
            <strong>{picked.position}</strong> — {picked.uid}: {picked.tissue} from {picked.mouse_uid}
            {picked.species && (
              <span className="tag" style={{ borderColor: picked.species_colour ?? undefined }}>
                {picked.species} · {picked.workspace}
              </span>
            )}
          </p>
        )}

        <div className="dialog-actions">
          <button type="button" onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  )
}
