// Line Explorer: ask where a Cre or other driver line is active, and get an answer whose every
// claim links to the MGI record or paper it came from. Only the typed question leaves the app.

import { useState } from 'react'
import { api, ApiError, type LineAnswer } from '../api'
import { useSession } from '../session'

const EXAMPLES = ['Vil1-cre', 'Myh6-cre/Esr1*', 'Alb-cre', 'Lyz2-cre', 'Nes-cre']

export default function LineExplorer() {
  // The lab goes with every request, as on every other page: an account in more than one lab
  // leaves the server unable to pick one, and the request is refused.
  const { lab } = useSession()
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState<LineAnswer | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function ask(text: string) {
    const trimmed = text.trim()
    if (!trimmed || busy || !lab) return
    setBusy(true)
    setError('')
    try {
      setResult(await api<LineAnswer>('/api/line-explorer/', { method: 'POST', body: { question: trimmed, lab: lab.id } }))
    } catch (err) {
      setResult(null)
      setError(err instanceof ApiError ? err.message : 'Could not reach the assistant.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="line-explorer">
      <h1>Line Explorer{lab ? ` · ${lab.name}` : ''}</h1>
      <p className="lede">
        Where is a driver line active? Answers come from MGI&rsquo;s curated recombinase records and
        PubMed. Every claim is linked to its source, and anything the sources don&rsquo;t support is
        marked. Treat it as a reading aid, not as advice about your experiment.
      </p>

      <form
        onSubmit={(event) => {
          event.preventDefault()
          void ask(question)
        }}
      >
        <label htmlFor="line-question">Line or question</label>
        <div className="ask-row">
          <input
            id="line-question"
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            placeholder="Vil1-cre, or: is Vil1-cre active outside the gut?"
            maxLength={300}
          />
          <button type="submit" disabled={busy || !question.trim()}>
            {busy ? 'Searching…' : 'Ask'}
          </button>
        </div>
        <p className="muted small">
          Your question is sent to Claude on AWS Bedrock and to the public literature search. The app
          never attaches anything from your colony — so keep mouse IDs, cage numbers and unpublished
          work out of the box.
        </p>
      </form>

      <div className="examples">
        <span>Try:</span>
        {EXAMPLES.map((example) => (
          <button
            key={example}
            type="button"
            className="chip"
            disabled={busy}
            onClick={() => {
              setQuestion(example)
              void ask(example)
            }}
          >
            {example}
          </button>
        ))}
      </div>

      {error && <p className="error" role="alert">{error}</p>}
      {busy && <p className="muted">Reading MGI and PubMed. This usually takes under a minute.</p>}
      {result && <Answer result={result} />}
    </section>
  )
}

// A citation chip links straight to the record it names, so a reader can check it.
function Cite({ id, sources }: { id: string; sources: LineAnswer['sources'] }) {
  const allele = sources.alleles.find((a) => a.mgi_id === id)
  const href = allele ? allele.url : `https://pubmed.ncbi.nlm.nih.gov/${id.replace('PMID:', '')}/`
  const label = allele ? allele.symbol : id
  return (
    <a className="cite" href={href} target="_blank" rel="noreferrer noopener" title={id}>
      {label}
    </a>
  )
}

function Claims({ items, sources }: { items: LineAnswer['answer']['activity']; sources: LineAnswer['sources'] }) {
  if (!items.length) return <p className="muted">Nothing found on this.</p>
  return (
    <ul className="claims">
      {items.map((claim, index) => (
        <li key={index} className={claim.supported ? '' : 'unsupported'}>
          <span>{claim.statement}</span>{' '}
          {claim.citations.map((id) => (
            <Cite key={id} id={id} sources={sources} />
          ))}
          {!claim.supported && <em className="warn"> — unverified, no source backed this</em>}
        </li>
      ))}
    </ul>
  )
}

function Answer({ result }: { result: LineAnswer }) {
  const { answer, sources, flagged_citations: flagged } = result
  return (
    <article className="answer">
      <h2>{answer.line}</h2>
      <p className="summary">{answer.summary}</p>

      {flagged.length > 0 && (
        <div className="flagged" role="alert">
          <strong>{flagged.length} citation{flagged.length > 1 ? 's were' : ' was'} removed</strong>
          <p>The assistant named sources that its searches never returned. Those claims are marked
            unverified above. Read the rest with extra care.</p>
          <ul>{flagged.map((note, index) => <li key={index}>{note}</li>)}</ul>
        </div>
      )}

      <h3>Where activity is reported</h3>
      <Claims items={answer.activity} sources={sources} />

      <h3>Caveats</h3>
      <Claims items={answer.caveats} sources={sources} />

      {answer.gaps.length > 0 && (
        <>
          <h3>Not settled by these sources</h3>
          <ul className="gaps">{answer.gaps.map((gap, index) => <li key={index}>{gap}</li>)}</ul>
        </>
      )}

      <AlleleTable alleles={sources.alleles} />
      <Papers papers={sources.papers} picks={answer.key_papers} />

      <p className="provenance">
        {result.model} · {result.searches.length} search{result.searches.length === 1 ? '' : 'es'} ·{' '}
        {result.tokens.input + result.tokens.output} tokens · {result.cached ? 'cached answer' : `${result.seconds}s`}
      </p>
    </article>
  )
}

// Straight from MGI, unchanged by the model: what the curators recorded.
function AlleleTable({ alleles }: { alleles: LineAnswer['sources']['alleles'] }) {
  if (!alleles.length) return null
  return (
    <>
      <h3>MGI records ({alleles.length})</h3>
      <p className="muted small">
        Direct from MGI, not written by the assistant. &ldquo;Absent&rdquo; means assayed with no
        activity found; a system that is listed in neither column was not assayed.
      </p>
      <table className="alleles">
        <thead>
          <tr><th>Allele</th><th>Activity detected</th><th>Assayed, none found</th><th>Lines</th></tr>
        </thead>
        <tbody>
          {alleles.map((allele) => (
            <tr key={allele.mgi_id}>
              <td>
                <a href={allele.url} target="_blank" rel="noreferrer noopener">{allele.symbol}</a>
                <span className="muted small"> {allele.mgi_id}</span>
              </td>
              <td>{allele.detected_in.join(', ') || <span className="muted">not recorded</span>}</td>
              <td>{allele.absent_in.join(', ') || <span className="muted">—</span>}</td>
              <td>
                {allele.imsr_strains.length > 0 ? (
                  <a href={allele.imsr_url} target="_blank" rel="noreferrer noopener">
                    {allele.imsr_strains.length} in IMSR
                  </a>
                ) : <span className="muted">—</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}

function Papers({ papers, picks }: {
  papers: LineAnswer['sources']['papers']
  picks: LineAnswer['answer']['key_papers']
}) {
  if (!papers.length) return null
  const why = new Map(picks.map((pick) => [pick.pmid, pick.why]))
  const ordered = [...papers].sort((a, b) => Number(why.has(b.pmid)) - Number(why.has(a.pmid)))
  return (
    <>
      <h3>Papers found ({papers.length})</h3>
      <ul className="papers">
        {ordered.map((paper) => (
          <li key={paper.pmid} className={why.has(paper.pmid) ? 'picked' : ''}>
            <a href={paper.url} target="_blank" rel="noreferrer noopener">{paper.title}</a>
            <div className="muted small">
              {paper.authors} · {paper.journal} {paper.year} · cited {paper.cited_by}×
            </div>
            {why.get(paper.pmid) && <div className="why">{why.get(paper.pmid)}</div>}
          </li>
        ))}
      </ul>
    </>
  )
}
