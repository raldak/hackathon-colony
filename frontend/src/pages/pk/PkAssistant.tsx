// PK assistant: what has been published about dosing a compound in mice, every number cited,
// and a dose-group draft a person confirms.
//
// The screen is built around one rule: nothing here is an approval. A claim with no surviving
// citation is shown as unverified rather than hidden, the draft is clearly a proposal, and saving
// it is a separate, deliberate act on a study the person picks.

import { useEffect, useRef, useState } from 'react'
import { api, ApiError, type PkResult } from '../../api'
import { useSession } from '../../session'
import Answer from './Answer'
import DraftGroups from './DraftGroups'

const EXAMPLES = ['metformin', 'tamoxifen', 'rapamycin', 'doxycycline']

// A lookup reads PubChem, ChEMBL and a dozen PubMed searches, and takes two to four minutes.
// A button that says "Reading the literature…" for four minutes reads as a hung page, so the
// wait says what is happening and how long it has been going. These are the stages the assistant
// actually works through, timed from live runs; they are a description of the work, not progress
// reported by the server, which is why none of them claims a percentage.
const STAGES = [
  { at: 0, text: 'Looking the compound up in PubChem…' },
  { at: 15, text: 'Checking its development status in ChEMBL…' },
  { at: 35, text: 'Searching PubMed for published dosing…' },
  { at: 80, text: 'Still searching — pharmacokinetics papers are scattered across decades.' },
  { at: 140, text: 'Reading what it found and checking every citation…' },
  { at: 200, text: 'Nearly there. Long lookups usually finish around four minutes.' },
]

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
          {busy ? 'Reading…' : 'Look it up'}
        </button>
      </form>
      {busy && <Waiting compound={compound} />}
      <p className="chips">
        {EXAMPLES.map((example) => (
          <button key={example} type="button" className="chip"
                  onClick={() => { setCompound(example); void ask(example) }}>
            {example}
          </button>
        ))}
      </p>

      {/* Standing facts about what this tool is, not a warning that something went wrong. Styled
          as a quiet note so it stays readable on every visit instead of being tuned out. */}
      <div className="scope-note">
        <h2>What this is</h2>
        <dl>
          <dt>Not an approval</dt>
          <dd>
            Everything below is a summary of published literature. Your IACUC protocol decides
            what may be given, by what route, and in what volume. A person checks every number
            before any animal is dosed.
          </dd>
          <dt>Nothing of yours is sent out</dt>
          <dd>Only the compound name leaves the app. Your colony records never do.</dd>
        </dl>
      </div>

      {error && <p className="error" role="alert">{error}</p>}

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

// Elapsed time and what it is doing. Nothing here is faked: the clock is real, and the stage is
// chosen by how long it has been going, which is all the client can honestly know.
function Waiting({ compound }: { compound: string }) {
  const [seconds, setSeconds] = useState(0)
  const started = useRef(Date.now())

  useEffect(() => {
    started.current = Date.now()
    setSeconds(0)
    const tick = setInterval(
      () => setSeconds(Math.floor((Date.now() - started.current) / 1000)), 1000)
    return () => clearInterval(tick)
  }, [compound])

  const stage = [...STAGES].reverse().find((s) => seconds >= s.at) ?? STAGES[0]
  const minutes = Math.floor(seconds / 60)
  const clock = minutes > 0 ? `${minutes}m ${String(seconds % 60).padStart(2, '0')}s` : `${seconds}s`

  return (
    <div className="waiting" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      <span className="waiting-text">
        <strong>{stage.text}</strong>
        <span className="muted small">
          {clock} so far. This one is slow on purpose — it reads the papers rather than
          recalling them, and you can leave the tab open.
        </span>
      </span>
    </div>
  )
}
