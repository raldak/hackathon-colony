// Freezers, racks and boxes. Furniture: make it once, then forget about it.

import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { api, ApiError, withParams, type Box, type Freezer, type Page } from '../../api'
import { useSession } from '../../session'

export default function FreezerSetup({ boxes, onChanged, onOpenBox, onError }: {
  boxes: Box[]
  onChanged: () => Promise<void> | void
  onOpenBox: (box: Box) => void
  onError: (message: string) => void
}) {
  const { lab } = useSession()
  const [freezers, setFreezers] = useState<Freezer[]>([])
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    if (!lab) return
    try {
      const page = await api<Page<Freezer>>(withParams('/api/freezers/', { lab: lab.id }))
      setFreezers(page.results)
    } catch (err) {
      onError(err instanceof ApiError ? err.message : 'Could not load freezers.')
    }
  }, [lab, onError])

  useEffect(() => {
    void load()
  }, [load])

  async function send(path: string, method: string, body?: Record<string, unknown>) {
    setBusy(true)
    try {
      await api(path, { method, body: body && { lab: lab?.id, ...body } })
      await load()
      await onChanged()
      return true
    } catch (err) {
      onError(err instanceof ApiError ? err.message : 'That did not work.')
      return false
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="freezers">
      {freezers.length === 0 && (
        <p className="muted">
          No freezers yet. Add one, give it a rack or shelf, then put boxes in the rack.
        </p>
      )}

      {freezers.map((freezer) => (
        <FreezerCard key={freezer.id} freezer={freezer} boxes={boxes} busy={busy}
                     send={send} onOpenBox={onOpenBox} />
      ))}

      <AddFreezer busy={busy} send={send} />
    </div>
  )
}

type Send = (path: string, method: string, body?: Record<string, unknown>) => Promise<boolean>

function FreezerCard({ freezer, boxes, busy, send, onOpenBox }: {
  freezer: Freezer
  boxes: Box[]
  busy: boolean
  send: Send
  onOpenBox: (box: Box) => void
}) {
  const { lab, session } = useSession()
  const [rackName, setRackName] = useState('')
  const ours = freezer.lab === lab?.id
  const others = (session?.authenticated ? session.labs : []).filter((w) => w.id !== freezer.lab)

  return (
    <div className="freezer-card">
      <h3>
        {freezer.name}
        {freezer.temperature_c !== null && <span className="muted small"> {freezer.temperature_c}°C</span>}
        {freezer.location && <span className="muted small"> · {freezer.location}</span>}
        {!ours && <span className="tag"> shared by {freezer.owner_name}</span>}
      </h3>

      {ours && others.length > 0 && (
        <fieldset className="sharing">
          <legend className="muted small">Shared with</legend>
          {others.map((workspace) => {
            const on = freezer.shared_with.includes(workspace.id)
            return (
              <label key={workspace.id} className="check">
                <input type="checkbox" checked={on} disabled={busy}
                       onChange={() => {
                         const next = on
                           ? freezer.shared_with.filter((id) => id !== workspace.id)
                           : [...freezer.shared_with, workspace.id]
                         void send(`/api/freezers/${freezer.id}/`, 'PATCH', { shared_with: next })
                       }} />
                <span>{workspace.name} · {workspace.species_info.plural}</span>
              </label>
            )
          })}
          <p className="muted small">
            A shared freezer takes samples from any of these workspaces, in the same box if you
            like. Each tube still belongs to the workspace it came from.
          </p>
        </fieldset>
      )}

      {freezer.racks.map((rack) => (
        <RackRow key={rack.id} rack={rack} boxes={boxes.filter((b) => b.rack === rack.id)}
                 busy={busy} send={send} onOpenBox={onOpenBox} ours={ours} />
      ))}

      {ours ? (
        <form className="add-row" onSubmit={async (event: FormEvent) => {
          event.preventDefault()
          if (!rackName.trim()) return
          if (await send('/api/racks/', 'POST', { freezer: freezer.id, name: rackName.trim() })) {
            setRackName('')
          }
        }}>
          <input value={rackName} onChange={(e) => setRackName(e.target.value)}
                 placeholder="Rack or shelf name" maxLength={60} aria-label="Rack name" />
          <button type="submit" disabled={busy || !rackName.trim()}>Add rack</button>
        </form>
      ) : (
        <p className="muted small">
          {freezer.owner_name} looks after this freezer, so its racks and boxes are set up there.
          You can store samples in them.
        </p>
      )}
    </div>
  )
}

function RackRow({ rack, boxes, busy, send, onOpenBox, ours }: {
  rack: { id: number; name: string }
  boxes: Box[]
  busy: boolean
  send: Send
  onOpenBox: (box: Box) => void
  ours: boolean
}) {
  const [name, setName] = useState('')
  const [size, setSize] = useState('9')

  return (
    <div className="rack-row">
      <strong>{rack.name}</strong>
      <ul className="box-list">
        {boxes.map((box) => (
          <li key={box.id}>
            <button type="button" className="link" onClick={() => onOpenBox(box)}>{box.name}</button>
            <span className="muted small"> {box.used}/{box.capacity}</span>
            {ours && <button type="button" className="quiet" disabled={busy || box.used > 0}
                    title={box.used > 0 ? 'This box holds samples, so it cannot be removed'
                                        : 'Remove this box'}
                    onClick={() => {
                      if (window.confirm(`Remove the box "${box.name}"?`)) {
                        void send(`/api/boxes/${box.id}/`, 'DELETE')
                      }
                    }}>
              Remove
            </button>}
          </li>
        ))}
      </ul>

      {ours && <form className="add-row" onSubmit={async (event: FormEvent) => {
        event.preventDefault()
        if (!name.trim()) return
        const grid = Number(size) || 9
        if (await send('/api/boxes/', 'POST',
                       { rack: rack.id, name: name.trim(), rows: grid, columns: grid })) {
          setName('')
        }
      }}>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Box name"
               maxLength={60} aria-label="Box name" />
        <select value={size} onChange={(e) => setSize(e.target.value)} aria-label="Box size">
          <option value="5">5 × 5</option>
          <option value="7">7 × 7</option>
          <option value="9">9 × 9</option>
          <option value="10">10 × 10</option>
        </select>
        <button type="submit" disabled={busy || !name.trim()}>Add box</button>
      </form>}
    </div>
  )
}

function AddFreezer({ busy, send }: { busy: boolean; send: Send }) {
  const [name, setName] = useState('')
  const [temperature, setTemperature] = useState('-80')
  const [location, setLocation] = useState('')

  return (
    <form className="add-row add-freezer" onSubmit={async (event: FormEvent) => {
      event.preventDefault()
      if (!name.trim()) return
      if (await send('/api/freezers/', 'POST', {
        name: name.trim(),
        temperature_c: temperature === '' ? null : Number(temperature),
        location: location.trim(),
      })) {
        setName('')
        setLocation('')
      }
    }}>
      <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Freezer name"
             maxLength={60} aria-label="Freezer name" />
      <input type="number" value={temperature} onChange={(e) => setTemperature(e.target.value)}
             className="narrow" aria-label="Temperature in Celsius" />
      <span className="muted small">°C</span>
      <input value={location} onChange={(e) => setLocation(e.target.value)} placeholder="Room"
             maxLength={120} aria-label="Location" />
      <button type="submit" disabled={busy || !name.trim()}>Add freezer</button>
    </form>
  )
}
