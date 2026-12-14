import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../../api'
import { useSession } from '../../session'
import {
  ISSUE_LABELS, STATUS_OPTIONS,
  type Analysis, type Batch, type FounderRow, type Issue, type Level, type LocusPlan, type Mapping, type MouseRow,
  type PairRow,
} from './types'

const LEVEL_TEXT: Record<Level, string> = {
  ok: 'Ready', confirm: 'Confirm', error: 'Fix or skip', skipped: 'Skipped', history: 'Not imported',
}

function useDecide(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (body: Record<string, unknown>) => api<Batch>(`/api/imports/${id}/decide/`, { method: 'POST', body }),
    onSuccess: (batch) => queryClient.setQueryData(['import', id], batch),
  })
}

export default function ImportReview() {
  const { id = '' } = useParams()
  const { lab } = useSession()
  const canEdit = lab?.role === 'manager' || lab?.role === 'admin'
  const queryClient = useQueryClient()
  const batch = useQuery({ queryKey: ['import', id], queryFn: () => api<Batch>(`/api/imports/${id}/`) })
  const decide = useDecide(id)
  const commit = useMutation({
    mutationFn: () => api<Batch>(`/api/imports/${id}/commit/`, { method: 'POST' }),
    onSuccess: (data) => {
      queryClient.setQueryData(['import', id], data)
      for (const key of ['tasks', 'cages', 'cage', 'mice', 'imports']) queryClient.invalidateQueries({ queryKey: [key] })
    },
  })
  const discard = useMutation({
    mutationFn: () => api<Batch>(`/api/imports/${id}/discard/`, { method: 'POST' }),
    onSuccess: (data) => queryClient.setQueryData(['import', id], data),
  })

  if (batch.isLoading) return <p className="muted">Reading the import…</p>
  if (batch.error) return <p className="error" role="alert">{batch.error.message}</p>
  const b = batch.data!
  if (b.status === 'committed') return <Committed batch={b} />
  if (b.status === 'discarded') return <p className="card">This import was discarded. <Link to="/imports">Back to imports</Link></p>
  const a = b.analysis!
  if (a.error) return <p className="card error">{a.error}</p>

  return (
    <section className="stack import-review">
      <div className="page-head">
        <h1>Review: {b.filename}</h1>
      </div>
      <Summary analysis={a} />
      {decide.error && <p className="error" role="alert">{decide.error.message}</p>}

      <Sheets analysis={a} canEdit={canEdit} onDecide={decide.mutate} />
      <ValueChecks analysis={a} canEdit={canEdit} onDecide={decide.mutate} busy={decide.isPending} />
      <Categories analysis={a} />
      <BulkConfirm analysis={a} canEdit={canEdit} onDecide={decide.mutate} busy={decide.isPending} />
      <MiceSection analysis={a} canEdit={canEdit} onDecide={decide.mutate} busy={decide.isPending} />
      <FoundersSection founders={a.founders} canEdit={canEdit} onDecide={decide.mutate} busy={decide.isPending} />
      <PairsSection pairs={a.pairs} canEdit={canEdit} onDecide={decide.mutate} busy={decide.isPending} />

      <div className="card commit-bar">
        <PlanList analysis={a} />
        {commit.error && <p className="error" role="alert">{commit.error.message}</p>}
        {canEdit && (
          <div className="row wrap">
            <button type="button" onClick={() => commit.mutate()} disabled={!a.summary.ready || commit.isPending}>
              {commit.isPending ? 'Importing…' : a.summary.ready
                ? `Import ${a.plan.mice} mice into ${lab?.name}`
                : `${a.summary.blocking} item${a.summary.blocking === 1 ? '' : 's'} still need a decision`}
            </button>
            <button type="button" className="secondary" onClick={() => discard.mutate()} disabled={discard.isPending}>
              Discard this import
            </button>
          </div>
        )}
      </div>
    </section>
  )
}

// ── summary and plan ───────────────────────────────────────────────────────

function Summary({ analysis: a }: { analysis: Analysis }) {
  const m = a.summary.mice
  return (
    <div className="card summary-bar" aria-label="Import summary">
      <span className="chip lvl-ok">{m.ok ?? 0} ready</span>
      <span className="chip lvl-confirm">{m.confirm ?? 0} to confirm</span>
      <span className="chip lvl-error">{m.error ?? 0} to fix</span>
      {(m.skipped ?? 0) > 0 && <span className="chip lvl-skipped">{m.skipped} skipped</span>}
      <span className="muted">
        {a.mice.length} mice · {a.founders.length} founders · {a.pairs.length} breeding pairs
        {a.summary.value_checks > 0 && ` · ${a.summary.value_checks} value checks`}
      </span>
    </div>
  )
}

function PlanList({ analysis: a }: { analysis: Analysis }) {
  const p = a.plan
  return (
    <div>
      <h2>What the import will create</h2>
      <ul className="plan-list">
        <li><strong>{p.mice}</strong> mice ({p.alive} alive, {p.exits} with an exit recorded)</li>
        <li><strong>{p.founders}</strong> founder parents that weren’t listed as mice</li>
        <li><strong>{p.genotypes}</strong> genotype results and <strong>{p.pending_genotypes}</strong> marked
          "needs re-genotyping"</li>
        <li><strong>{p.matings}</strong> breeding pairs as matings, with <strong>{p.litters}</strong> litters</li>
        <li><strong>{p.new_cages.length}</strong> cages
          {p.cages_to_close.length > 0 && <>, of which <strong>{p.cages_to_close.length}</strong> end up empty and are
            closed so they stop billing ({p.cages_to_close.join(', ')})</>}
        </li>
      </ul>
    </div>
  )
}

function Sheets({ analysis: a, canEdit, onDecide }: {
  analysis: Analysis; canEdit: boolean; onDecide: (b: Record<string, unknown>) => void
}) {
  const mouseSheets = a.sheets.filter((s) => s.kind === 'mice')
  return (
    <details className="card">
      <summary><strong>Sheets in this file</strong> <span className="muted">({a.sheets.length})</span></summary>
      <ul className="plan-list">
        {a.sheets.map((s) => (
          <li key={s.name}>
            <strong>{s.name}</strong>: {s.role === 'primary' ? `mice, ${s.rows} rows (used as the source)`
              : s.role === 'comparison' ? `mice, ${s.rows} rows (compared against the source; differences are flagged)`
                : s.role === 'pairs' ? `breeding pairs, ${s.rows} rows` : 'not used (no mouse or pair table)'}
          </li>
        ))}
      </ul>
      {canEdit && mouseSheets.length > 1 && (
        <label>Use as the source of truth
          <select value={a.primary_sheet} onChange={(e) => onDecide({ type: 'primary_sheet', name: e.target.value })}>
            {mouseSheets.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}
          </select>
        </label>
      )}
    </details>
  )
}

// ── value checks: one decision per distinct value ──────────────────────────

function ValueChecks({ analysis: a, canEdit, onDecide, busy }: {
  analysis: Analysis; canEdit: boolean; onDecide: (b: Record<string, unknown>) => void; busy: boolean
}) {
  const open = a.mappings.filter((m) => m.level === 'confirm')
  const lociOpen = a.loci.filter((l) => l.level === 'confirm')
  const [showAll, setShowAll] = useState(false)
  const shown = showAll ? a.mappings : open
  return (
    <div className="card">
      <div className="row spread">
        <h2>1. Check how values are read</h2>
        <button type="button" className="secondary" onClick={() => setShowAll(!showAll)}>
          {showAll ? 'Show only ones to confirm' : `Show all ${a.mappings.length}`}
        </button>
      </div>
      <p className="muted small">Each distinct value is decided once and applies to every row that uses it.</p>
      <h3>Genes and transgenes</h3>
      <ul className="mapping-list">
        {a.loci.map((locus) => <LocusCard key={locus.column} locus={locus} canEdit={canEdit} onDecide={onDecide} busy={busy} />)}
      </ul>
      {(open.length > 0 || showAll) && <h3>Values</h3>}
      {open.length === 0 && lociOpen.length === 0 && !showAll && <p className="lvl-ok-text">All values are clear. ✓</p>}
      <ul className="mapping-list">
        {shown.map((m) => <MappingRow key={m.key} mapping={m} canEdit={canEdit} onDecide={onDecide} busy={busy} />)}
      </ul>
    </div>
  )
}

function LocusCard({ locus, canEdit, onDecide, busy }: {
  locus: LocusPlan; canEdit: boolean; onDecide: (b: Record<string, unknown>) => void; busy: boolean
}) {
  const [symbol, setSymbol] = useState(locus.symbol)
  const [kind, setKind] = useState(locus.kind)
  const [inheritance, setInheritance] = useState(locus.inheritance)
  return (
    <li className={`mapping lvl-${locus.level}`}>
      <div className="mapping-raw"><span className="muted small">Column</span> <strong>{locus.column}</strong></div>
      <div className="mapping-choice row wrap">
        <label>Gene symbol<input value={symbol} onChange={(e) => setSymbol(e.target.value)} disabled={!canEdit || locus.existing} /></label>
        <label>Kind
          <select value={kind} onChange={(e) => setKind(e.target.value as LocusPlan['kind'])} disabled={!canEdit || locus.existing}>
            <option value="floxed">Floxed / knock-in allele (fl, +)</option>
            <option value="transgene">Transgene such as Cre (Tg, 0)</option>
          </select>
        </label>
        <label>Chromosome
          <select value={inheritance} onChange={(e) => setInheritance(e.target.value as LocusPlan['inheritance'])}
            disabled={!canEdit || locus.existing}>
            <option value="autosomal">Autosome (two copies in both sexes)</option>
            <option value="x_linked">X chromosome (males have one copy: a/Y)</option>
          </select>
        </label>
      </div>
      <p className="muted small mapping-note">{locus.note}</p>
      {canEdit && !locus.existing && (symbol !== locus.symbol || kind !== locus.kind
        || inheritance !== locus.inheritance || locus.level === 'confirm') && (
        <button type="button" disabled={busy}
          onClick={() => onDecide({ type: 'locus', column: locus.column, symbol, kind, inheritance })}>Confirm</button>
      )}
    </li>
  )
}

function MappingRow({ mapping: m, canEdit, onDecide, busy }: {
  mapping: Mapping; canEdit: boolean; onDecide: (b: Record<string, unknown>) => void; busy: boolean
}) {
  const [text, setText] = useState(m.value ?? '')
  const display = (value: string | null) =>
    m.options.find((o) => o.value === value)?.label ?? (value === null ? 'choose…' : value)
  return (
    <li className={`mapping lvl-${m.level}`}>
      <div className="mapping-raw">
        <span className="muted small">{m.label}</span> <code>{m.raw === '' ? '(blank)' : m.raw}</code>
        <span className="muted small"> · {m.count} row{m.count === 1 ? '' : 's'}</span>
      </div>
      <div className="mapping-choice">
        <span aria-hidden="true">→ </span>
        {canEdit && m.options.length > 0 ? (
          <select aria-label={`Meaning of ${m.raw}`} value={m.value ?? ''} disabled={busy}
            onChange={(e) => onDecide({ type: 'mapping', key: m.key, value: e.target.value })}>
            {m.value === null && <option value="">Choose…</option>}
            {m.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        ) : canEdit ? (
          <input aria-label={`Meaning of ${m.raw}`} value={text} onChange={(e) => setText(e.target.value)} />
        ) : <strong>{display(m.value)}</strong>}
      </div>
      {m.note && <p className="muted small mapping-note">{m.note}</p>}
      {canEdit && m.level === 'confirm' && (
        <button type="button" disabled={busy || m.needs_choice}
          onClick={() => m.options.length ? onDecide({ type: 'confirm_mapping', key: m.key })
            : onDecide({ type: 'mapping', key: m.key, value: text })}>
          Confirm
        </button>
      )}
    </li>
  )
}

// ── categories ─────────────────────────────────────────────────────────────

function Categories({ analysis: a }: { analysis: Analysis }) {
  const projects = Object.entries(a.categories.by_project)
  const genotypes = Object.entries(a.categories.by_genotype)
  return (
    <div className="card">
      <h2>2. How the mice sort</h2>
      <div className="category-grid">
        <div>
          <h3>By project</h3>
          <table className="mini-table">
            <thead><tr><th>Project</th><th>Alive</th><th>Exited</th></tr></thead>
            <tbody>
              {projects.map(([name, c]) => <tr key={name}><td>{name}</td><td>{c.alive}</td><td>{c.exited}</td></tr>)}
            </tbody>
          </table>
        </div>
        <div>
          <h3>Live mice by genotype</h3>
          <table className="mini-table">
            <tbody>
              {genotypes.map(([label, n]) => <tr key={label}><td><code>{label}</code></td><td>{n}</td></tr>)}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

function BulkConfirm({ analysis: a, canEdit, onDecide, busy }: {
  analysis: Analysis; canEdit: boolean; onDecide: (b: Record<string, unknown>) => void; busy: boolean
}) {
  const codes = Object.entries(a.open_issue_codes)
  if (!canEdit || codes.length === 0) return null
  return (
    <div className="card">
      <h2>3. Confirm in bulk</h2>
      <p className="muted small">Read a few examples in the list below first. Each button confirms that kind of item on
        every row that has it.</p>
      <div className="row wrap">
        {codes.map(([code, n]) => (
          <button key={code} type="button" className="secondary" disabled={busy}
            onClick={() => onDecide({ type: 'confirm_code', code })}>
            {ISSUE_LABELS[code] ?? code} ({n})
          </button>
        ))}
      </div>
    </div>
  )
}

// ── mice ───────────────────────────────────────────────────────────────────

type Filter = 'attention' | 'error' | 'confirm' | 'ok' | 'skipped' | 'all'

function MiceSection({ analysis: a, canEdit, onDecide, busy }: {
  analysis: Analysis; canEdit: boolean; onDecide: (b: Record<string, unknown>) => void; busy: boolean
}) {
  const [filter, setFilter] = useState<Filter>('attention')
  const [query, setQuery] = useState('')
  const rows = useMemo(() => a.mice.filter((m) => {
    if (query && !m.uid.toLowerCase().includes(query.toLowerCase())) return false
    if (filter === 'all') return true
    if (filter === 'attention') return m.level === 'error' || m.level === 'confirm'
    return m.level === filter
  }), [a.mice, filter, query])
  const groups = useMemo(() => {
    const out = new Map<string, MouseRow[]>()
    for (const m of rows) out.set(m.project, [...(out.get(m.project) ?? []), m])
    return [...out.entries()]
  }, [rows])
  const count = (level: Level) => a.mice.filter((m) => m.level === level).length
  const filters: [Filter, string][] = [
    ['attention', `Needs attention (${count('error') + count('confirm')})`], ['error', `To fix (${count('error')})`],
    ['confirm', `To confirm (${count('confirm')})`], ['ok', `Ready (${count('ok')})`],
    ['skipped', `Skipped (${count('skipped')})`], ['all', `All (${a.mice.length})`],
  ]
  return (
    <div className="card">
      <h2>4. Mice</h2>
      <div className="row wrap filters" role="group" aria-label="Filter mice">
        {filters.map(([value, label]) => (
          <button key={value} type="button" className={filter === value ? '' : 'secondary'}
            aria-pressed={filter === value} onClick={() => setFilter(value)}>{label}</button>
        ))}
        <label className="search"><span className="visually-hidden">Find a mouse</span>
          <input placeholder="Find mouse ID…" value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
      </div>
      {rows.length === 0 && <p className="muted">Nothing here.</p>}
      {groups.map(([project, mice]) => (
        <div key={project}>
          <h3 className="group-head">{project} <span className="muted">({mice.length})</span></h3>
          <ul className="review-list">
            {mice.map((m) => <MouseCard key={m.key} mouse={m} loci={a.loci} projects={a.projects}
              canEdit={canEdit} onDecide={onDecide} busy={busy} />)}
          </ul>
        </div>
      ))}
    </div>
  )
}

function Issues({ issues }: { issues: Issue[] }) {
  if (issues.length === 0) return null
  return (
    <ul className="issues">
      {issues.map((i) => (
        <li key={i.code + i.message} className={`issue lvl-${i.accepted ? 'ok' : i.level}`}>
          <span className="issue-tag">{i.accepted ? 'Confirmed' : i.level === 'error' ? 'Fix' : 'Check'}</span> {i.message}
        </li>
      ))}
    </ul>
  )
}

function MouseCard({ mouse: m, loci, projects, canEdit, onDecide, busy }: {
  mouse: MouseRow; loci: LocusPlan[]; projects: string[]; canEdit: boolean
  onDecide: (b: Record<string, unknown>) => void; busy: boolean
}) {
  const [editing, setEditing] = useState(false)
  const hasConfirm = m.issues.some((i) => i.level === 'confirm' && !i.accepted)
  const genotypeText = Object.entries(m.genotypes)
    .map(([symbol, v]) => `${symbol} ${v === '__pending__' ? 'pending' : v === '__untyped__' || v === null ? '—' : v}`)
    .join(' · ')
  return (
    <li className={`review-card lvl-${m.level}`}>
      <div className="row spread">
        <div>
          <p className="mouse-id">
            <strong>{m.uid}</strong>
            <span className="badge">{LEVEL_TEXT[m.level]}</span>
            <span>{m.sex === 'M' ? '♂ Male' : m.sex === 'F' ? '♀ Female' : 'Sex ?'}</span>
            <span className="muted">born {m.dob ?? '?'}</span>
            {m.cage && <span className="muted">cage {m.cage}</span>}
            <span className="muted">{m.status === 'alive' || m.status === 'moved' ? 'alive' : `${m.status} ${m.exit_date ?? ''}`}</span>
          </p>
          <p className="small"><code>{genotypeText}</code></p>
          <p className="muted small">
            Parents: {m.record.dad || '?'} × {m.record.mom || '?'} · sheet row{m.rows.length > 1 ? 's' : ''} {m.rows.join(', ')}
          </p>
        </div>
        {canEdit && (
          <div className="row wrap">
            {m.level !== 'skipped' && hasConfirm && m.level !== 'error' && (
              <button type="button" disabled={busy} onClick={() => onDecide({ type: 'row', key: m.key, action: 'confirm' })}>
                Confirm</button>
            )}
            {m.level !== 'skipped' && <button type="button" className="secondary" onClick={() => setEditing(!editing)}>
              {editing ? 'Close' : 'Edit'}</button>}
            <button type="button" className="secondary" disabled={busy}
              onClick={() => onDecide({ type: 'row', key: m.key, action: m.skip ? 'unskip' : 'skip' })}>
              {m.skip ? 'Include again' : 'Skip'}</button>
          </div>
        )}
      </div>
      <Issues issues={m.issues} />
      {editing && <MouseEdit mouse={m} loci={loci} projects={projects} busy={busy}
        onSave={(edits) => { onDecide({ type: 'row', key: m.key, action: 'edit', edits }); setEditing(false) }} />}
    </li>
  )
}

function MouseEdit({ mouse: m, loci, projects, busy, onSave }: {
  mouse: MouseRow; loci: LocusPlan[]; projects: string[]; busy: boolean; onSave: (edits: Record<string, unknown>) => void
}) {
  const r = m.record
  const [form, setForm] = useState({
    sex: m.sex ?? '', dob: m.dob ?? '', cage: r.cage ?? '', mom: r.mom ?? '', dad: r.dad ?? '',
    status: r.status ?? '', event_date: r.event_date ?? '', project: r.project ?? '',
  })
  const [genos, setGenos] = useState<Record<string, string>>({ ...r.genotypes })
  const set = (name: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [name]: e.target.value })
  const save = () => {
    const edits: Record<string, unknown> = {}
    for (const [k, v] of Object.entries(form)) if (v !== ((k === 'sex' ? m.sex : k === 'dob' ? m.dob : r[k]) ?? '')) edits[k] = v
    const changed = Object.fromEntries(Object.entries(genos).filter(([k, v]) => v !== (r.genotypes[k] ?? '')))
    if (Object.keys(changed).length) edits.genotypes = changed
    onSave(edits)
  }
  return (
    <div className="action-panel stack">
      <h3>Edit {m.uid}</h3>
      <p className="muted small">Changes apply to this import only; your spreadsheet isn’t modified.</p>
      <div className="edit-grid">
        <label>Sex<select value={form.sex} onChange={set('sex')}>
          <option value="">?</option><option value="M">Male</option><option value="F">Female</option></select></label>
        <label>Birth date<input type="date" value={form.dob} onChange={set('dob')} /></label>
        <label>Cage<input value={form.cage} onChange={set('cage')} /></label>
        <label>Mother ID<input value={form.mom} onChange={set('mom')} /></label>
        <label>Father ID<input value={form.dad} onChange={set('dad')} /></label>
        <label>Status<select value={form.status} onChange={set('status')}>
          {!STATUS_OPTIONS.some((o) => o.value.toLowerCase() === form.status.toLowerCase()) &&
            <option value={form.status}>{form.status || '(blank: alive)'}</option>}
          {STATUS_OPTIONS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select></label>
        <label>Exit date<input type="date" value={form.event_date} onChange={set('event_date')} /></label>
        <label>Project<input list={`projects-${m.uid}`} value={form.project} onChange={set('project')} />
          <datalist id={`projects-${m.uid}`}>{projects.map((p) => <option key={p} value={p} />)}</datalist></label>
        {loci.map((l) => (
          <label key={l.column}>{l.symbol} genotype
            <input value={genos[l.column] ?? ''} onChange={(e) => setGenos({ ...genos, [l.column]: e.target.value })}
              placeholder={l.kind === 'transgene' ? 'Cre+ / Cre- / Tg/0' : '+/+ / fl/+ / fl/fl'} />
          </label>
        ))}
      </div>
      <button type="button" onClick={save} disabled={busy}>Save changes</button>
    </div>
  )
}

// ── founders and pairs ─────────────────────────────────────────────────────

function FoundersSection({ founders, canEdit, onDecide, busy }: {
  founders: FounderRow[]; canEdit: boolean; onDecide: (b: Record<string, unknown>) => void; busy: boolean
}) {
  if (founders.length === 0) return null
  return (
    <div className="card">
      <h2>5. Founder parents</h2>
      <p className="muted small">These IDs appear as parents but have no row of their own. Skip one
        and the rest still import: its offspring come in but stay unlinked, and any breeding pair
        it belonged to is kept as history.</p>
      <ul className="review-list">
        {founders.map((f) => (
          <li key={f.key} className={`review-card lvl-${f.level}`}>
            <div className="row spread">
              <div>
                <p className="mouse-id"><strong>{f.uid}</strong><span>{f.sex === 'M' ? '♂ Male' : '♀ Female'}</span>
                  {f.wild_type && <span className="badge">untagged WT</span>}
                  <span className="muted">{f.projects.join(', ')}</span></p>
                <p className="small">{Object.entries(f.genotypes).map(([s, v]) => `${s} ${v}`).join(' · ') || 'No genotypes'}</p>
              </div>
              {canEdit && (
                <div className="row">
                  {f.level === 'confirm' && (
                    <button type="button" disabled={busy} onClick={() => onDecide({ type: 'row', key: f.key, action: 'confirm' })}>
                      Confirm</button>
                  )}
                  <button type="button" className="secondary" disabled={busy}
                    onClick={() => onDecide({ type: 'row', key: f.key, action: f.skip ? 'unskip' : 'skip' })}>
                    {f.skip ? 'Include' : 'Skip'}</button>
                </div>
              )}
            </div>
            <Issues issues={f.issues} />
          </li>
        ))}
      </ul>
    </div>
  )
}

function PairsSection({ pairs, canEdit, onDecide, busy }: {
  pairs: PairRow[]; canEdit: boolean; onDecide: (b: Record<string, unknown>) => void; busy: boolean
}) {
  if (pairs.length === 0) return null
  return (
    <div className="card">
      <h2>6. Breeding pairs</h2>
      <ul className="review-list">
        {pairs.map((p) => <PairCard key={p.key} pair={p} canEdit={canEdit} onDecide={onDecide} busy={busy} />)}
      </ul>
    </div>
  )
}

function PairCard({ pair: p, canEdit, onDecide, busy }: {
  pair: PairRow; canEdit: boolean; onDecide: (b: Record<string, unknown>) => void; busy: boolean
}) {
  const [editing, setEditing] = useState(false)
  const [paired, setPaired] = useState(p.setup_date ?? '')
  const [weaned, setWeaned] = useState(p.litter_plan?.weaned_on ?? '')
  const save = () => {
    const edits: Record<string, string> = { date_paired: paired }
    if (p.litter_plan) edits.date_weaned = weaned
    onDecide({ type: 'row', key: p.key, action: 'edit', edits })
    setEditing(false)
  }
  return (
          <li className={`review-card lvl-${p.level}`}>
            <div className="row spread">
              <div>
                <p className="mouse-id"><strong>{p.cage || '(no cage)'}</strong><span className="badge">{LEVEL_TEXT[p.level]}</span>
                  <span>♀ {p.dam || '?'} × ♂ {p.sire || '?'}</span><span className="muted">{p.project}</span></p>
                <p className="muted small">
                  {p.setup_date ? `Paired ${p.setup_date}` : 'No pairing date'}{p.litter && ` · ${p.litter}`}
                  {p.sire_stay && ` · ♂ ${p.sire} here ${p.sire_stay.joined ?? '?'} to ${p.sire_stay.left ?? 'now'}`}
                  {p.litter_plan && p.litter_plan.pups.length > 0 && ` · pups in sheet: ${p.litter_plan.pups.join(', ')}`}
                </p>
                {p.level === 'history' && <p className="small">Kept for reference, not imported as a mating: {p.reason}.</p>}
                {p.notes && <p className="muted small">Note: {p.notes}</p>}
              </div>
              {canEdit && (
                <div className="row wrap">
                  {p.level === 'confirm' && (
                    <button type="button" disabled={busy} onClick={() => onDecide({ type: 'row', key: p.key, action: 'confirm' })}>
                      Confirm</button>
                  )}
                  {p.level !== 'history' && !p.skip && (
                    <button type="button" className="secondary" disabled={busy} onClick={() => setEditing(!editing)}>
                      Edit dates</button>
                  )}
                  {(p.level === 'error' || p.skip) && (
                    <button type="button" className="secondary" disabled={busy}
                      onClick={() => onDecide({ type: 'row', key: p.key, action: p.skip ? 'unskip' : 'skip' })}>
                      {p.skip ? 'Include again' : 'Skip'}</button>
                  )}
                </div>
              )}
            </div>
            {editing && (
              <form className="row wrap" onSubmit={(e) => { e.preventDefault(); save() }}>
                <label>Paired on<input type="date" value={paired} onChange={(e) => setPaired(e.target.value)} required /></label>
                {p.litter_plan && (
                  <label>Weaned on<input type="date" value={weaned} onChange={(e) => setWeaned(e.target.value)} /></label>
                )}
                <button type="submit" disabled={busy}>Save</button>
              </form>
            )}
            <Issues issues={p.issues} />
          </li>
  )
}

function Committed({ batch }: { batch: Batch }) {
  const r = batch.result as Record<string, number | string[]>
  const list = (v: unknown) => (Array.isArray(v) ? v.length : v)
  return (
    <section className="stack">
      <div className="page-head"><h1>Imported: {batch.filename}</h1><span className="badge ok">committed</span></div>
      <div className="card">
        <ul className="plan-list">
          <li><strong>{String(r.mice)}</strong> mice ({String(r.alive)} alive, {String(r.exited)} exited) and
            <strong> {String(r.founders)}</strong> founders</li>
          <li><strong>{String(r.genotypes)}</strong> genotypes, <strong>{String(r.pending_genotypes)}</strong> waiting
            for re-genotyping</li>
          <li><strong>{String(list(r.matings))}</strong> matings, <strong>{String(r.litters ?? 0)}</strong> litters</li>
          <li><strong>{String(list(r.cages_created))}</strong> cages created, <strong>{String(list(r.cages_closed))}</strong> closed</li>
          {Array.isArray(r.skipped) && r.skipped.length > 0 && <li>Skipped: {r.skipped.join(', ')}</li>}
        </ul>
        <div className="row wrap">
          <Link to="/" className="button-link">See today’s tasks</Link>
          <Link to="/cages" className="button-link secondary">See cages</Link>
        </div>
      </div>
    </section>
  )
}
