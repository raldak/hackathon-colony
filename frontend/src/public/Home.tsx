// The front page. Organised as: what it is → what is inside it → the rule it runs by → where to
// go next. Aesthetics come later; this is about a reader finding the thing they came for.

import { Link } from 'react-router-dom'

// Grouped the way the work is grouped, not the way the menu is ordered.
const PARTS = [
  {
    group: 'The colony, day to day',
    body: 'The part you open every morning.',
    tabs: [
      ['Tasks', 'weaning, genotyping and breeder work as it comes due'],
      ['Cages', 'cages, animals, matings, litters and genotypes — scan a cage card to open it'],
      ['Import', 'bring your current spreadsheet in, reviewed before anything is written'],
    ],
  },
  {
    group: 'Running a study',
    body: 'From choosing animals to the freezer square the sample ended up in.',
    tabs: [
      ['Studies', 'groups, timepoints, and a cohort randomized with a recorded seed'],
      ['Samples', 'collections stored by clicking a free square in a box'],
    ],
  },
  {
    group: 'Reading help, with its sources',
    body: 'Assistants that read public scientific sources and show you where every claim came from.',
    tabs: [
      ['Strains', 'who sells a line, in what form, and whether you already have it'],
      ['Lines', 'where a Cre driver is active, and the known problems with it'],
      ['PK', 'published doses and pharmacokinetics, each number cited'],
    ],
  },
]

const NEXT = [
  ['/resources', 'How to use it', 'Each part, in the order you actually do things.'],
  ['/about', 'About', 'What it is for, how it is built, and what it deliberately does not do.'],
  ['/help', 'Report a problem', 'Something broken or confusing? No account needed.'],
  ['/contact', 'Contact', 'Who to ask, depending on what you need.'],
]

export default function Home() {
  return (
    <>
      <section className="hero">
        <h1>A colony manager that keeps its promises straight.</h1>
        <p className="lede">
          Animal records, study design and sample tracking in one place — built so that every
          number on screen can be traced to where it came from, and so that nothing is decided
          without a person.
        </p>
        <p className="hero-actions">
          <Link className="button" to="/login">Sign in</Link>
          <Link className="button secondary" to="/resources">How to use it</Link>
        </p>
      </section>

      <section>
        <h2 className="section-head">What is inside</h2>
        <div className="features">
          {PARTS.map((part) => (
            <article key={part.group}>
              <h3>{part.group}</h3>
              <p className="muted">{part.body}</p>
              <ul className="plain">
                {part.tabs.map(([tab, what]) => (
                  <li key={tab}>
                    <span className="tab-name">{tab}</span> <span className="muted">{what}</span>
                  </li>
                ))}
              </ul>
            </article>
          ))}
        </div>
      </section>

      <section className="principle">
        <h2>Assistants propose. A person decides.</h2>
        <p>
          The research assistants read public sources and summarize them. They never change a
          record, every claim they make carries the paper or database entry it rests on, and
          anything they cannot support is shown as unverified rather than quietly kept. The doses
          they show are summaries of published literature — not approvals. Your protocol decides
          what happens to an animal.
        </p>
      </section>

      <section>
        <h2 className="section-head">One workspace per species</h2>
        <p className="muted narrow">
          A workspace holds one species, its animals and the people assigned to it. Someone who
          works on mice but not rats sees only the mouse workspace. Each one has its own colour, so
          you can tell at a glance which colony you are looking at, and its own husbandry defaults.
        </p>
      </section>

      <section>
        <h2 className="section-head">Where to go next</h2>
        <ul className="plain next-links">
          {NEXT.map(([to, title, what]) => (
            <li key={to}>
              <Link to={to}><strong>{title}</strong></Link>
              <span className="muted"> — {what}</span>
            </li>
          ))}
        </ul>
      </section>
    </>
  )
}
