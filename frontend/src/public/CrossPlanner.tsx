// A cross planner anyone can use without an account.
//
// Open to people who are not members on purpose. Working out what a cross gives you, and how many
// litters that means, is the thing a new graduate student gets wrong most expensively, and it
// needs no colony records to answer. So it needs no sign-in either.
//
// Everything runs in the browser. No request is made, so the line names someone types here — which
// can be unpublished — never leave their machine. The page says so, because a person deciding
// whether to type a real allele name deserves to know before they type it rather than after.

import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  asFraction, cross, genotypesFor, plan, problems, punnett,
  type CrossInput, type Locus, type Outcome, type Sex,
} from './crosses'

type Preset = {
  key: string
  name: string
  blurb: string
  loci: Locus[]
  sire: Record<string, string>
  dam: Record<string, string>
  /** Which outcome the preset is usually run to get, as a predicate on the genotype map. */
  want?: Record<string, string>
  wantSex?: Sex | 'either'
}

const FLOX: Locus = {
  id: 'flox', name: 'Floxed allele', wildtype: '+', variant: 'fl', inheritance: 'autosomal',
}
const CRE: Locus = {
  id: 'cre', name: 'Cre driver', wildtype: '0', variant: 'Cre', inheritance: 'autosomal',
}

const PRESETS: Preset[] = [
  {
    key: 'cko',
    name: 'Conditional knockout',
    blurb: 'Floxed homozygote crossed to a Cre carrier. The usual way to get experimental animals '
      + 'and littermate controls out of one cage.',
    loci: [FLOX, CRE],
    sire: { flox: 'fl/fl', cre: '0/0' },
    dam: { flox: 'fl/+', cre: 'Cre/0' },
    want: { flox: 'fl/fl', cre: 'Cre/0' },
    wantSex: 'either',
  },
  {
    key: 'hetxhet',
    name: 'Het × het',
    blurb: 'The intercross that gives you homozygotes, heterozygotes and wild-types at 1:2:1.',
    loci: [{ ...FLOX, name: 'Your allele', variant: 'ko' }],
    sire: { flox: 'ko/+' },
    dam: { flox: 'ko/+' },
    want: { flox: 'ko/ko' },
    wantSex: 'either',
  },
  {
    key: 'backcross',
    name: 'Backcross to wild-type',
    blurb: 'Keeping a line going, or moving it onto another background. Half the pups carry it.',
    loci: [{ ...FLOX, name: 'Your allele', variant: 'ko' }],
    sire: { flox: 'ko/+' },
    dam: { flox: '+/+' },
    want: { flox: 'ko/+' },
    wantSex: 'either',
  },
  {
    key: 'xlinked',
    name: 'X-linked carrier dam',
    blurb: 'A carrier mother crossed to a wild-type father. Half her sons are affected and none '
      + 'of her daughters are.',
    loci: [{ id: 'flox', name: 'X-linked allele', wildtype: '+', variant: 'ko',
             inheritance: 'x_linked' }],
    sire: { flox: '+/Y' },
    dam: { flox: 'ko/+' },
    want: { flox: 'ko/Y' },
    wantSex: 'male',
  },
]

const BLANK_LOCUS = (n: number): Locus => ({
  id: `locus${n}`, name: `Allele ${n}`, wildtype: '+', variant: 'mut', inheritance: 'autosomal',
})

export default function CrossPlanner() {
  const [preset, setPreset] = useState('cko')
  const [loci, setLoci] = useState<Locus[]>(PRESETS[0].loci)
  const [sire, setSire] = useState<Record<string, string>>(PRESETS[0].sire)
  const [dam, setDam] = useState<Record<string, string>>(PRESETS[0].dam)
  const [picked, setPicked] = useState<Set<string>>(new Set())
  const [wanted, setWanted] = useState(8)
  const [litterSize, setLitterSize] = useState(7)
  const [splitSexes, setSplitSexes] = useState(false)

  function applyPreset(key: string) {
    const found = PRESETS.find((p) => p.key === key)
    if (!found) return
    setPreset(key)
    setLoci(found.loci)
    setSire(found.sire)
    setDam(found.dam)
    setSplitSexes(found.wantSex !== undefined && found.wantSex !== 'either')
    setPicked(new Set())
  }

  // Changing a locus by hand means the preset no longer describes what is on screen.
  function editLocus(id: string, change: Partial<Locus>) {
    setPreset('')
    setLoci((current) => current.map((l) => {
      if (l.id !== id) return l
      const next = { ...l, ...change }
      // Changing the alleles or the inheritance invalidates the parents' genotypes, so reset them
      // to something legal rather than leaving an impossible pair on screen.
      if (change.variant !== undefined || change.wildtype !== undefined
          || change.inheritance !== undefined) {
        setSire((s) => ({ ...s, [id]: genotypesFor(next, 'male')[1] ?? genotypesFor(next)[2] }))
        setDam((d) => ({ ...d, [id]: genotypesFor(next, 'female')[1] }))
      }
      return next
    }))
    setPicked(new Set())
  }

  function addLocus() {
    const next = BLANK_LOCUS(loci.length + 1)
    setPreset('')
    setLoci((current) => [...current, next])
    setSire((s) => ({ ...s, [next.id]: `${next.wildtype}/${next.wildtype}` }))
    setDam((d) => ({ ...d, [next.id]: `${next.variant}/${next.wildtype}` }))
    setPicked(new Set())
  }

  function removeLocus(id: string) {
    setPreset('')
    setLoci((current) => current.filter((l) => l.id !== id))
    setPicked(new Set())
  }

  const input: CrossInput = useMemo(() => ({ loci, sire, dam }), [loci, sire, dam])
  const outcomes = useMemo(() => {
    try {
      return cross(input)
    } catch {
      return []
    }
  }, [input])
  const found = useMemo(() => problems(input, outcomes), [input, outcomes])
  const blocked = found.some((p) => p.severity === 'stop')

  // Rows are what the table shows: either one per genotype-and-sex, or sexes folded together.
  const rows = useMemo(() => {
    if (splitSexes) {
      return outcomes.map((o) => ({ key: rowKey(o, true), outcome: o, p: o.probability }))
    }
    const folded = new Map<string, { key: string; outcome: Outcome; p: number }>()
    for (const o of outcomes) {
      const key = rowKey(o, false)
      const seen = folded.get(key)
      if (seen) seen.p += o.probability
      else folded.set(key, { key, outcome: o, p: o.probability })
    }
    return [...folded.values()].sort((a, b) => b.p - a.p)
  }, [outcomes, splitSexes])

  const targetFraction = rows.filter((r) => picked.has(r.key))
    .reduce((sum, r) => sum + r.p, 0)
  const result = plan(targetFraction, wanted, litterSize)

  function togglePick(key: string) {
    setPicked((current) => {
      const next = new Set(current)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  return (
    <>
      <section className="hero compact">
        <h1>Cross planner</h1>
        <p className="lede">
          Work out what a cross gives you, and how much breeding it takes to get the animals you
          need. No account, and nothing you type leaves your browser.
        </p>
      </section>

      <section>
        <h2 className="section-head">Start from a common cross</h2>
        <div className="preset-grid">
          {PRESETS.map((p) => (
            <button key={p.key} type="button"
                    className={preset === p.key ? 'preset on' : 'preset'}
                    aria-pressed={preset === p.key}
                    onClick={() => applyPreset(p.key)}>
              <span className="preset-name">{p.name}</span>
              <span className="preset-blurb">{p.blurb}</span>
            </button>
          ))}
        </div>
      </section>

      <section>
        <h2 className="section-head">The cross</h2>
        <div className="locus-stack">
          {loci.map((locus) => (
            <LocusEditor key={locus.id} locus={locus}
                         sire={sire[locus.id]} dam={dam[locus.id]}
                         onChange={(change) => editLocus(locus.id, change)}
                         onSire={(g) => { setPreset(''); setSire((s) => ({ ...s, [locus.id]: g })); setPicked(new Set()) }}
                         onDam={(g) => { setPreset(''); setDam((d) => ({ ...d, [locus.id]: g })); setPicked(new Set()) }}
                         onRemove={loci.length > 1 ? () => removeLocus(locus.id) : undefined} />
          ))}
        </div>
        {loci.length < 3 && (
          <button type="button" className="inline" onClick={addLocus}>Add another allele</button>
        )}
      </section>

      {found.length > 0 && (
        <section>
          <h2 className="section-head">Before you set these cages up</h2>
          <ul className="problem-list">
            {found.map((p) => (
              <li key={p.text} className={p.severity}>
                <strong>{p.severity === 'stop' ? 'This cross cannot be worked out here' : 'Check'}</strong>
                {' '}{p.text}
              </li>
            ))}
          </ul>
        </section>
      )}

      {!blocked && (
        <>
          <section>
            <h2 className="section-head">Punnett squares</h2>
            <div className="square-row">
              {loci.map((locus) => (
                <PunnettGrid key={locus.id} locus={locus}
                             sire={sire[locus.id]} dam={dam[locus.id]} />
              ))}
            </div>
            {loci.length > 1 && (
              <p className="muted small narrow">
                One square per allele. The table below multiplies them together, which is only
                right if they are on different chromosomes.
              </p>
            )}
          </section>

          <section>
            <h2 className="section-head">What the litters look like</h2>
            <label className="check">
              <input type="checkbox" checked={splitSexes}
                     onChange={(e) => { setSplitSexes(e.target.checked); setPicked(new Set()) }} />
              Count males and females separately
            </label>
            <p className="muted small">
              Tick the pups you want. The plan underneath adds up everything you tick.
            </p>
            <table className="outcome-table">
              <thead>
                <tr>
                  <th className="pick">Want</th>
                  {loci.map((l) => <th key={l.id}>{l.name}</th>)}
                  {splitSexes && <th>Sex</th>}
                  <th className="num">Share</th>
                  <th className="num">In a litter of {litterSize || 0}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.key} className={picked.has(row.key) ? 'picked' : ''}>
                    <td className="pick">
                      <input type="checkbox" checked={picked.has(row.key)}
                             aria-label={`Want ${row.key}`}
                             onChange={() => togglePick(row.key)} />
                    </td>
                    {loci.map((l) => (
                      <td key={l.id}><code>{row.outcome.genotypes[l.id]}</code></td>
                    ))}
                    {splitSexes && <td>{row.outcome.sex}</td>}
                    <td className="num">
                      {(row.p * 100).toFixed(1)}%
                      <span className="muted small"> {asFraction(row.p)}</span>
                    </td>
                    <td className="num">{(row.p * (litterSize || 0)).toFixed(1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section>
            <h2 className="section-head">How much breeding that means</h2>
            <div className="plan-inputs">
              <label>
                Animals you need
                <input type="number" min={1} max={500} value={wanted}
                       onChange={(e) => setWanted(Math.max(1, Number(e.target.value) || 1))} />
              </label>
              <label>
                Pups weaned per litter
                <input type="number" min={1} max={20} value={litterSize}
                       onChange={(e) => setLitterSize(Math.max(1, Number(e.target.value) || 1))} />
              </label>
            </div>

            {picked.size === 0 ? (
              <p className="empty">Tick what you want in the table above.</p>
            ) : (
              <div className="plan-result">
                <div className="plan-figure">
                  <span className="figure">{(targetFraction * 100).toFixed(1)}%</span>
                  <span className="figure-label">
                    of pups match — {asFraction(targetFraction)}
                  </span>
                </div>
                <div className="plan-figure">
                  <span className="figure">
                    {Number.isFinite(result.expectedPups) ? Math.ceil(result.expectedPups) : '—'}
                  </span>
                  <span className="figure-label">pups on average to get {wanted}</span>
                </div>
                <div className="plan-figure strong">
                  <span className="figure">
                    {Number.isFinite(result.pupsForConfidence) ? result.pupsForConfidence : '—'}
                  </span>
                  <span className="figure-label">
                    pups for a 95% chance of {wanted} or more
                  </span>
                </div>
                <div className="plan-figure">
                  <span className="figure">
                    {Number.isFinite(result.littersForConfidence)
                      ? result.littersForConfidence : '—'}
                  </span>
                  <span className="figure-label">litters, at {litterSize} weaned each</span>
                </div>
              </div>
            )}

            {picked.size > 0 && targetFraction > 0 && (
              <p className="muted narrow">
                The average and the 95% figure answer different questions. Breeding to the average
                leaves you short half the time, which is a poor way to plan a procedure date. The
                larger number is the one to put in a protocol.
              </p>
            )}
          </section>
        </>
      )}

      <section className="scope-note">
        <h2>What this is</h2>
        <dl>
          <div>
            <dt>Mendel, not your colony</dt>
            <dd>
              These are the ratios inheritance predicts when every genotype is equally viable and
              the alleles assort independently. Embryonic lethality, sub-Mendelian transmission and
              linked loci all make the real numbers worse. Your own weaning records are the better
              guide once you have them.
            </dd>
          </div>
          <div>
            <dt>Not a protocol decision</dt>
            <dd>
              Animal numbers on an approved protocol, and whether a cross may be set up at all, are
              decided by your IACUC protocol and the people responsible for it — not by a
              calculator.
            </dd>
          </div>
          <div>
            <dt>Nothing is sent anywhere</dt>
            <dd>
              This page does its arithmetic in your browser. Allele names you type, including
              unpublished ones, are not transmitted, stored or logged.
            </dd>
          </div>
        </dl>
      </section>

      <section className="principle">
        <h2>Keeping the plan next to the colony</h2>
        <p>
          A plan works better when the cage it becomes lives in the same place. Signing in adds the
          matings, the litters, the genotyping results that confirm what you actually got, and the
          weaning tasks that follow.{' '}
          <Link to="/login">Sign in</Link> or <Link to="/about">read what else is in it</Link>.
        </p>
      </section>
    </>
  )
}

function rowKey(outcome: Outcome, withSex: boolean): string {
  const genotypes = Object.entries(outcome.genotypes).sort().map(([k, v]) => `${k}=${v}`).join(' ')
  return withSex ? `${genotypes} ${outcome.sex}` : genotypes
}

function LocusEditor({ locus, sire, dam, onChange, onSire, onDam, onRemove }: {
  locus: Locus
  sire: string
  dam: string
  onChange: (change: Partial<Locus>) => void
  onSire: (genotype: string) => void
  onDam: (genotype: string) => void
  onRemove?: () => void
}) {
  const sireOptions = genotypesFor(locus, locus.inheritance === 'x_linked' ? 'male' : 'any')
  const damOptions = genotypesFor(locus, locus.inheritance === 'x_linked' ? 'female' : 'any')

  return (
    <div className="locus-card">
      <div className="locus-head">
        <input className="locus-name" value={locus.name} aria-label="Allele name"
               onChange={(e) => onChange({ name: e.target.value })} />
        {onRemove && (
          <button type="button" className="quiet" onClick={onRemove}
                  aria-label={`Remove ${locus.name}`}>Remove</button>
        )}
      </div>
      <div className="locus-fields">
        <label>
          Allele symbol
          <input value={locus.variant} size={5} aria-label="Variant allele symbol"
                 onChange={(e) => onChange({ variant: e.target.value.trim() || 'mut' })} />
        </label>
        <label>
          Other allele
          <input value={locus.wildtype} size={5} aria-label="Wild-type allele symbol"
                 onChange={(e) => onChange({ wildtype: e.target.value.trim() || '+' })} />
        </label>
        <label>
          Inheritance
          <select value={locus.inheritance}
                  onChange={(e) => onChange({ inheritance: e.target.value as Locus['inheritance'] })}>
            <option value="autosomal">Autosomal</option>
            <option value="x_linked">X-linked</option>
          </select>
        </label>
        <label>
          Sire
          <select value={sire} onChange={(e) => onSire(e.target.value)}>
            {sireOptions.map((g) => <option key={g} value={g}>{g}</option>)}
          </select>
        </label>
        <label>
          Dam
          <select value={dam} onChange={(e) => onDam(e.target.value)}>
            {damOptions.map((g) => <option key={g} value={g}>{g}</option>)}
          </select>
        </label>
      </div>
    </div>
  )
}

function PunnettGrid({ locus, sire, dam }: { locus: Locus; sire: string; dam: string }) {
  const square = punnett(locus, sire, dam)
  return (
    <figure className="punnett">
      <figcaption>{locus.name}</figcaption>
      <table>
        <thead>
          <tr>
            <th className="corner"><span className="muted small">dam ↓ sire →</span></th>
            {square.sireGametes.map((g, i) => <th key={`${g}-${i}`}><code>{g}</code></th>)}
          </tr>
        </thead>
        <tbody>
          {square.cells.map((row, r) => (
            <tr key={square.damGametes[r] + r}>
              <th><code>{square.damGametes[r]}</code></th>
              {row.map((cell, c) => (
                <td key={`${r}-${c}`} data-sex={cell.sex}>
                  <code>{cell.genotype}</code>
                  {cell.sex && <span className="muted small"> {cell.sex === 'male' ? '♂' : '♀'}</span>}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  )
}
