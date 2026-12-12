// Strain Finder: who will sell you a line, whether this lab already has it, and where to look next.
//
// The order on screen is deliberate. "Already here" comes first because it is the answer that saves
// the most money and nobody checks it. Repositories come second, with what you would actually
// receive. Link-outs come last, because IMSR has no API we may query (external_sources/SOURCES.md).

import { useCallback, useEffect, useState } from 'react'
import {
  api, ApiError, withParams,
  type Page, type RepositoryProduct, type StrainSearch, type Stock, type WishListEntry,
} from '../../api'
import { useSession } from '../../session'
import WishList from './WishList'

const EXAMPLES = ['Mfn2', 'Vil1-cre', 'Trp53', 'Alb-Cre']

export default function StrainFinder() {
  const { lab, canWrite } = useSession()
  const [query, setQuery] = useState('')
  const [result, setResult] = useState<StrainSearch | null>(null)
  const [wishes, setWishes] = useState<WishListEntry[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const loadWishes = useCallback(async () => {
    if (!lab) return
    try {
      const page = await api<Page<WishListEntry>>(withParams('/api/wish-list/', { lab: lab.id }))
      setWishes(page.results)
    } catch {
      /* the wish list is a side panel; a failure here must not hide a search result */
    }
  }, [lab])

  useEffect(() => { void loadWishes() }, [loadWishes])

  async function search(text: string) {
    if (!lab || !text.trim()) return
    setBusy(true)
    setError('')
    try {
      setResult(await api<StrainSearch>(withParams('/api/strain-finder/', { q: text, lab: lab.id })))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'The search could not be run.')
      setResult(null)
    } finally {
      setBusy(false)
    }
  }

  async function addToWishList(product: RepositoryProduct) {
    if (!lab || !result) return
    try {
      await api('/api/wish-list/', {
        method: 'POST',
        body: {
          lab: lab.id, symbol: result.gene_symbol, allele_name: product.allele_name,
          mgi_id: product.mgi_id, repository: product.repository, order_url: product.order_url,
          form: product.kind_label,
        },
      })
      await loadWishes()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Could not save that to the wish list.')
    }
  }

  const saved = new Set(wishes.map((w) => `${w.symbol}|${w.allele_name}|${w.repository}`))

  return (
    <section className="finder">
      <h1>Strain Finder{lab ? ` · ${lab.name}` : ''}</h1>
      <p className="muted">
        Search a gene, allele or driver. This checks your own colony first, then asks the sources
        that cover {lab?.species_info.plural ?? 'this species'}.
      </p>

      <form
        className="ask"
        onSubmit={(event) => { event.preventDefault(); void search(query) }}
      >
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Mfn2, Vil1-cre, tm1a(EUCOMM)Wtsi…"
          aria-label="Gene, allele or line name"
        />
        <button type="submit" disabled={busy || !query.trim()}>{busy ? 'Searching…' : 'Search'}</button>
      </form>
      <p className="chips">
        {EXAMPLES.map((example) => (
          <button key={example} type="button" className="chip"
                  onClick={() => { setQuery(example); void search(example) }}>
            {example}
          </button>
        ))}
      </p>
      <p className="warn-note">
        Only what you type is sent outside. Your colony records never leave the app.
      </p>

      {error && <p className="error">{error}</p>}
      {result && <Results result={result} saved={saved} canWrite={canWrite} onSave={addToWishList} />}

      <WishList entries={wishes} canWrite={canWrite} onChanged={loadWishes} />
    </section>
  )
}

function Stocks({ stocks, query }: { stocks: Stock[]; query: string }) {
  if (stocks.length === 0) {
    return (
      <p className="muted">
        No stock number for “{query}” in MGI's report. That report only covers alleles annotated to
        a disease model, so this means <em>not in that report</em> — not that no repository holds
        it. Check IMSR below.
      </p>
    )
  }
  const byRepository = new Map<string, Stock[]>()
  for (const stock of stocks) {
    byRepository.set(stock.repository_name, [...(byRepository.get(stock.repository_name) ?? []), stock])
  }
  return (
    <>
      <ul className="plain">
        {[...byRepository].map(([name, held]) => (
          <li key={name}>
            <strong>{name}</strong>
            <div className="stock-ids">
              {held.map((stock) => (
                <a key={stock.full_id} className="stock" href={stock.url}
                   target="_blank" rel="noreferrer">{stock.full_id}</a>
              ))}
            </div>
          </li>
        ))}
      </ul>
      <p className="muted small">
        Stock numbers come from MGI's published report (CC BY 4.0), which sources them from IMSR.
        Check availability and price with the repository itself.
      </p>
    </>
  )
}

function Results({ result, saved, canWrite, onSave }: {
  result: StrainSearch
  saved: Set<string>
  canWrite: boolean
  onSave: (product: RepositoryProduct) => void
}) {
  const { strains, loci } = result.in_colony
  return (
    <div className="results">
      {result.problems.map((problem) => <p key={problem} className="warn">{problem}</p>)}
      {result.not_covered.map((line) => <p key={line} className="warn">{line}</p>)}

      {result.gene && (
        <>
          <h2>The gene</h2>
          <p>
            <a href={result.gene.url} target="_blank" rel="noreferrer">
              <strong>{result.gene.symbol}</strong>
            </a>{' '}
            <span className="muted">RGD:{result.gene.rgd_id}</span>
            {result.gene.name && <> — {result.gene.name}</>}
          </p>
          {result.gene.description && <p className="muted small">{result.gene.description}</p>}
        </>
      )}

      <h2>Already in this colony</h2>
      {strains.length === 0 && loci.length === 0 ? (
        <p className="muted">
          Nothing in your records mentions “{result.query}”. That is not proof you don't have it —
          it only means no strain or locus is named that way here.
        </p>
      ) : (
        <ul className="plain">
          {strains.map((strain) => (
            <li key={`s${strain.id}`}>
              <strong>{strain.common_name || strain.name}</strong>
              {strain.common_name && <span className="muted"> — {strain.name}</span>}
              <span className="badge">{strain.mice} alive</span>
              {strain.background && <span className="muted"> · {strain.background}</span>}
            </li>
          ))}
          {loci.map((locus) => (
            <li key={`l${locus.id}`}>
              <span className="muted">locus</span> <strong>{locus.symbol}</strong>
              {locus.label && locus.label !== locus.symbol && <span className="muted"> ({locus.label})</span>}
            </li>
          ))}
        </ul>
      )}

      <h2>Stock numbers</h2>
      <Stocks stocks={result.stocks} query={result.query} />

      <h2>Where you could get it</h2>
      {result.repositories.length === 0 ? (
        <p className="muted">
          The IMPC has no orderable product for <strong>{result.gene_symbol}</strong>. The IMPC only
          covers lines its own programmes made, so check IMSR below — most lab-made lines are there.
        </p>
      ) : (
        <table className="sample-table">
          <thead>
            <tr>
              <th>Allele</th><th>What you receive</th><th>Repository</th><th>Background</th><th></th>
            </tr>
          </thead>
          <tbody>
            {result.repositories.map((product, index) => {
              const key = `${result.gene_symbol}|${product.allele_name}|${product.repository}`
              return (
                <tr key={`${key}${index}`}>
                  <td>
                    <strong>{product.allele_name}</strong>
                    {product.allele_description && (
                      <div className="muted small">{product.allele_description}</div>
                    )}
                  </td>
                  <td className={product.kind === 'mouse' ? 'ok' : 'warn-text'}>{product.kind_label}</td>
                  <td>
                    {product.order_url
                      ? <a href={product.order_url} target="_blank" rel="noreferrer">{product.repository}</a>
                      : product.repository}
                    {product.production_centre && (
                      <div className="muted small">made at {product.production_centre}</div>
                    )}
                  </td>
                  <td className="muted">{product.background || '—'}</td>
                  <td>
                    {canWrite && (
                      <button type="button" className="quiet" disabled={saved.has(key)}
                              onClick={() => onSave(product)}>
                        {saved.has(key) ? 'On the list' : 'Add to wish list'}
                      </button>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}

      {result.drivers.length > 0 && (
        <>
          <h2>Matching recombinase drivers (MGI)</h2>
          <ul className="plain">
            {result.drivers.map((driver) => (
              <li key={driver.mgi_id}>
                <a href={driver.url} target="_blank" rel="noreferrer"><strong>{driver.symbol}</strong></a>
                <span className="muted"> {driver.mgi_id}</span>
                {driver.detected_in.length > 0 && (
                  <div className="muted small">active in: {driver.detected_in.join(', ')}</div>
                )}
              </li>
            ))}
          </ul>
        </>
      )}

      <h2>Look it up yourself</h2>
      <ul className="plain">
        {result.elsewhere.map((link) => (
          <li key={link.name}>
            <a href={link.url} target="_blank" rel="noreferrer">{link.name}</a>
            <span className="muted"> — {link.what}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
