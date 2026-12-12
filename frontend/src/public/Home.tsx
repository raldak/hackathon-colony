import { Link } from 'react-router-dom'

const FEATURES = [
  { title: 'The colony, day to day',
    body: 'Cages, mice, matings, litters and genotypes, with the weaning and breeder tasks that ' +
          'fall out of them. Scan a cage card to open the cage.' },
  { title: 'Studies that hold together',
    body: 'Pick eligible animals, randomize them into groups with a recorded seed, dose them, ' +
          'collect samples at timepoints computed from the dose time, and put each sample in a ' +
          'freezer box. Every sample traces back to its mouse and forward to its square.' },
  { title: 'Reading help, with its sources',
    body: 'Where a Cre line is active, who sells a strain, and what has been published about ' +
          'dosing a compound in mice — every claim linked to the MGI record or paper it came ' +
          'from, and anything unsupported marked as such.' },
]

export default function Home() {
  return (
    <>
      <section className="hero">
        <h1>A colony manager that keeps its promises straight.</h1>
        <p className="lede">
          Mouse colony records, study design and sample tracking in one place — built so that every
          number on screen can be traced to where it came from, and so that nothing is decided
          without a person.
        </p>
        <p className="hero-actions">
          <Link className="button" to="/login">Sign in</Link>
          <Link className="button secondary" to="/resources">How to use it</Link>
        </p>
      </section>

      <section className="features">
        {FEATURES.map((feature) => (
          <article key={feature.title}>
            <h2>{feature.title}</h2>
            <p>{feature.body}</p>
          </article>
        ))}
      </section>

      <section className="principle">
        <h2>Assistants propose. A person decides.</h2>
        <p>
          The research assistants in this app read public sources and summarize them. They never
          change a colony record, and the doses they show are summaries of published literature —
          not approvals. Your protocol decides what happens to an animal.
        </p>
      </section>
    </>
  )
}
