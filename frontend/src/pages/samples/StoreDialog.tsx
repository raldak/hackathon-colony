// Putting a sample away: pick a box, then click a free square. Showing the grid beats typing
// "B7" and finding out afterwards that B7 was taken.

import { useEffect, useState } from 'react'
import { api, ApiError, withParams, type Box, type Square, type StudySample } from '../../api'
import { useSession } from '../../session'

export default function StoreDialog({ sample, boxes, onClose, onStored, onError }: {
  sample: StudySample
  boxes: Box[]
  onClose: () => void
  onStored: () => Promise<void> | void
  onError: (message: string) => void
}) {
  const { lab } = useSession()
  const [boxId, setBoxId] = useState<number | null>(sample.box ?? boxes[0]?.id ?? null)
  const [squares, setSquares] = useState<Square[]>([])
  const [busy, setBusy] = useState(false)
  const box = boxes.find((candidate) => candidate.id === boxId)

  useEffect(() => {
    let cancelled = false
    async function load() {
      if (!boxId || !lab) return
      try {
        const body = await api<{ squares: Square[] }>(
          withParams(`/api/boxes/${boxId}/contents/`, { lab: lab.id }))
        if (!cancelled) setSquares(body.squares)
      } catch {
        if (!cancelled) setSquares([])
      }
    }
    void load()
    return () => { cancelled = true }
  }, [boxId, lab])

  async function put(position: string) {
    if (!boxId || busy) return
    setBusy(true)
    try {
      await api(`/api/samples/${sample.id}/store/`,
                { method: 'POST', body: { lab: lab?.id, box: boxId, position } })
      await onStored()
    } catch (err) {
      onError(err instanceof ApiError ? err.message : 'Could not store the sample.')
      setBusy(false)
    }
  }

  return (
    <div className="overlay" role="dialog" aria-label={`Store ${sample.uid}`}>
      <div className="dialog">
        <h2>Put {sample.uid} away</h2>
        <p className="muted small">
          {sample.tissue} from {sample.mouse_uid}
          {sample.timepoint_label && ` at ${sample.timepoint_label}`}
        </p>

        {boxes.length === 0 ? (
          <p className="muted">
            There are no boxes yet. Make one under <strong>Freezers and boxes</strong> first.
          </p>
        ) : (
          <>
            <label>Box
              <select value={boxId ?? ''} onChange={(e) => setBoxId(Number(e.target.value))}>
                {boxes.map((candidate) => (
                  <option key={candidate.id} value={candidate.id}>
                    {candidate.freezer_name} / {candidate.rack_name} / {candidate.name}
                    {' '}({candidate.used}/{candidate.capacity} used)
                  </option>
                ))}
              </select>
            </label>

            {box && (
              <Grid box={box} squares={squares} busy={busy} currentPosition={sample.position}
                    onPick={put} />
            )}
          </>
        )}

        <div className="dialog-actions">
          <button type="button" className="quiet" onClick={onClose}>Cancel</button>
        </div>
      </div>
    </div>
  )
}

function Grid({ box, squares, busy, currentPosition, onPick }: {
  box: Box
  squares: Square[]
  busy: boolean
  currentPosition: string
  onPick: (position: string) => void
}) {
  const free = squares.filter((square) => square.sample === null).length
  return (
    <>
      <p className="muted small">
        {free} free of {box.capacity}. Click a free square.
      </p>
      <div className="box-grid" style={{ gridTemplateColumns: `repeat(${box.columns}, 1fr)` }}>
        {squares.map((square) => {
          const mine = square.position === currentPosition
          const taken = square.sample !== null && !mine
          return (
            <button
              key={square.position}
              type="button"
              className={`square ${taken ? 'taken' : ''} ${mine ? 'mine' : ''}`}
              disabled={taken || busy}
              onClick={() => onPick(square.position)}
              title={taken ? `${square.uid} — ${square.tissue} from ${square.mouse_uid}`
                           : mine ? `${square.position} — where it is now`
                           : `Put it in ${square.position}`}
            >
              {square.position}
            </button>
          )
        })}
      </div>
    </>
  )
}
