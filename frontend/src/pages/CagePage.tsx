import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent, type ReactNode } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import {
  api, SEX_LABEL, withParams,
  type Cage, type Litter, type Mating, type Mouse, type Page, type Task,
} from '../api'
import { useSession } from '../session'
import { TaskRow } from './Dashboard'

type Locus = { id: number; symbol: string; label: string; alleles: { symbol: string }[] }

// People think about mouse age in weeks once a mouse is past weaning, and in days before that:
// "P14" is a pup, "8w" is a mouse you can breed. Showing 1247 days helps nobody.
export function ageLabel(days: number | null): string {
  if (days === null) return 'age unknown'
  if (days < 21) return `P${days}`
  const weeks = Math.floor(days / 7)
  const rest = days % 7
  if (weeks < 52) return rest ? `${weeks}w ${rest}d` : `${weeks}w`
  const months = Math.floor(days / 30.44)
  return `${Math.floor(months / 12)}y ${months % 12}m`
}

export function today(): string {
  const now = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

export default function CagePage() {
  const { barcode = '' } = useParams()
  const { lab, canWrite } = useSession()
  const scope = { lab: lab?.id, cage: barcode }

  const cage = useQuery({
    queryKey: ['cage', lab?.id, barcode],
    queryFn: async () => {
      const page = await api<Page<Cage>>(withParams('/api/cages/', { lab: lab?.id, barcode }))
      return page.results[0] ?? null
    },
    enabled: !!lab,
  })
  const mice = useQuery({
    queryKey: ['mice', lab?.id, barcode],
    queryFn: () => api<Page<Mouse>>(withParams('/api/mice/', { ...scope, status: 'alive' })),
    enabled: !!cage.data,
  })
  const matings = useQuery({
    queryKey: ['matings', lab?.id, barcode],
    queryFn: () => api<Page<Mating>>(withParams('/api/matings/', { ...scope, status: 'active' })),
    enabled: !!cage.data,
  })
  const litters = useQuery({
    queryKey: ['litters', lab?.id, barcode],
    queryFn: () => api<Page<Litter>>(withParams('/api/litters/', { ...scope, status: 'nursing' })),
    enabled: !!cage.data,
  })
  const tasks = useQuery({
    queryKey: ['tasks', lab?.id, barcode],
    queryFn: () => api<Page<Task>>(withParams('/api/tasks/', scope)),
    enabled: !!cage.data,
  })

  if (cage.isLoading) return <p className="muted">Loading cage {barcode}…</p>
  if (cage.error) return <p className="error" role="alert">{cage.error.message}</p>
  if (!cage.data) return <p className="card">No cage with barcode <strong>{barcode}</strong> in {lab?.name}.</p>

  const c = cage.data
  const residents = mice.data?.results ?? []
  const over = residents.length > c.capacity
  return (
    <section className="stack">
      <div className="page-head">
        <h1>Cage {c.barcode}</h1>
        <span className={`badge ${c.status === 'active' ? 'ok' : ''}`}>{c.status}</span>
      </div>
      <p className="muted">
        {c.kind}{c.position && ` · position ${c.position}`} · opened {c.opened_on}
        {c.closed_on && ` · closed ${c.closed_on}`} ·{' '}
        <span className={over ? 'warn' : ''}>{residents.length} / {c.capacity} mice{over && ' (over capacity)'}</span>
      </p>

      {(tasks.data?.results.length ?? 0) > 0 && (
        <div>
          <h2>Open tasks</h2>
          <ul className="task-list">{tasks.data!.results.map((task) => <TaskRow key={task.id} task={task} />)}</ul>
        </div>
      )}

      {(matings.data?.results ?? []).map((mating) => (
        <MatingCard key={mating.id} mating={mating} canWrite={canWrite} />
      ))}

      {(litters.data?.results ?? []).map((litter) => (
        <LitterCard key={litter.id} litter={litter} canWrite={canWrite} />
      ))}

      <div>
        <h2>Mice ({residents.length})</h2>
        {mice.isLoading && <p className="muted">Loading mice…</p>}
        {residents.length === 0 && !mice.isLoading && <p className="card muted">This cage is empty.</p>}
        <ul className="mouse-list">
          {residents.map((mouse) => <MouseRow key={mouse.id} mouse={mouse} canWrite={canWrite} />)}
        </ul>
      </div>

      {canWrite && c.status === 'active' && residents.length === 0 && <CloseCage cage={c} />}
    </section>
  )
}

// ── shared pieces ──────────────────────────────────────────────────────────

function useWorkflow<T>(path: string, onDone?: () => void) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: object) => api<T>(path, { method: 'POST', body }),
    onSuccess: () => {
      // Wait for the server, then refresh everything a workflow can touch.
      for (const key of ['cage', 'cages', 'mice', 'matings', 'litters', 'tasks']) {
        queryClient.invalidateQueries({ queryKey: [key] })
      }
      onDone?.()
    },
  })
}

function ActionPanel({ title, onCancel, onSubmit, pending, error, children, submitLabel }: {
  title: string
  onCancel: () => void
  onSubmit: () => void
  pending: boolean
  error: Error | null
  children: ReactNode
  submitLabel: string
}) {
  const submit = (event: FormEvent) => {
    event.preventDefault()
    onSubmit()
  }
  return (
    <form className="action-panel stack" onSubmit={submit} aria-label={title}>
      <h3>{title}</h3>
      {children}
      {error && <p className="error" role="alert">{error.message}</p>}
      <div className="row">
        <button type="submit" disabled={pending}>{pending ? 'Saving…' : submitLabel}</button>
        <button type="button" className="secondary" onClick={onCancel}>Cancel</button>
      </div>
    </form>
  )
}

function NumberField({ label, value, onChange, min = 0 }: {
  label: string; value: number; onChange: (n: number) => void; min?: number
}) {
  return (
    <label>
      {label}
      <div className="stepper">
        <button type="button" className="secondary" aria-label={`Fewer ${label.toLowerCase()}`}
          onClick={() => onChange(Math.max(min, value - 1))}>−</button>
        <input type="number" inputMode="numeric" min={min} value={value}
          onChange={(e) => onChange(Math.max(min, Number(e.target.value) || 0))} />
        <button type="button" className="secondary" aria-label={`More ${label.toLowerCase()}`}
          onClick={() => onChange(value + 1)}>+</button>
      </div>
    </label>
  )
}

// ── matings: record a litter ───────────────────────────────────────────────

function MatingCard({ mating, canWrite }: { mating: Mating; canWrite: boolean }) {
  const [open, setOpen] = useState<'' | 'litter' | 'out' | 'in'>('')
  const [birthDate, setBirthDate] = useState(today())
  const [total, setTotal] = useState(6)
  const [alive, setAlive] = useState(6)
  const [dam, setDam] = useState(mating.dams[0] ?? '')
  const [on, setOn] = useState(today())
  const [toCage, setToCage] = useState('')
  const [male, setMale] = useState('')
  const close = () => setOpen('')
  const record = useWorkflow(`/api/matings/${mating.id}/litters/`, close)
  const takeOut = useWorkflow(`/api/matings/${mating.id}/remove-sire/`, close)
  const putIn = useWorkflow(`/api/matings/${mating.id}/add-sire/`, close)
  const maleNow = mating.current_sires[0]
  const earlier = mating.sires.filter((uid) => uid !== maleNow)
  return (
    <div className="card">
      <div className="row spread">
        <div>
          <h2>Mating {mating.code}</h2>
          <p className="muted">
            {mating.kind} · set up {mating.setup_date} · ♀ {mating.dams.join(', ')}
            {mating.purpose && ` · ${mating.purpose}`}
          </p>
          <p>{maleNow ? <>♂ <strong>{maleNow}</strong> is in the cage</> : <>No male in the cage now</>}
            {earlier.length > 0 && <span className="muted"> · earlier: {earlier.join(', ')}</span>}</p>
        </div>
        {canWrite && !open && (
          <div className="row wrap">
            <button type="button" onClick={() => setOpen('litter')}>Record litter</button>
            {maleNow
              ? <button type="button" className="secondary" onClick={() => setOpen('out')}>Take male out</button>
              : <button type="button" className="secondary" onClick={() => setOpen('in')}>Put a male in</button>}
          </div>
        )}
      </div>
      {open === 'out' && (
        <ActionPanel title={`Take ${maleNow} out of ${mating.code}`} submitLabel="Take him out"
          onCancel={close} pending={takeOut.isPending} error={takeOut.error}
          onSubmit={() => takeOut.mutate({ on, ...(toCage.trim() ? { to_cage: toCage.trim() } : {}) })}>
          <p className="muted small">The females stay and the mating keeps going. Litters born about one gestation
            after he leaves are marked "paternity uncertain" until you confirm the father.</p>
          <label>Date<input type="date" value={on} max={today()} onChange={(e) => setOn(e.target.value)} required /></label>
          <label>Move him to cage<input value={toCage} placeholder="blank: open a new holding cage"
            onChange={(e) => setToCage(e.target.value)} /></label>
        </ActionPanel>
      )}
      {open === 'in' && (
        <ActionPanel title={`Put a male into ${mating.code}`} submitLabel="Put him in"
          onCancel={close} pending={putIn.isPending} error={putIn.error}
          onSubmit={() => putIn.mutate({ sire: male.trim(), on })}>
          <p className="muted small">If he is in another breeding cage, he leaves that one on this date, and the females there carry on breeding.</p>
          <label>Male ID<input value={male} onChange={(e) => setMale(e.target.value)} required /></label>
          <label>Date<input type="date" value={on} max={today()} onChange={(e) => setOn(e.target.value)} required /></label>
        </ActionPanel>
      )}
      {open === 'litter' && (
        <ActionPanel title={`Record a litter from ${mating.code}`} submitLabel="Record litter"
          onCancel={close} pending={record.isPending} error={record.error}
          onSubmit={() => record.mutate({ birth_date: birthDate, born_total: total, born_alive: alive,
            ...(mating.dams.length > 1 ? { dam } : {}) })}>
          <label>Birth date<input type="date" value={birthDate} max={today()}
            onChange={(e) => setBirthDate(e.target.value)} required /></label>
          <NumberField label="Born (total)" value={total} onChange={setTotal} />
          <NumberField label="Born alive" value={alive} onChange={setAlive} />
          {mating.dams.length > 1 && (
            <label>Dam
              <select value={dam} onChange={(e) => setDam(e.target.value)}>
                {mating.dams.map((uid) => <option key={uid} value={uid}>{uid}</option>)}
              </select>
            </label>
          )}
        </ActionPanel>
      )}
    </div>
  )
}

// ── litters: wean ──────────────────────────────────────────────────────────

function LitterCard({ litter, canWrite }: { litter: Litter; canWrite: boolean }) {
  const [open, setOpen] = useState(false)
  const [males, setMales] = useState(0)
  const [females, setFemales] = useState(0)
  const [on, setOn] = useState(today())
  const wean = useWorkflow(`/api/litters/${litter.id}/wean/`, () => setOpen(false))
  return (
    <div className="card">
      <div className="row spread">
        <div>
          <h2>Litter {litter.code} <span className="badge">P{litter.age_days}</span></h2>
          <p className="muted">
            Born {litter.birth_date} · {litter.born_alive} alive of {litter.born_total}
            {litter.dam_uid && ` · dam ${litter.dam_uid}`}
            {litter.sire_uid ? ` · sire ${litter.sire_uid}` : litter.paternity_uncertain ? ' · father not confirmed' : ''}
          </p>
        </div>
        {canWrite && !open && <button type="button" onClick={() => setOpen(true)}>Wean</button>}
      </div>
      {open && (
        <ActionPanel title={`Wean litter ${litter.code}`} submitLabel="Wean" onCancel={() => setOpen(false)}
          pending={wean.isPending} error={wean.error}
          onSubmit={() => wean.mutate({ males, females, weaned_on: on })}>
          <p className="muted">Pups get IDs and go into new weaning cages by sex. Any genotype the
            cross settles on its own is filled in; the rest are marked pending.</p>
          <NumberField label="Males" value={males} onChange={setMales} />
          <NumberField label="Females" value={females} onChange={setFemales} />
          <label>Wean date<input type="date" value={on} max={today()} onChange={(e) => setOn(e.target.value)} />
          </label>
        </ActionPanel>
      )}
    </div>
  )
}

// ── mice: move, exit, genotype ─────────────────────────────────────────────

type MouseAction = 'move' | 'exit' | 'genotype' | 'note' | null

export function MouseRow({ mouse, canWrite }: { mouse: Mouse; canWrite: boolean }) {
  const [action, setAction] = useState<MouseAction>(null)
  const close = () => setAction(null)
  return (
    <li className="card mouse">
      <div className="row spread">
        <div>
          <p className="mouse-id">
            <strong>{mouse.uid}</strong>
            <span className={`sex sex-${mouse.sex}`}>{SEX_LABEL[mouse.sex]}</span>
            <span className="muted" title={mouse.dob ? `born ${mouse.dob}` : 'no date of birth recorded'}>
              {ageLabel(mouse.age_days)}
            </span>
            {mouse.generation && <span className="muted">{mouse.generation}</span>}
            {mouse.ear_tag && <span className="muted" title="Ear tag">#{mouse.ear_tag}</span>}
          </p>
          <p className="muted small">
            {mouse.strain_name ?? 'no line recorded'}
            {mouse.dob && ` · born ${mouse.dob}`}
          </p>
          <p className="genotypes">
            {mouse.genotypes.length === 0 && <span className="muted">No genotypes</span>}
            {mouse.genotypes.map((g) => (
              <span key={g.locus} className={`geno geno-${g.status}`} title={`${g.status}, ${g.method}`}>
                {g.locus}: {g.value || '?'} <small>({g.status})</small>
              </span>
            ))}
          </p>
          {(mouse.sire_uid || mouse.dam_uid) && (
            <p className="muted small">Parents: {mouse.sire_uid ?? '?'} × {mouse.dam_uid ?? '?'}</p>
          )}
          {mouse.notes && <p className="mouse-note">{mouse.notes}</p>}
        </div>
        {canWrite && !action && (
          <div className="row wrap">
            <button type="button" className="secondary" onClick={() => setAction('genotype')}>Genotype</button>
            <button type="button" className="secondary" onClick={() => setAction('move')}>Move</button>
            <button type="button" className="secondary" onClick={() => setAction('note')}>Note</button>
            <button type="button" className="secondary" onClick={() => setAction('exit')}>Exit</button>
          </div>
        )}
      </div>
      {action === 'move' && <MoveForm mouse={mouse} onClose={close} />}
      {action === 'exit' && <ExitForm mouse={mouse} onClose={close} />}
      {action === 'genotype' && <GenotypeForm mouse={mouse} onClose={close} />}
      {action === 'note' && <NoteForm mouse={mouse} onClose={close} />}
    </li>
  )
}

// Notes are a plain field on the mouse rather than a workflow, so this PATCHes instead of
// posting an action. Anything that changes an animal's history still goes through a workflow.
function NoteForm({ mouse, onClose }: { mouse: Mouse; onClose: () => void }) {
  const [text, setText] = useState(mouse.notes)
  const queryClient = useQueryClient()
  const save = useMutation({
    mutationFn: () => api(`/api/mice/${mouse.id}/`, { method: 'PATCH', body: { notes: text } }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['mice'] })
      onClose()
    },
  })
  return (
    <ActionPanel title={`Note on ${mouse.uid}`} submitLabel="Save note" onCancel={onClose}
      pending={save.isPending} error={save.error} onSubmit={() => save.mutate()}>
      <label>Note
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} autoFocus
          placeholder="e.g. hind limb clasping from 12w; singly housed after fighting" />
      </label>
      <p className="muted small">
        Anyone in this workspace can read this. Keep welfare decisions with the people responsible
        for them; this is a record, not an instruction.
      </p>
    </ActionPanel>
  )
}

function MoveForm({ mouse, onClose }: { mouse: Mouse; onClose: () => void }) {
  const [cage, setCage] = useState('')
  const [on, setOn] = useState(today())
  const move = useWorkflow(`/api/mice/${mouse.id}/move/`, onClose)
  return (
    <ActionPanel title={`Move ${mouse.uid}`} submitLabel="Move" onCancel={onClose} pending={move.isPending}
      error={move.error} onSubmit={() => move.mutate({ cage: cage.trim(), on })}>
      <label>To cage (scan or type barcode)
        <input value={cage} onChange={(e) => setCage(e.target.value)} autoComplete="off" required autoFocus />
      </label>
      <label>Date<input type="date" value={on} max={today()} onChange={(e) => setOn(e.target.value)} /></label>
    </ActionPanel>
  )
}

const EXIT_CHOICES = [
  { value: 'euthanized', label: 'Euthanized' },
  { value: 'dead', label: 'Found dead' },
  { value: 'transferred', label: 'Transferred' },
  { value: 'missing', label: 'Missing' },
]

function ExitForm({ mouse, onClose }: { mouse: Mouse; onClose: () => void }) {
  const [status, setStatus] = useState('euthanized')
  const [on, setOn] = useState(today())
  const [reason, setReason] = useState('')
  const exit = useWorkflow(`/api/mice/${mouse.id}/exit/`, onClose)
  return (
    <ActionPanel title={`Record exit for ${mouse.uid}`} submitLabel="Record exit" onCancel={onClose}
      pending={exit.isPending} error={exit.error} onSubmit={() => exit.mutate({ status, on, reason })}>
      <fieldset className="choice-group">
        <legend>Outcome</legend>
        {EXIT_CHOICES.map((choice) => (
          <label key={choice.value} className="choice">
            <input type="radio" name={`exit-${mouse.id}`} value={choice.value} checked={status === choice.value}
              onChange={() => setStatus(choice.value)} />
            {choice.label}
          </label>
        ))}
      </fieldset>
      <label>Date<input type="date" value={on} max={today()} onChange={(e) => setOn(e.target.value)} /></label>
      <label>Reason<input value={reason} onChange={(e) => setReason(e.target.value)}
        placeholder="e.g. end of study, tissue collection" /></label>
    </ActionPanel>
  )
}

function GenotypeForm({ mouse, onClose }: { mouse: Mouse; onClose: () => void }) {
  const { lab } = useSession()
  const loci = useQuery({
    queryKey: ['loci', lab?.id],
    queryFn: () => api<Page<Locus>>(withParams('/api/loci/', { lab: lab?.id })),
  })
  const pending = mouse.genotypes.find((g) => g.status === 'pending')?.locus
  const [locus, setLocus] = useState(pending ?? '')
  const [value, setValue] = useState('')
  const [sampleId, setSampleId] = useState('')
  const record = useWorkflow(`/api/mice/${mouse.id}/genotype/`, onClose)
  const options = loci.data?.results ?? []
  const chosen = options.find((l) => l.symbol === (locus || options[0]?.symbol))
  return (
    <ActionPanel title={`Genotype ${mouse.uid}`} submitLabel="Save genotype" onCancel={onClose}
      pending={record.isPending} error={record.error}
      onSubmit={() => record.mutate({ locus: locus || options[0]?.symbol, value: value.trim(), sample_id: sampleId })}>
      <label>Locus
        <select value={locus || options[0]?.symbol || ''} onChange={(e) => setLocus(e.target.value)}>
          {options.map((l) => <option key={l.id} value={l.symbol}>{l.symbol}{l.label && ` (${l.label})`}</option>)}
        </select>
      </label>
      <label>Result
        <input value={value} onChange={(e) => setValue(e.target.value)} placeholder="e.g. fl/+  ·  Tg/0  ·  Gfp/Y"
          autoComplete="off" required />
      </label>
      {chosen && chosen.alleles.length > 0 && (
        <p className="muted small">Alleles at {chosen.symbol}: {chosen.alleles.map((a) => a.symbol).join(', ')}</p>
      )}
      <label>Sample ID<input value={sampleId} onChange={(e) => setSampleId(e.target.value)} autoComplete="off" />
      </label>
    </ActionPanel>
  )
}

// ── cage: close ────────────────────────────────────────────────────────────

function CloseCage({ cage }: { cage: Cage }) {
  const navigate = useNavigate()
  const close = useWorkflow(`/api/cages/${cage.id}/close/`, () => navigate('/cages'))
  return (
    <div className="card">
      <p>This cage is empty. Closing it stops per diem charges.</p>
      {close.error && <p className="error" role="alert">{close.error.message}</p>}
      <button type="button" onClick={() => close.mutate({})} disabled={close.isPending}>Close cage</button>
    </div>
  )
}
