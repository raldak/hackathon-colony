import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, PRIORITY_LABEL, withParams, type Page, type Task } from '../api'
import { useSession } from '../session'

export default function Dashboard() {
  const { lab } = useSession()
  const tasks = useQuery({
    queryKey: ['tasks', lab?.id],
    queryFn: () => api<Page<Task>>(withParams('/api/tasks/', { lab: lab?.id })),
    enabled: !!lab,
  })

  if (tasks.isLoading) return <p className="muted">Loading tasks…</p>
  if (tasks.error) return <p className="error" role="alert">{tasks.error.message}</p>
  const rows = tasks.data?.results ?? []
  const groups = ([4, 3, 2, 1] as const)
    .map((priority) => ({ priority, items: rows.filter((task) => task.priority === priority) }))
    .filter((group) => group.items.length)

  return (
    <section>
      <div className="page-head">
        <h1>Today's tasks</h1>
        <span className="muted">{rows.length} open</span>
      </div>
      {rows.length === 0 && <p className="card">Nothing needs doing. Tasks appear here after the daily rules run.</p>}
      {groups.map((group) => (
        <div key={group.priority} className="task-group">
          <h2><span className={`badge p${group.priority}`}>{PRIORITY_LABEL[group.priority]}</span></h2>
          <ul className="task-list">
            {group.items.map((task) => <TaskRow key={task.id} task={task} />)}
          </ul>
        </div>
      ))}
    </section>
  )
}

export function TaskRow({ task }: { task: Task }) {
  const { canWrite } = useSession()
  const queryClient = useQueryClient()
  const act = useMutation({
    mutationFn: (verb: 'done' | 'dismiss') => api<Task>(`/api/tasks/${task.id}/${verb}/`, { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['tasks'] }),
  })
  return (
    <li className="task card">
      <div className="task-main">
        <p className="task-title">{task.title}</p>
        {task.detail && <p className="muted">{task.detail}</p>}
        <p className="task-meta">
          {task.due_on && <span>Due {task.due_on}</span>}
          {task.cage_barcode && (
            <Link to={`/cages/${encodeURIComponent(task.cage_barcode)}`}>Cage {task.cage_barcode}</Link>
          )}
          {task.mouse_uid && <span>Mouse {task.mouse_uid}</span>}
        </p>
        {act.error && <p className="error" role="alert">{act.error.message}</p>}
      </div>
      {canWrite && (
        <div className="task-actions">
          <button type="button" onClick={() => act.mutate('done')} disabled={act.isPending}>Done</button>
          <button type="button" className="secondary" onClick={() => act.mutate('dismiss')} disabled={act.isPending}
            title="Hide for 7 days">Snooze</button>
        </div>
      )}
    </li>
  )
}
