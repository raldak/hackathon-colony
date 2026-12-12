// The literature answer. Every claim shows what it rests on; a claim whose citations did not
// survive the grounding check is shown struck through rather than quietly dropped, because a
// researcher needs to know the assistant said something it could not support.

import type { CitedClaim, PkAnswer, PkDose, PkParameter } from '../../api'

export function Cite({ id }: { id: string }) {
  let href = '#'
  if (id.startsWith('PMID:')) href = `https://pubmed.ncbi.nlm.nih.gov/${id.slice(5)}/`
  else if (id.startsWith('CID:')) href = `https://pubchem.ncbi.nlm.nih.gov/compound/${id.slice(4)}`
  else if (id.startsWith('CHEMBL')) href = `https://www.ebi.ac.uk/chembl/web_components/explore/compound/${id}`
  else if (id.startsWith('MGI:')) href = `https://www.informatics.jax.org/allele/${id}`
  return (
    <a className="cite" href={href} target="_blank" rel="noreferrer noopener" title={id}>{id}</a>
  )
}

function Cites({ ids }: { ids: string[] }) {
  if (!ids.length) return <span className="unverified">unverified</span>
  return <>{ids.map((id) => <Cite key={id} id={id} />)}</>
}

function Claims({ items }: { items: CitedClaim[] }) {
  if (!items.length) return <p className="muted">Nothing found on this.</p>
  return (
    <ul className="claims">
      {items.map((claim, index) => (
        <li key={index} className={claim.supported === false ? 'unsupported' : ''}>
          <span>{claim.statement}</span> <Cites ids={claim.citations} />
        </li>
      ))}
    </ul>
  )
}

function Doses({ doses }: { doses: PkDose[] }) {
  if (!doses.length) return <p className="muted">No published dose was found in these searches.</p>
  return (
    <table className="sample-table">
      <thead>
        <tr><th>Dose</th><th>Species</th><th>Route</th><th>Vehicle</th><th>Reported</th><th>Source</th></tr>
      </thead>
      <tbody>
        {doses.map((dose, index) => (
          <tr key={index} className={dose.supported === false ? 'unsupported' : ''}>
            <td><strong>{dose.statement}</strong>
              {dose.purpose && <div className="muted small">{dose.purpose}</div>}
            </td>
            <td className={/mouse|mice|murine/i.test(dose.species) ? '' : 'warn-text'}>
              {dose.species}
              {dose.strain && <div className="muted small">{dose.strain}</div>}
            </td>
            <td>{dose.route}</td>
            <td className="muted">{dose.vehicle || '—'}</td>
            <td className="muted small">{dose.tolerability || '—'}</td>
            <td><Cites ids={dose.citations} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function Parameters({ rows }: { rows: PkParameter[] }) {
  if (!rows.length) {
    return (
      <p className="muted">
        No numeric PK parameter was found in these abstracts. That is common: abstracts usually
        report the dose and the endpoint, not the pharmacokinetics. The papers below may have them
        in full text.
      </p>
    )
  }
  return (
    <table className="sample-table">
      <thead>
        <tr><th>Parameter</th><th>Value</th><th>Species</th><th>Route</th><th>At dose</th><th>Source</th></tr>
      </thead>
      <tbody>
        {rows.map((row, index) => (
          <tr key={index} className={row.supported === false ? 'unsupported' : ''}>
            <td><strong>{row.parameter}</strong></td>
            <td>{row.value}</td>
            <td className={/mouse|mice|murine/i.test(row.species) ? '' : 'warn-text'}>{row.species}</td>
            <td className="muted">{row.route || '—'}</td>
            <td className="muted">{row.dose || '—'}</td>
            <td><Cites ids={row.citations} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export default function Answer({ answer }: { answer: PkAnswer }) {
  return (
    <div className="results">
      <h2>{answer.compound}</h2>
      <p>{answer.summary}</p>
      <Claims items={answer.identity} />

      <h2>Published doses</h2>
      <Doses doses={answer.doses} />

      <h2>Pharmacokinetics</h2>
      <Parameters rows={answer.pk} />

      <h2>Cautions</h2>
      <Claims items={answer.cautions} />

      <h2>What this does not settle</h2>
      {answer.gaps.length === 0 ? (
        <p className="muted">Nothing was flagged — which is itself worth a second look.</p>
      ) : (
        <ul className="plain">{answer.gaps.map((gap, index) => <li key={index}>{gap}</li>)}</ul>
      )}

      <h2>Papers worth reading</h2>
      <ul className="plain">
        {answer.key_papers.map((paper) => (
          <li key={paper.pmid}>
            <Cite id={`PMID:${paper.pmid}`} /> <span>{paper.why}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
