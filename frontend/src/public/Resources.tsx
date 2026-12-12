// How to use the app, written as the order a person actually does things in rather than as a tour
// of the menu. Each step says what it is for, because a step nobody understands gets skipped.

import { useEffect, useState } from 'react'
import { api, type SiteInfo } from '../api'

const STEPS = [
  {
    tab: 'Import',
    title: 'Bring your existing records in',
    body: 'Upload the spreadsheet you keep now. The import is reviewed before anything is ' +
          'written: you see every row it could not read, and what it intends to create, and ' +
          'nothing enters the colony until you accept it. Keep the original file — the import ' +
          'does not replace it.',
  },
  {
    tab: 'Cages',
    title: 'Work the colony day to day',
    body: 'Cages, the mice in them, matings, litters and genotypes. The cage box at the top of ' +
          'every page takes a barcode: a USB or Bluetooth scanner works, because it just types ' +
          'the code and presses Enter. Weaning and breeder tasks appear on the Tasks screen as ' +
          'they come due.',
  },
  {
    tab: 'Strains',
    title: 'Before you buy a line, check you do not already have it',
    body: 'Search a gene, allele or driver. It looks in your own records first, then asks the ' +
          'IMPC which repository distributes the line and in what form — live mice, frozen ' +
          'embryos, or ES cells that still need rederiving, which is months of work the allele ' +
          'name hides. Save anything you want to order to the wish list.',
  },
  {
    tab: 'Lines',
    title: 'Find out where a driver line is actually active',
    body: 'Ask about a Cre, CreERT2, Flp or Dre line. The answer comes from MGI’s curated ' +
          'recombinase records and PubMed, with every claim linked to the record it rests on, ' +
          'and the known problems — ectopic activity, germline recombination, leakiness — ' +
          'searched for rather than left out.',
  },
  {
    tab: 'PK',
    title: 'See what has been published about dosing a compound',
    body: 'Doses, routes, vehicles and pharmacokinetics in mice, each with the species, strain ' +
          'and route attached, and each cited. It then drafts dose groups from the cited mouse ' +
          'doses — one route only — which you check against your protocol before saving them to ' +
          'a study.',
  },
  {
    tab: 'Studies',
    title: 'Build a cohort and run the study',
    body: 'Create the study, set up its groups and timepoints, then let the cohort builder find ' +
          'eligible animals and propose a balanced split with a recorded seed. Nothing is ' +
          'assigned until you confirm. After that, record doses, and the collection schedule is ' +
          'computed from the time the dose was actually given.',
  },
  {
    tab: 'Samples',
    title: 'Put every sample somewhere you can find it',
    body: 'Set up a freezer, its racks and boxes once. Then each collected sample is stored by ' +
          'clicking a free square in a box. A square holds one sample; using one up frees it ' +
          'again. Every sample traces back to its mouse, dose and timepoint.',
  },
]

const GOOD_PRACTICE = [
  'Record the dose time when you dose, not later: the timepoints are computed from it.',
  'Give a reason when you exclude an animal. The export needs it, and so will you.',
  'Let the cohort builder randomize rather than choosing animals yourself, and keep the seed.',
  'Check an assistant’s citation before you rely on it. The link is there to be clicked.',
  'Anything marked unverified is exactly that — the assistant said it and could not support it.',
]

export default function Resources() {
  const [site, setSite] = useState<SiteInfo | null>(null)
  useEffect(() => { api<SiteInfo>('/api/site-info/').then(setSite).catch(() => setSite(null)) }, [])

  return (
    <article className="prose">
      <h1>How to use it</h1>
      <p className="lede">
        In the order you will actually do things. You do not need to do them all, and most days
        you will only use the first two.
      </p>

      <ol className="steps">
        {STEPS.map((step) => (
          <li key={step.tab}>
            <h2><span className="tab-name">{step.tab}</span> {step.title}</h2>
            <p>{step.body}</p>
          </li>
        ))}
      </ol>

      <h2>Worth doing</h2>
      <ul>{GOOD_PRACTICE.map((line) => <li key={line}>{line}</li>)}</ul>

      <h2>Accounts and access</h2>
      <p>
        You need an account and membership of a workspace before anything is visible. If you
        cannot sign in, or you need access to a workspace you are not in, ask whoever administers
        this deployment
        {site?.it_help ? <> — for this one, <a href={`mailto:${site.it_help}`}>{site.it_help}</a></> : null}.
      </p>

      {site?.ai_policy_url && (
        <>
          <h2>Using the AI features</h2>
          <p>
            The Lines, Strains and PK screens send what you type to an AI service and to public
            scientific databases. Before using them with anything sensitive, read your
            institution&rsquo;s policy on acceptable AI use:{' '}
            <a href={site.ai_policy_url} target="_blank" rel="noreferrer">AI use policy</a>.
          </p>
        </>
      )}

      <h2>Something not working?</h2>
      <p>
        Tell us on the <a href="/help">Help</a> page. You do not need an account to report a
        problem.
      </p>
    </article>
  )
}
