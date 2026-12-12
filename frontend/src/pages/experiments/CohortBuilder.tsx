// Pick eligible animals, propose a split, show it, and only write it when the person says so.
// The seed is on screen throughout: a split nobody can reproduce is not a randomization.

import { useState, type FormEvent } from 'react'
import { api, ApiError, type CohortPlan, type Experiment } from '../../api'
import { useSession } from '../../session'

function freshSeed() {
  return `${new Date().toISOString().slice(0, 10)}-${Math.random().toString(36).slice(2, 7)}`
}

export default function CohortBuilder({ study, onCommitted }: {
  study: Experiment
  onCommitted: () => void
}) {
  const { lab } = useSession()
  const [seed, setSeed] = useState(freshSeed)
  const [sex, setSex] = useState('')
  const [minAge, setMinAge] = useState('')
  const [maxAge, setMaxAge] = useState('')
  const [perGroup, setPerGroup] = useState('')
  const [balanceSex, setBalanceSex] = useState(true)
  const [balanceLitter, setBalanceLitter] = useState(false)
  const [byWeight, setByWeight] = useState(false)
  const [plan, setPlan] = useState<CohortPlan | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  function body() {
    const balance: string[] = []
    if (balanceSex) balance.push('sex')
    if (balanceLitter) balance.push('litter')
    return {
      lab: lab?.id,
      seed: seed.trim(),
      sex,
      min_age_days: minAge ? Number(minAge) : null,
      max_age_days: maxAge ? Number(maxAge) : null,
      per_group: perGroup ? Number(perGroup) : null,
      balance_by: balance,
      by_weight: byWeight,
    }
  }

  async function propose(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      setPlan(await api<CohortPlan>(`/api/experiments/${study.id}/plan-cohort/`,
                                    { method: 'POST', body: body() }))
    } catch (err) {
      setPlan(null)
      setError(err instanceof ApiError ? err.message : 'Could not build a cohort.')
    } finally {
      setBusy(false)
    }
  }

  async function confirm() {
    if (!plan) return
    setBusy(true)
    setError('')
    try {
      await api(`/api/experiments/${study.id}/commit-cohort/`,
                { method: 'POST', body: { ...plan, lab: lab?.id } })
      onCommitted()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not assign the cohort.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="cohort-builder">
      <form onSubmit={propose}>
        <div className="filters">
          <label>Sex
            <select value={sex} onChange={(e) => setSex(e.target.value)}>
              <option value="">Any</option>
              <option value="F">Female</option>
              <option value="M">Male</option>
            </select>
          </label>
          <label>Youngest (days)
            <input type="number" min={0} value={minAge} onChange={(e) => setMinAge(e.target.value)} />
          </label>
          <label>Oldest (days)
            <input type="number" min={0} value={maxAge} onChange={(e) => setMaxAge(e.target.value)} />
          </label>
          <label>Per group
            <input type="number" min={1} value={perGroup}
                   onChange={(e) => setPerGroup(e.target.value)} placeholder="target n" />
          </label>
        </div>

        <fieldset className="balance">
          <legend>Balance across groups</legend>
          <label><input type="checkbox" checked={balanceSex}
                        onChange={(e) => setBalanceSex(e.target.checked)} /> Sex</label>
          <label><input type="checkbox" checked={balanceLitter}
                        onChange={(e) => setBalanceLitter(e.target.checked)} /> Litter</label>
          <label><input type="checkbox" checked={byWeight}
                        onChange={(e) => setByWeight(e.target.checked)} /> Weight</label>
        </fieldset>

        <label className="seed-row">Seed
          <input value={seed} onChange={(e) => setSeed(e.target.value)} maxLength={40} />
          <button type="button" className="quiet" onClick={() => setSeed(freshSeed())}>New seed</button>
        </label>
        <p className="muted small">
          The seed is saved with the study. The same animals, groups and seed give the same split,
          so the method can be written honestly and checked later.
        </p>

        <button type="submit" disabled={busy || !seed.trim()}>
          {busy ? 'Working…' : 'Propose a split'}
        </button>
      </form>

      {error && <p className="error" role="alert">{error}</p>}
      {plan && <Proposal plan={plan} busy={busy} onConfirm={confirm} />}
    </div>
  )
}

function Proposal({ plan, busy, onConfirm }: {
  plan: CohortPlan
  busy: boolean
  onConfirm: () => void
}) {
  const total = plan.groups.reduce((sum, entry) => sum + entry.mice.length, 0)
  const blocked = plan.not_used.filter((c) => !c.eligible)

  return (
    <div className="proposal">
      <h3>Proposed split — nothing is assigned yet</h3>

      {plan.warnings.length > 0 && (
        <ul className="warnings">
          {plan.warnings.map((warning, index) => <li key={index}>{warning}</li>)}
        </ul>
      )}

      <div className="group-cards">
        {plan.groups.map((entry) => (
          <div key={entry.group} className="group-card">
            <h4>{entry.label} <span className="muted">n={entry.mice.length}</span></h4>
            {entry.mean_weight_g !== null && (
              <div className="muted small">mean {entry.mean_weight_g} g</div>
            )}
            <ul>
              {entry.mice.map((mouse) => (
                <li key={mouse.mouse}>
                  {mouse.uid} <span className="muted small">
                    {mouse.sex}{mouse.age_days !== null && ` · ${mouse.age_days} d`}
                    {mouse.weight_g !== null && ` · ${mouse.weight_g} g`}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>

      {blocked.length > 0 && (
        <details className="blocked">
          <summary>{blocked.length} animal{blocked.length === 1 ? '' : 's'} could not be used</summary>
          <ul>
            {blocked.map((mouse) => (
              <li key={mouse.mouse}>{mouse.uid} — {mouse.problems.join('; ')}</li>
            ))}
          </ul>
        </details>
      )}

      <div className="confirm">
        <button type="button" onClick={onConfirm} disabled={busy || total === 0}>
          {busy ? 'Assigning…' : `Assign these ${total} animals`}
        </button>
        <span className="muted small">
          seed <code>{plan.seed}</code>
          {plan.balance_by.length > 0 && ` · balanced by ${plan.balance_by.join(', ')}`}
        </span>
      </div>
    </div>
  )
}
