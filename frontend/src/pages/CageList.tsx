import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, withParams, type Cage, type Page } from '../api'
import { useSession } from '../session'

export default function CageList() {
  const { lab } = useSession()
  const cages = useQuery({
    queryKey: ['cages', lab?.id],
    queryFn: () => api<Page<Cage>>(withParams('/api/cages/', { lab: lab?.id, status: 'active' })),
    enabled: !!lab,
  })
  if (cages.isLoading) return <p className="muted">Loading cages…</p>
  if (cages.error) return <p className="error" role="alert">{cages.error.message}</p>
  const rows = cages.data?.results ?? []
  return (
    <section>
      <div className="page-head">
        <h1>Active cages</h1>
        <span className="muted">{cages.data?.count ?? 0}</span>
      </div>
      <ul className="cage-grid">
        {rows.map((cage) => {
          const full = cage.residents.length > cage.capacity
          return (
            <li key={cage.id}>
              <Link to={`/cages/${encodeURIComponent(cage.barcode)}`} className="card cage-tile">
                <strong>{cage.barcode}</strong>
                <span className="muted">{cage.kind}{cage.position && ` · ${cage.position}`}</span>
                <span className={full ? 'warn' : ''}>
                  {cage.residents.length} / {cage.capacity} mice{full && ' (over capacity)'}
                </span>
              </Link>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
