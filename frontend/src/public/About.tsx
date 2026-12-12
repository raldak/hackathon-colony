// About: what the app is for and the rules it runs by.
//
// Rewritten from a wall of prose into something with a shape. The content barely changed; what
// changed is that a reader can now find the one part they came for — most people arrive here
// wanting either "what does it do" or "what does it send to an AI", and a page of paragraphs made
// both of those a hunt.
//
// The four principles are the spine of the whole app, so they are set as numbered cards rather
// than buried in a list. The rules about the assistants are the part people check hardest, so
// they get their own panel with the strongest treatment on the page.
//
// The product name is read from the server rather than written in, so renaming the app is a
// settings change and not a search across the source.

import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type SiteInfo } from '../api'

const PRINCIPLES = [
  {
    title: 'Nothing is edited in place',
    body: 'Every change goes through one write path and leaves an event behind it. A mouse has a '
      + 'timeline, not just a current state with no history of how it got there.',
  },
  {
    title: 'Workspaces are separate',
    body: 'Every record belongs to a workspace, and you only ever see the workspaces you are a '
      + 'member of. One workspace holds one species, with its own colour and its own husbandry '
      + 'defaults.',
  },
  {
    title: 'Add-ons, not forks',
    body: 'Importing, studies, samples, the printable sheets and the research assistants are '
      + 'separate pieces. Any of them can be switched off without touching the core.',
  },
  {
    title: 'Assistants propose, people decide',
    body: 'No assistant can create, change or delete a record. Anything one produces is a draft '
      + 'on screen until a person reads it and says yes.',
  },
]

const RULES = [
  {
    heading: 'They only read',
    body: 'An assistant has no write access to anything. The worst it can do is be wrong on '
      + 'screen, where you can see it.',
  },
  {
    heading: 'Every claim carries its source',
    body: 'Citations are checked against what the sources actually returned during that request. '
      + 'A citation that was never returned is removed, and the claim it supported is shown as '
      + 'unverified rather than quietly kept.',
  },
  {
    heading: 'Only public identifiers leave the app',
    body: 'A gene name, a strain name, a compound name — nothing else. No mouse, cage, person or '
      + 'workspace is ever sent to an outside service.',
  },
  {
    heading: 'Doses are literature, not approval',
    body: 'What the PK screen shows is what has been published. Your IACUC protocol decides what '
      + 'may be given, by what route and in what volume.',
  },
]

export default function About() {
  const [site, setSite] = useState<SiteInfo | null>(null)
  useEffect(() => { api<SiteInfo>('/api/site-info/').then(setSite).catch(() => setSite(null)) }, [])
  const name = site?.name || 'this app'

  return (
    <>
      <section className="hero compact">
        <h1>About</h1>
        <p className="lede">
          A record system for in vivo work: the animals, the studies run on them, and the samples
          that come out — built so that six months later you can still tell what happened.
        </p>
      </section>

      <section className="about-why">
        <blockquote>
          <p>
            It was built because the alternative is a spreadsheet that three people edit, that
            nobody quite trusts, and that nobody can reconstruct six months later.
          </p>
        </blockquote>
        <p>
          The aim is one record rather than five that have to agree. A mouse, the cage it lives in,
          the mating it came from, the genotype it was assigned, the study it was enrolled in, the
          dose it was given and the sample taken from it are all the same thread, and you can
          follow it in either direction.
        </p>
      </section>

      <section>
        <h2 className="section-head">Four decisions everything else follows from</h2>
        <ol className="principle-grid">
          {PRINCIPLES.map((principle, index) => (
            <li key={principle.title}>
              <article>
                <span className="principle-number" aria-hidden="true">{index + 1}</span>
                <h3>{principle.title}</h3>
                <p>{principle.body}</p>
              </article>
            </li>
          ))}
        </ol>
      </section>

      <section className="rules-panel">
        <div className="rules-head">
          <h2>What the research assistants may and may not do</h2>
          <p>
            Three screens — Lines, Strains and PK — read public scientific sources and summarize
            them. These are the rules they work under, stated plainly because they are the part
            most people want to check first.
          </p>
        </div>
        <dl className="rules">
          {RULES.map((rule) => (
            <div key={rule.heading}>
              <dt>{rule.heading}</dt>
              <dd>{rule.body}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="about-limits">
        <h2 className="section-head">What it does not do</h2>
        <p className="narrow">
          It does not decide anything about animal welfare, protocol limits or husbandry policy,
          and it does not try to. Those decisions belong to the people responsible for them: your
          IACUC, your veterinary staff, and the PI who holds the protocol. The job of {name} is to
          make the record honest and easy to keep, so that when one of those people asks what
          happened, there is a straight answer.
        </p>
        <p className="hero-actions">
          <Link className="button" to="/resources">How to use it</Link>
          <Link className="button secondary" to="/tools/crosses">Try the cross planner</Link>
          <Link className="button secondary" to="/help">Report a problem</Link>
        </p>
      </section>
    </>
  )
}
