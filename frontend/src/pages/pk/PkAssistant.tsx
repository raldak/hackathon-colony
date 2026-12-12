// PK assistant: what has been published about dosing a compound in mice, every number cited,
// and a dose-group draft a person confirms.
//
// The screen is built around one rule: nothing here is an approval. A claim with no surviving
// citation is shown as unverified rather than hidden, the draft is clearly a proposal, and saving
// it is a separate, deliberate act on a study the person picks.

import { useState } from 'react'
import { api, ApiError, type PkResult } from '../../api'
import { useSession } from '../../session'
import Answer from './Answer'
import DraftGroups from './DraftGroups'

const EXAMPLES = ['metformin', 'tamoxifen', 'rapamycin', 'doxycycline']

export default function PkAssistant() {
  const { lab } = useSession()
  const [compound, setCompound] = useState('')
  const [result, setResult] = useState<PkResult | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function ask(name: string) {
    if (!lab || !name.trim()) return
    setBusy(true)
    setError('')
    setResult(null)
    try {
      setResult(await api<PkResult>('/api/pk-assistant/', {
        method: 'POST', body: { compound: name, lab: lab.id },
      }))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'The assistant could not be reached.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="pk">
      <h1>PK assistant{lab ? ` · ${lab.name}` : ''}</h1>
      <p className="muted">
        Published mouse pharmacokinetics and dosing for one compound, from PubChem, ChEMBL and
        PubMed. Every number carries the paper it came from.
      </p>

      <form className="ask" onSubmit={(event) => { event.preventDefault(); void ask(compound) }}>
        <input
          value={compound}
          onChange={(event) => setCompound(event.target.value)}
          placeholder="metformin, tamoxifen, a research code…"
          aria-label="Compound name"
        />
        <button type="submit" disabled={busy || !compound.trim()}>
          {busy ? 'Reading the literature…' : 'Look it up'}
        </button>
      </form>
      <p className="chips">
        {EXAMPLES.map((example) => (
          <button key={example} type="button" className="chip"
                  onClick={() => { setCompound(example); void ask(example) }}>
            {example}
          </button>
        ))}
      </p>

      <p className="danger-note">
        <strong>Not an approval.</strong> Everything below is a summary of published literature.
        Your IACUC protocol decides what may be given, by what route, and in what volume. A person
        checks every number before any animal is dosed.
      </p>
      <p className="warn-note">
        Only the compound name is sent outside. Your colony records never leave the app.
      </p>

      {busy && <p className="muted">This takes a couple of minutes: it is reading papers, not guessing.</p>}
      {error && <p className="error">{error}</p>}

      {result && (
        <>
          {result.flagged_citations.length > 0 && (
            <div className="warn">
              <strong>{result.flagged_citations.length} citation(s) removed</strong> because no source
              returned them. The claims they supported are marked unverified below.
            </div>
          )}
          <Answer answer={result.answer} />
          <DraftGroups draft={result.draft} labId={lab?.id ?? 0} />
          <p className="muted small run-note">
            {result.cached ? 'From an earlier run today. ' : ''}
            {result.searches.length} searches · {result.seconds}s · {result.model}
          </p>
        </>
      )}
    </section>
  )
}
