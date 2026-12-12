// Submit genotyping results: a file from the platform, or a photograph of a gel you ran.
// Both land on the same review screen, because both are a proposal until someone confirms it.

import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api, ApiError, upload, uploadForm, withParams, type Page, type Reading } from '../../api'
import { useSession } from '../../session'
import GenotypeReview from './GenotypeReview'
import GelReview from './GelReview'

type Locus = { id: number; symbol: string; label: string }
type Source = 'file' | 'gel'

export default function SubmitGenotypes() {
  const { lab, canWrite } = useSession()
  const [source, setSource] = useState<Source>('file')
  const [reading, setReading] = useState<Reading | null>(null)

  if (!canWrite) return <p className="card muted">You can read this workspace but not change it.</p>

  if (reading) {
    return reading.kind === 'gel_photo'
      ? <GelReview reading={reading} onDone={() => setReading(null)} />
      : <GenotypeReview reading={reading} onDone={() => setReading(null)} />
  }

  return (
    <section className="stack narrow-page">
      <h1>Submit genotyping results</h1>
      <p className="muted">
        Nothing is recorded from either of these until you have read what it found and said yes.
      </p>

      <div className="view-switch" role="group" aria-label="Where the results came from">
        <button type="button" className={source === 'file' ? 'on' : 'quiet'}
                aria-pressed={source === 'file'} onClick={() => setSource('file')}>
          A results file
        </button>
        <button type="button" className={source === 'gel' ? 'on' : 'quiet'}
                aria-pressed={source === 'gel'} onClick={() => setSource('gel')}>
          A photo of a gel
        </button>
      </div>

      {source === 'file'
        ? <FileForm labId={lab?.id} onRead={setReading} />
        : <GelForm labId={lab?.id} onRead={setReading} />}
    </section>
  )
}

function useUpload(onRead: (reading: Reading) => void) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function send(path: string, fields: Record<string, string | number | undefined>, file: File) {
    setBusy(true)
    setError('')
    try {
      onRead(await upload<Reading>(path, uploadForm(fields, file)))
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'That could not be read.')
    } finally {
      setBusy(false)
    }
  }
  return { busy, error, send }
}

function FileForm({ labId, onRead }: { labId?: number; onRead: (r: Reading) => void }) {
  const [file, setFile] = useState<File | null>(null)
  const [platform, setPlatform] = useState('')
  const { busy, error, send } = useUpload(onRead)

  return (
    <form className="stack card" onSubmit={(event) => {
      event.preventDefault()
      if (file) void send('/api/readings/genotype-file/', { lab: labId, source: platform }, file)
    }}>
      <p>
        A CSV from Transnetyx, a core facility, or your own spreadsheet. Either shape works: one
        column per assay, or one row per result. The animal column can be called Animal ID, Sample
        Code, Ear Tag or similar.
      </p>
      <label>
        The file
        <input type="file" accept=".csv,.tsv,.txt,text/csv,text/plain" required
               onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      </label>
      <label>
        Where it came from
        <input value={platform} onChange={(e) => setPlatform(e.target.value)} maxLength={120}
               placeholder="e.g. Transnetyx, the genotyping core" />
      </label>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="row">
        <button type="submit" disabled={busy || !file}>{busy ? 'Reading…' : 'Read the file'}</button>
      </div>
      <p className="muted small">
        Excel workbooks need saving as CSV first. Nothing is recorded from the file itself.
      </p>
    </form>
  )
}

function GelForm({ labId, onRead }: { labId?: number; onRead: (r: Reading) => void }) {
  const { lab } = useSession()
  const [file, setFile] = useState<File | null>(null)
  const [locus, setLocus] = useState('')
  const [note, setNote] = useState('')
  const [lanes, setLanes] = useState('')
  const { busy, error, send } = useUpload(onRead)

  const loci = useQuery({
    queryKey: ['loci', lab?.id],
    queryFn: () => api<Page<Locus>>(withParams('/api/loci/', { lab: lab?.id })),
    enabled: !!lab,
  })

  // "2: M-0042, 3: M-0043" is how people write a loading order down, so accept that.
  function laneLabels(): string {
    const pairs: Record<string, string> = {}
    for (const part of lanes.split(/[,\n]/)) {
      const [lane, animal] = part.split(':')
      if (lane?.trim() && animal?.trim()) pairs[lane.trim()] = animal.trim()
    }
    return JSON.stringify(pairs)
  }

  return (
    <form className="stack card" onSubmit={(event) => {
      event.preventDefault()
      if (file) {
        void send('/api/readings/gel-photo/',
                  { lab: labId, locus, note, lane_labels: laneLabels() }, file)
      }
    }}>
      <p>
        A straight-on photo of the gel, whole and in frame. It reports the bands it can see in
        each lane. <strong>It does not call genotypes</strong> — which band means which allele is
        yours to say, on the next screen.
      </p>
      <label>
        The photo
        <input type="file" accept="image/*" capture="environment" required
               onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      </label>
      <label>
        Which locus was assayed
        <select value={locus} onChange={(e) => setLocus(e.target.value)}>
          <option value="">Not sure yet</option>
          {(loci.data?.results ?? []).map((l) => (
            <option key={l.id} value={l.id}>{l.symbol}{l.label && ` (${l.label})`}</option>
          ))}
        </select>
      </label>
      <label>
        What is in each lane
        <textarea value={lanes} onChange={(e) => setLanes(e.target.value)} rows={3}
                  placeholder="1: ladder, 2: M-0042, 3: M-0043, 4: water" />
      </label>
      <p className="muted small">
        Only you know the loading order, so it comes from here and not from the picture.
      </p>
      <label>
        Anything else about this gel
        <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2}
                  placeholder="e.g. 2% agarose, 100 bp ladder, expected 450 bp floxed / 300 bp wild type" />
      </label>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="row">
        <button type="submit" disabled={busy || !file}>{busy ? 'Reading…' : 'Read the gel'}</button>
      </div>
      <p className="muted small">The photo is read and then dropped. It is not stored.</p>
    </form>
  )
}
