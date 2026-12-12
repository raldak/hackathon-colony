// The front page: what it is → what is inside it → the rule it runs by. The footer carries the
// reading links, so they do not need a section of their own. Aesthetics come later; this is about
// a reader finding the thing they came for.

import { Link } from 'react-router-dom'

// Grouped the way the work is grouped, not the way the menu is ordered.
const PARTS = [
  {
    group: 'The colony, day to day',
    body: 'The part you open every morning.',
    tabs: [
      ['Tasks', 'weaning, genotyping and breeder work as it comes due'],
      ['Cages', 'cages, animals, matings, litters and genotypes — as cards or as a list'],
      ['Genotyping results', 'a file from Transnetyx or a core, or a photo of a gel you ran'],
      ['Cage cards', 'photograph the card and check what it read before anything moves'],
      ['Import', 'bring your current spreadsheet in, reviewed before anything is written'],
    ],
  },
  {
    group: 'Running a study',
    body: 'From choosing animals to the freezer square the sample ended up in.',
    tabs: [
      ['Studies', 'groups, timepoints, and a cohort randomized with a recorded seed'],
      ['Samples', 'collections stored by clicking a free square in a box'],
      ['Freezers', 'shared between workspaces, so one box can hold two species'],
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

export default function Home() {
  return (
    <>
      <section className="hero">
        <h1>A colony record that still makes sense six months later.</h1>
        <p className="lede">
          Animal records, study design and sample tracking in one place — built so that every
          number on screen can be traced to where it came from, and so that nothing is decided
          without a person.
        </p>
        <p className="hero-actions">
          <Link className="button" to="/login">Sign in</Link>
          <Link className="button secondary" to="/tools/crosses">Try the cross planner</Link>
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

      {/* Before the feature list, because it is the one thing on this page a visitor can use
          straight away. Everything above it is a description of software they have not got yet. */}
      <section className="principle open-tool">
        <h2>Open without an account: the cross planner</h2>
        <p>
          Pick the alleles, set the parents, and see what the litters should look like — then how
          many pups and litters it takes to get the animals you actually need, at 95% confidence
          rather than on average. Punnett squares for each allele, warnings about the things that
          cost people months (linked loci, a Cre driver carried by the mother), and arithmetic that
          runs in your browser so nothing you type is sent anywhere.
        </p>
        <p className="hero-actions">
          <Link className="button" to="/tools/crosses">Open the cross planner</Link>
        </p>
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
    </>
  )
}
