// Every active cage, read the way a cage card reads: who is in it, which sex, how old.

import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, SEX_LABEL, withParams, type Cage, type Occupant, type Page } from '../../api'
import { useSession } from '../../session'
import { ageLabel } from '../CagePage'

export default function CageList() {
  const { lab, canWrite } = useSession()
  const [kind, setKind] = useState('')
  const cages = useQuery({
    queryKey: ['cages', lab?.id],
    queryFn: () => api<Page<Cage>>(withParams('/api/cages/', { lab: lab?.id, status: 'active' })),
    enabled: !!lab,
  })
  if (cages.isLoading) return <p className="muted">Loading cages…</p>
  if (cages.error) return <p className="error" role="alert">{cages.error.message}</p>

  const all = cages.data?.results ?? []
  const kinds = [...new Set(all.map((c) => c.kind))].sort()
  const rows = kind ? all.filter((c) => c.kind === kind) : all

  return (
    <section className="stack">
      <div className="page-head">
        <h1>Active cages</h1>
        <span className="muted">{rows.length} of {all.length}</span>
      </div>

      <div className="row wrap">
        <label>
          <span className="visually-hidden">Kind</span>
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">Every kind</option>
            {kinds.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </label>
        {canWrite && <Link to="/cages/new" className="button">Add a cage</Link>}
      </div>

      {rows.length === 0 && <p className="card muted">No cages to show.</p>}
      <ul className="cage-grid">
        {rows.map((cage) => <CageTile key={cage.id} cage={cage} />)}
      </ul>
    </section>
  )
}

function CageTile({ cage }: { cage: Cage }) {
  const people = cage.occupants ?? []
  const full = people.length > cage.capacity
  return (
    <li>
      <Link to={`/cages/${encodeURIComponent(cage.barcode)}`} className="card cage-tile">
        <strong>{cage.barcode}</strong>
        <span className="muted">
          {cage.kind}{cage.position && ` · ${cage.position}`}
          {cage.protocol_number && ` · ${cage.protocol_number}`}
        </span>
        <span className={full ? 'warn' : ''}>
          {people.length} / {cage.capacity}{full && ' (over capacity)'} · <SexCounts people={people} />
        </span>
        <ul className="occupants">
          {people.map((mouse) => (
            <li key={mouse.id}>
              <span className={`sex sex-${mouse.sex}`}>{SEX_LABEL[mouse.sex]}</span>
              <span className="uid">{mouse.uid}</span>
              <span className="muted">{ageLabel(mouse.age_days)}</span>
              {mouse.strain_name && <span className="muted line">{mouse.strain_name}</span>}
              {mouse.notes && <span className="note-dot" title={mouse.notes} aria-label="has a note">•</span>}
            </li>
          ))}
        </ul>
      </Link>
    </li>
  )
}

// "2♀ 1♂" the way a card is written, and nothing at all for an empty cage.
function SexCounts({ people }: { people: Occupant[] }) {
  const females = people.filter((m) => m.sex === 'F').length
  const males = people.filter((m) => m.sex === 'M').length
  const unknown = people.length - females - males
  if (people.length === 0) return <span className="muted">empty</span>
  return (
    <span>
      {females > 0 && <span className="sex sex-F">{females}{SEX_LABEL.F}</span>}
      {males > 0 && <span className="sex sex-M">{males}{SEX_LABEL.M}</span>}
      {unknown > 0 && <span className="sex sex-U">{unknown}{SEX_LABEL.U}</span>}
    </span>
  )
}
