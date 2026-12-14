import { useMutation, useQuery } from '@tanstack/react-query'
import { useRef, useState, type DragEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, upload, withParams, type Page } from '../../api'
import { useSession } from '../../session'
import type { Batch } from './types'

export default function ImportList() {
  const { lab } = useSession()
  const navigate = useNavigate()
  const input = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const canImport = lab?.role === 'manager' || lab?.role === 'admin'
  const batches = useQuery({
    queryKey: ['imports', lab?.id],
    queryFn: () => api<Page<Batch>>(withParams('/api/imports/', { lab: lab?.id })),
    enabled: !!lab,
  })
  const send = useMutation({
    mutationFn: (file: File) => {
      const form = new FormData()
      form.append('file', file)
      form.append('lab', String(lab?.id))
      return upload<Batch>('/api/imports/', form)
    },
    onSuccess: (batch) => navigate(`/imports/${batch.id}`),
  })
  const pick = (files: FileList | null) => {
    const file = files?.[0]
    if (file) send.mutate(file)
  }
  const drop = (event: DragEvent) => {
    event.preventDefault()
    setDragging(false)
    pick(event.dataTransfer.files)
  }

  return (
    <section className="stack">
      <div className="page-head"><h1>Import a spreadsheet</h1></div>
      <p className="muted">
        Upload a colony workbook (.xlsx) or a .csv. Nothing is added to {lab?.name} until you’ve reviewed every
        row: green rows are ready, <span className="lvl-confirm-text">yellow</span> rows need you to confirm a guess,
        and <span className="lvl-error-text">red</span> rows need a fix or a skip.
      </p>
      {canImport ? (
        <div className={`dropzone card ${dragging ? 'dragging' : ''}`} onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)} onDrop={drop}>
          <p><strong>Drop the file here</strong> or</p>
          <button type="button" onClick={() => input.current?.click()} disabled={send.isPending}>
            {send.isPending ? 'Reading the file…' : 'Choose a file'}
          </button>
          <input ref={input} type="file" accept=".xlsx,.csv" hidden onChange={(e) => pick(e.target.files)} />
          <p className="muted small">.xlsx or .csv, up to 10 MB. The file stays on this server.</p>
          {send.error && <p className="error" role="alert">{send.error.message}</p>}
        </div>
      ) : (
        <p className="card">Importing needs the manager role in {lab?.name}.</p>
      )}
      <div>
        <h2>Earlier imports</h2>
        {(batches.data?.results ?? []).length === 0 && <p className="muted">None yet.</p>}
        <ul className="task-list">
          {(batches.data?.results ?? []).map((batch) => (
            <li key={batch.id} className="card row spread">
              <div>
                <Link to={`/imports/${batch.id}`}><strong>{batch.filename}</strong></Link>
                <p className="muted small">
                  {new Date(batch.created_at).toLocaleString()} · {batch.created_by ?? 'unknown'}
                </p>
              </div>
              <span className={`badge ${batch.status === 'committed' ? 'ok' : ''}`}>{batch.status}</span>
            </li>
          ))}
        </ul>
      </div>
    </section>
  )
}
