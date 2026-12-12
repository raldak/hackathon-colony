// Active cages, two ways. Cards are the old view: one tile per cage, scannable at a glance.
// The list is for when you need to compare cages — who is in each one, sex, age, line — without
// opening them one at a time. The choice sticks, because people have a way they like to work.

import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, SEX_LABEL, withParams, type Cage, type Occupant, type Page } from '../../api'
import { useSession } from '../../session'
import { ageLabel } from '../CagePage'

type View = 'cards' | 'list'
const VIEW_KEY = 'colony.cages.view'

export default function CageList() {
  const { lab, canWrite } = useSession()
  const [view, setView] = useState<View>(
    () => (localStorage.getItem(VIEW_KEY) as View) || 'cards')
  const [kind, setKind] = useState('')

  useEffect(() => { localStorage.setItem(VIEW_KEY, view) }, [view])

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
        <span className="muted">{kind ? `${rows.length} of ${all.length}` : all.length}</span>
      </div>

      <div className="row wrap list-controls">
        <label>
          <span className="visually-hidden">Kind of cage</span>
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">Every kind</option>
            {kinds.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </label>

        <div className="view-switch" role="group" aria-label="How to show the cages">
          <button type="button" className={view === 'cards' ? 'on' : 'quiet'}
                  aria-pressed={view === 'cards'} onClick={() => setView('cards')}>Cards</button>
          <button type="button" className={view === 'list' ? 'on' : 'quiet'}
                  aria-pressed={view === 'list'} onClick={() => setView('list')}>List</button>
        </div>

        {canWrite && <Link to="/cages/new" className="button">Add a cage</Link>}
      </div>

      {rows.length === 0 && <p className="empty">No cages to show.</p>}
      {rows.length > 0 && (view === 'cards' ? <Cards cages={rows} /> : <List cages={rows} />)}
    </section>
  )
}

// The original view, unchanged: barcode, what the cage is for, how full it is.
function Cards({ cages }: { cages: Cage[] }) {
  return (
    <ul className="cage-grid">
      {cages.map((cage) => {
        const full = cage.residents.length > cage.capacity
        return (
          <li key={cage.id}>
            <Link to={`/cages/${encodeURIComponent(cage.barcode)}`} className="card cage-tile"
                  data-kind={cage.kind}>
              <span className="tile-top">
                <strong>{cage.barcode}</strong>
                <span className="kind-pill">{cage.kind}</span>
              </span>
              {cage.position && <span className="muted small">position {cage.position}</span>}
              <span className={`tile-count ${full ? 'warn small' : ''}`}>
                {cage.residents.length} / {cage.capacity}{full && ' — over capacity'}
              </span>
            </Link>
          </li>
        )
      })}
    </ul>
  )
}

function List({ cages }: { cages: Cage[] }) {
  return (
    <table className="cage-table">
      <thead>
        <tr>
          <th scope="col">Cage</th>
          <th scope="col">For</th>
          <th scope="col">Where</th>
          <th scope="col">In it</th>
          <th scope="col">Animals</th>
        </tr>
      </thead>
      <tbody>
        {cages.map((cage) => {
          const people = cage.occupants ?? []
          const full = people.length > cage.capacity
          return (
            <tr key={cage.id} data-kind={cage.kind}>
              <th scope="row">
                <Link to={`/cages/${encodeURIComponent(cage.barcode)}`}>{cage.barcode}</Link>
              </th>
              <td><span className="kind-pill">{cage.kind}</span></td>
              <td className="muted">
                {cage.position || '—'}
                {cage.protocol_number && <div className="small">{cage.protocol_number}</div>}
              </td>
              <td className={full ? 'warn' : ''}>
                {people.length} / {cage.capacity} <SexCounts people={people} />
              </td>
              <td>
                {people.length === 0
                  ? <span className="muted">empty</span>
                  : <ul className="occupants">
                      {people.map((mouse) => (
                        <li key={mouse.id}>
                          <span className={`sex sex-${mouse.sex}`}>{SEX_LABEL[mouse.sex]}</span>
                          <span className="uid">{mouse.uid}</span>
                          <span className="muted">{ageLabel(mouse.age_days)}</span>
                          {mouse.strain_name && <span className="muted line">{mouse.strain_name}</span>}
                          {mouse.notes && (
                            <span className="note-dot" title={mouse.notes} aria-label="has a note">•</span>
                          )}
                        </li>
                      ))}
                    </ul>}
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

// "2♀ 1♂", the way it is written on a card.
function SexCounts({ people }: { people: Occupant[] }) {
  const females = people.filter((m) => m.sex === 'F').length
  const males = people.filter((m) => m.sex === 'M').length
  const unknown = people.length - females - males
  if (people.length === 0) return null
  return (
    <span className="sex-counts">
      {females > 0 && <span className="sex sex-F">{females}{SEX_LABEL.F}</span>}
      {males > 0 && <span className="sex sex-M">{males}{SEX_LABEL.M}</span>}
      {unknown > 0 && <span className="sex sex-U">{unknown}{SEX_LABEL.U}</span>}
    </span>
  )
}
