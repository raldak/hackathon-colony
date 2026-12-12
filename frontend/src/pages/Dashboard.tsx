// The first screen after signing in: which workspace you are in, what needs doing in it, and the
// handful of places you go from here. Workspaces come first because picking the wrong one is the
// mistake that costs you — everything below the switcher is scoped to it.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, PRIORITY_LABEL, withParams, type LabPerson, type Overview, type Page, type Task } from '../api'
import OverviewPanels from './dashboard/Overview'
import { useSession } from '../session'

const SHORTCUTS = [
  { to: '/cages', title: 'Cages', what: 'Animals, matings, litters and genotypes' },
  { to: '/cages/genotyping', title: 'Genotyping results', what: 'A file, or a photo of a gel' },
  { to: '/cages/card', title: 'Read a cage card', what: 'Photograph it, check it, apply it' },
  { to: '/studies', title: 'Studies', what: 'Groups, cohorts and dosing' },
  { to: '/samples', title: 'Samples', what: 'Collections, boxes and freezers' },
  { to: '/strains', title: 'Strain finder', what: 'What you have, and where to get the rest' },
]

export default function Dashboard() {
  const { lab, session } = useSession()
  const tasks = useQuery({
    queryKey: ['tasks', lab?.id],
    queryFn: () => api<Page<Task>>(withParams('/api/tasks/', { lab: lab?.id })),
    enabled: !!lab,
  })

  // The figures refresh on their own: the colony changes while people work, and a dashboard
  // that silently goes stale is how two people end up quoting different numbers in one meeting.
  const colony = useQuery({
    queryKey: ['overview', lab?.id],
    queryFn: () => api<Overview>(withParams('/api/overview/', { lab: lab?.id })),
    enabled: !!lab,
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  })

  const rows = tasks.data?.results ?? []
  const groups = ([4, 3, 2, 1] as const)
    .map((priority) => ({ priority, items: rows.filter((task) => task.priority === priority) }))
    .filter((group) => group.items.length)
  const workspaces = session?.authenticated ? session.labs : []

  return (
    <div className="stack dashboard">
      <Workspaces />

      {colony.isLoading && <p className="muted">Counting the colony…</p>}
      {colony.error && <p className="error" role="alert">{colony.error.message}</p>}
      {colony.data && <OverviewPanels data={colony.data} />}

      <section className="panel">
        <div className="panel-head">
          <h2>Today in {lab?.name ?? 'this workspace'}</h2>
          {!tasks.isLoading && <span className="pill">{rows.length} open</span>}
        </div>
        <div className="panel-body stack">
          {tasks.isLoading && <p className="muted">Loading tasks…</p>}
          {tasks.error && <p className="error" role="alert">{tasks.error.message}</p>}
          {!tasks.isLoading && rows.length === 0 && (
            <p className="empty">
              Nothing needs doing. Tasks appear here after the daily rules run — weaning due,
              genotypes outstanding, breeders past their age.
            </p>
          )}
          {groups.map((group) => (
            <div key={group.priority} className="task-group">
              <h3 className="group-label">
                <span className={`badge p${group.priority}`}>{PRIORITY_LABEL[group.priority]}</span>
                <span className="muted small">{group.items.length}</span>
              </h3>
              <ul className="task-list">
                {group.items.map((task) => <TaskRow key={task.id} task={task} />)}
              </ul>
            </div>
          ))}
        </div>
      </section>

      <section>
        <h2 className="section-head">Go to</h2>
        <ul className="shortcut-grid">
          {SHORTCUTS.map((item) => (
            <li key={item.to}>
              <Link to={item.to} className="shortcut">
                <strong>{item.title}</strong>
                <span className="muted small">{item.what}</span>
              </Link>
            </li>
          ))}
        </ul>
        {workspaces.length > 1 && (
          <p className="muted small hint">
            These open in {lab?.name}. Switch workspace above to work somewhere else.
          </p>
        )}
      </section>
    </div>
  )
}

// Every workspace you belong to, as a card in its own species colour. One click switches; the
// whole app re-tints, which is the point — you should never have to wonder which colony you are
// looking at.
function Workspaces() {
  const { lab, setLabId, session } = useSession()
  const workspaces = session?.authenticated ? session.labs : []
  if (workspaces.length === 0) return null

  return (
    <section>
      <h2 className="section-head">
        {workspaces.length === 1 ? 'Your workspace' : 'Your workspaces'}
      </h2>
      <ul className="workspace-grid">
        {workspaces.map((workspace) => {
          const here = workspace.id === lab?.id
          const species = workspace.species_info
          return (
            <li key={workspace.id}>
              <button type="button"
                      className={`workspace ${here ? 'here' : ''}`}
                      style={{ ['--tint' as string]: species.colour }}
                      aria-current={here ? 'true' : undefined}
                      onClick={() => setLabId(workspace.id)}>
                <span className="workspace-top">
                  <span className="dot" aria-hidden="true" />
                  <strong>{workspace.name}</strong>
                </span>
                <span className="muted small">
                  {species.name} · {species.latin}
                </span>
                <span className="workspace-foot">
                  <span className="pill quiet-pill">{workspace.role}</span>
                  {here && <span className="pill here-pill">You are here</span>}
                </span>
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

export function TaskRow({ task }: { task: Task }) {
  const { canWrite, lab, session } = useSession()
  const queryClient = useQueryClient()
  const act = useMutation({
    mutationFn: (verb: 'done' | 'dismiss') => api<Task>(`/api/tasks/${task.id}/${verb}/`, { method: 'POST' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['tasks'] }),
  })

  // Who can be given work here. Asked for once per workspace and shared by every row, and only
  // people the server says are members — a task assigned to someone who cannot open the
  // workspace looks exactly like a task somebody is handling.
  const people = useQuery({
    queryKey: ['lab-people', lab?.id],
    queryFn: () => api<LabPerson[]>(withParams('/api/tasks/people/', { lab: lab?.id })),
    enabled: !!lab && canWrite,
    staleTime: 5 * 60_000,
  })

  const assign = useMutation({
    mutationFn: (to: string | null) =>
      api<Task>(`/api/tasks/${task.id}/assign/`, { method: 'POST', body: { to } }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['tasks'] }),
  })
  const me = session?.authenticated ? session.username : null
  return (
    <li className="task card">
      <div className="task-main">
        <p className="task-title">{task.title}</p>
        {task.detail && <p className="muted small">{task.detail}</p>}
        <p className="task-meta">
          {task.due_on && <span>Due {task.due_on}</span>}
          {task.cage_barcode && (
            <Link to={`/cages/${encodeURIComponent(task.cage_barcode)}`}>Cage {task.cage_barcode}</Link>
          )}
          {task.mouse_uid && <span>Mouse {task.mouse_uid}</span>}
          {task.assigned_to && (
            <span className={task.assigned_to === me ? 'pill here-pill' : 'pill quiet-pill'}>
              {task.assigned_to === me ? 'Yours' : task.assigned_to}
            </span>
          )}
        </p>
        {canWrite && (
          <label className="assign">
            <span className="visually-hidden">Who is doing {task.title}</span>
            <select value={task.assigned_to ?? ''} disabled={assign.isPending}
                    onChange={(event) => assign.mutate(event.target.value || null)}>
              <option value="">Nobody yet</option>
              {(people.data ?? []).map((person) => (
                <option key={person.username} value={person.username}>
                  {person.username === me ? `${person.username} (you)` : person.username}
                </option>
              ))}
            </select>
          </label>
        )}
        {act.error && <p className="error" role="alert">{act.error.message}</p>}
        {assign.error && <p className="error" role="alert">{assign.error.message}</p>}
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
