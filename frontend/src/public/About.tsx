export default function About() {
  return (
    <article className="prose">
      <h1>About</h1>

      <p className="lede">
        Colony is a record system for in vivo work: the animals, the studies run on them, and the
        samples that come out. It was built because the alternative is a spreadsheet that three
        people edit, nobody trusts, and no one can reconstruct six months later.
      </p>

      <h2>What it is for</h2>
      <p>
        One place where a mouse, the cage it lives in, the mating it came from, the genotype it was
        assigned, the study it was enrolled in, the dose it was given and the sample taken from it
        are the same record — not five records that have to agree.
      </p>

      <h2>How it is built</h2>
      <ul>
        <li>
          <strong>Nothing is edited in place.</strong> Changes go through one write path and leave
          an event behind, so a mouse has a timeline rather than a current state with no history.
        </li>
        <li>
          <strong>Labs are separate.</strong> Every record belongs to a lab, and you only ever see
          the labs you are a member of.
        </li>
        <li>
          <strong>Add-ons, not forks.</strong> Importing, studies, samples and the research
          assistants are separate pieces that can be switched off without touching the core.
        </li>
      </ul>

      <h2>About the assistants</h2>
      <p>
        Three screens — Lines, Strains and PK — read public scientific sources and summarize them.
        They work under rules that are worth stating plainly:
      </p>
      <ul>
        <li>
          <strong>They only read.</strong> No assistant can create, change or delete a colony
          record. Anything they produce is a draft until a person confirms it.
        </li>
        <li>
          <strong>Every claim carries its source.</strong> Citations are checked against what the
          sources actually returned during that request. A citation that was not returned is
          removed and the claim is shown as unverified rather than quietly kept.
        </li>
        <li>
          <strong>Only public identifiers leave the app.</strong> A gene name, a strain name, a
          compound name. No mouse, cage, person or lab is ever sent to an outside service.
        </li>
        <li>
          <strong>Doses are literature, not approval.</strong> What the PK screen shows is what has
          been published. Your IACUC protocol decides what may be given, by what route, in what
          volume.
        </li>
      </ul>

      <h2>What it does not do</h2>
      <p>
        It does not decide anything about animal welfare, protocol limits or husbandry policy, and
        it does not try to. Those are decisions for the people responsible for them. The app's job
        is to make the record honest and easy to keep.
      </p>
    </article>
  )
}
