// Thin client for the Django REST API. All biology and validation live on the
// server; this file only sends requests and turns errors into readable text.

export type SpeciesInfo = {
  key: string
  name: string
  plural: string
  latin: string
  colour: string
  line_explorer: boolean
  repositories: boolean
  gene_source: string
}

export type Lab = {
  id: number
  name: string
  role: 'viewer' | 'member' | 'manager' | 'admin'
  species: string
  species_info: SpeciesInfo
}
export type Session = { authenticated: false } | { authenticated: true; username: string; labs: Lab[] }

export type Page<T> = { count: number; next: string | null; previous: string | null; results: T[] }

export type Task = {
  id: number
  rule: string
  title: string
  detail: string
  due_on: string | null
  priority: 1 | 2 | 3 | 4
  status: 'open' | 'done' | 'dismissed'
  mouse: number | null
  mouse_uid: string | null
  cage: number | null
  cage_barcode: string | null
  mating: number | null
  litter: number | null
  /** Username, or null when nobody has taken it. Set with POST /api/tasks/{id}/assign/. */
  assigned_to: string | null
}

export type LabPerson = { username: string; role: string }

export type Cage = {
  id: number
  barcode: string
  kind: string
  status: 'active' | 'closed'
  position: string
  protocol: number | null
  capacity: number
  opened_on: string
  closed_on: string | null
  residents: string[]
  occupants: Occupant[]
  protocol_number: string | null
  notes: string
}

// Enough of each animal to read a cage like its card: who, which sex, how old, which line.
export type Occupant = {
  id: number
  uid: string
  sex: 'M' | 'F' | 'U'
  age_days: number | null
  dob: string | null
  strain_name: string | null
  notes: string
}

export type Genotype = { locus: string; value: string; status: string; method: string }

export type Mouse = {
  id: number
  uid: string
  ear_tag: string
  sex: 'M' | 'F' | 'U'
  dob: string | null
  age_days: number | null
  strain: number | null
  strain_name: string | null
  generation: string
  status: string
  cage_barcode: string | null
  sire_uid: string | null
  dam_uid: string | null
  genotypes: Genotype[]
  notes: string
}

export type Mating = {
  id: number
  code: string
  cage_barcode: string
  kind: string
  status: string
  setup_date: string
  purpose: string
  sires: string[]
  current_sires: string[]
  dams: string[]
}

export type Litter = {
  id: number
  code: string
  mating: number
  dam_uid: string | null
  sire_uid: string | null
  paternity_uncertain: boolean
  birth_date: string
  age_days: number
  born_total: number
  born_alive: number
  status: 'nursing' | 'weaned' | 'lost'
  weaned_on: string | null
  weaned_count: number | null
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export function csrfToken(cookie: string = document.cookie): string {
  const match = cookie.split('; ').find((part) => part.startsWith('csrftoken='))
  return match ? decodeURIComponent(match.slice('csrftoken='.length)) : ''
}

// DRF errors come as {"detail": "..."} or {"field": ["..."]}; flatten either into one line.
export function errorMessage(body: unknown, fallback: string): string {
  if (body && typeof body === 'object') {
    const record = body as Record<string, unknown>
    if (typeof record.detail === 'string') return record.detail
    const parts = Object.entries(record).map(([field, value]) => {
      const text = Array.isArray(value) ? value.join(' ') : String(value)
      return field === 'non_field_errors' ? text : `${field}: ${text}`
    })
    if (parts.length) return parts.join('; ')
  }
  return fallback
}

export async function api<T>(path: string, options: { method?: string; body?: unknown } = {}): Promise<T> {
  const method = options.method ?? 'GET'
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (method !== 'GET') {
    headers['Content-Type'] = 'application/json'
    headers['X-CSRFToken'] = csrfToken()
  }
  const response = await fetch(path, {
    method,
    headers,
    credentials: 'same-origin',
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  })
  const text = await response.text()
  const body = text ? safeJson(text) : null
  if (!response.ok) {
    throw new ApiError(response.status, errorMessage(body, `Request failed (${response.status})`))
  }
  return body as T
}

function safeJson(text: string): unknown {
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

// Multipart upload (the browser sets the boundary, so no Content-Type header here).
export async function upload<T>(path: string, form: FormData): Promise<T> {
  const response = await fetch(path, {
    method: 'POST',
    headers: { Accept: 'application/json', 'X-CSRFToken': csrfToken() },
    credentials: 'same-origin',
    body: form,
  })
  const text = await response.text()
  const body = text ? safeJson(text) : null
  if (!response.ok) throw new ApiError(response.status, errorMessage(body, `Upload failed (${response.status})`))
  return body as T
}

// Bundle the fields and the file for upload(). Blank fields are left out, so the server sees
// "not given" rather than an empty string it has to interpret.
export function uploadForm(fields: Record<string, string | number | undefined>, file: File): FormData {
  const form = new FormData()
  for (const [key, value] of Object.entries(fields)) {
    if (value !== undefined && value !== '') form.append(key, String(value))
  }
  form.append('file', file)
  return form
}

export function withParams(path: string, params: Record<string, string | number | undefined>): string {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') query.set(key, String(value))
  }
  const qs = query.toString()
  return qs ? `${path}?${qs}` : path
}

// Studies: experiment > group > assignment (one animal) > dose, and samples into boxes.
export type Group = {
  id: number
  name: string
  code: string
  label: string
  is_control: boolean
  treatment: string
  dose: number | null
  dose_units: string
  route: string
  vehicle: string
  schedule: string
  target_n: number
  position: number
  assigned: number
  notes: string
}

export type Timepoint = {
  id: number
  label: string
  minutes_after_dose: number
  position: number
  terminal: boolean
  notes: string
}

export type Experiment = {
  id: number
  code: string
  title: string
  aim: string
  compound: string
  protocol: number | null
  status: 'draft' | 'running' | 'complete' | 'abandoned'
  starts_on: string | null
  ends_on: string | null
  blinded: boolean
  protocol_number: string | null
  lead_name: string
  lab_name: string
  randomization_seed: string
  randomized_on: string | null
  groups: Group[]
  timepoints: Timepoint[]
  on_study: number
  notes: string
}

export type Dose = {
  id: number
  given_at: string
  amount: number | null
  units: string
  route: string
  volume_ml: number | null
  body_weight_g: number | null
  sequence: number
  notes: string
}

export type Assignment = {
  id: number
  experiment: number
  group: number
  group_label: string
  mouse: number
  mouse_uid: string
  sex: 'M' | 'F' | 'U'
  cage_barcode: string | null
  assigned_on: string
  status: 'assigned' | 'completed' | 'excluded'
  ended_on: string | null
  exclusion_reason: string
  animal_label: string
  baseline_weight_g: number | null
  doses: Dose[]
  notes: string
}

export type TissueGroups = {
  groups: { name: string; tissues: { name: string; usually_fixed: boolean }[] }[]
  used_here: string[]
}

export type Histology = {
  id: number
  sample: number
  sample_uid: string
  tissue: string
  mouse_uid: string
  stage: 'in_fixative' | 'processing' | 'embedded' | 'sectioned' | 'stained'
  stage_label: string
  fixative_label: string
  into_fixative_at: string
  out_of_fixative_at: string | null
  hours_in_fixative: number | null
  medium_label: string
  cassette: string
  block: string
  orientation: string
  stains: string
  stain_list: string[]
  sections_cut: number | null
  section_microns: number | null
  notes: string
}

export type ScheduleRow = {
  timepoint: number
  label: string
  due_at: string
  terminal: boolean
  collected: boolean
}

export type Candidate = {
  mouse: number
  uid: string
  sex: 'M' | 'F' | 'U'
  dob: string | null
  age_days: number | null
  cage: string | null
  litter: number | null
  strain: string | null
  genotypes: Record<string, string>
  weight_g: number | null
  eligible: boolean
  problems: string[]
}

// A proposal, not a result: nothing is written until the person confirms it.
export type CohortPlan = {
  experiment: string
  seed: string
  balance_by: string[]
  groups: { group: number; name: string; label: string; already_assigned: number
            mice: Candidate[]; mean_weight_g: number | null }[]
  not_used: Candidate[]
  warnings: string[]
}

export type StudySample = {
  id: number
  uid: string
  barcode: string
  mouse: number
  mouse_uid: string
  assignment: number | null
  timepoint: number | null
  timepoint_label: string | null
  tissue: string
  collected_at: string
  preservation: string
  amount: number | null
  amount_units: string
  status: string
  box: number | null
  position: string
  location: string
  minutes_after_dose: number | null
  notes: string
}

export type Freezer = {
  id: number
  name: string
  temperature_c: number | null
  location: string
  racks: { id: number; name: string }[]
  // A freezer belongs to the workspace that looks after it and can be shared with others, so one
  // -80 serves the mouse and the rat workspace and a box in it holds both species' tubes.
  lab: number
  owner_name: string
  shared_with: number[]
  shared_with_names: string[]
}

export type Box = {
  id: number
  name: string
  rack: number
  rack_name: string
  freezer_name: string
  rows: number
  columns: number
  capacity: number
  used: number
  contents: string
}

// Every square of a box, filled or not, so it can be drawn as the grid it is.
export type Square = {
  position: string
  sample: number | null
  uid: string | null
  tissue: string | null
  mouse_uid: string | null
  // A shared box holds samples from more than one workspace, so each square says whose it is.
  workspace: string | null
  species: string | null
  species_colour: string | null
}

// Line Explorer. Every citation in `answer` was checked against `sources` on the server;
// `flagged_citations` lists what was removed, and a claim with supported=false has no backing.
export type CitedClaim = { statement: string; citations: string[]; supported: boolean }

export type LineAllele = {
  mgi_id: string
  symbol: string
  name: string
  driver: string
  detected_in: string[]
  absent_in: string[]
  imsr_strains: string[]
  url: string
  imsr_url: string
}

export type LinePaper = {
  pmid: string
  title: string
  authors: string
  journal: string
  year: string
  cited_by: number
  url: string
}

export type LineAnswer = {
  question: string
  answer: {
    line: string
    summary: string
    activity: CitedClaim[]
    caveats: CitedClaim[]
    gaps: string[]
    key_papers: { pmid: string; why: string }[]
  }
  flagged_citations: string[]
  sources: { alleles: LineAllele[]; papers: LinePaper[] }
  searches: { tool: string; input: Record<string, unknown>; error?: string }[]
  model: string
  tokens: { input: number; output: number }
  seconds: number
  cached: boolean
}

export const PRIORITY_LABEL: Record<Task['priority'], string> ={ 1: 'Low', 2: 'Normal', 3: 'High', 4: 'Urgent' }
export const SEX_LABEL: Record<Mouse['sex'], string> = { M: 'Male', F: 'Female', U: 'Unknown' }

// ── Strain Finder ───────────────────────────────────────────────────────────

export type RepositoryProduct = {
  kind: 'mouse' | 'es_cell'
  kind_label: string
  allele_name: string
  allele_description: string
  marker_symbol: string
  mgi_id: string
  repository: string
  order_url: string
  production_centre: string
  background: string
  status: string
  name: string
}

export type ColonyMatch = {
  strains: { id: number; name: string; common_name: string; background: string; source_id: string; mice: number }[]
  loci: { id: number; symbol: string; label: string }[]
}

export type Stock = {
  repository: string
  repository_name: string
  stock_id: string
  full_id: string
  url: string
}

export type RatGene = { rgd_id: number; symbol: string; name: string; description: string; url: string }

export type StrainSearch = {
  query: string
  gene_symbol: string
  species: SpeciesInfo
  gene: RatGene | null
  not_covered: string[]
  repositories: RepositoryProduct[]
  stocks: Stock[]
  drivers: LineAllele[]
  in_colony: ColonyMatch
  elsewhere: { name: string; what: string; url: string }[]
  problems: string[]
}

export type WishListEntry = {
  id: number
  lab: number
  symbol: string
  allele_name: string
  mgi_id: string
  repository: string
  order_url: string
  form: string
  why: string
  status: 'wanted' | 'requested' | 'arrived' | 'dropped'
  status_label: string
  note: string
  added_by_name: string
  created_at: string
}

// ── PK assistant ────────────────────────────────────────────────────────────

export type PkDose = {
  statement: string
  species: string
  strain?: string
  route: string
  vehicle?: string
  purpose?: string
  tolerability?: string
  citations: string[]
  supported?: boolean
}

export type PkParameter = {
  parameter: string
  value: string
  species: string
  route?: string
  dose?: string
  citations: string[]
  supported?: boolean
}

export type DraftGroup = {
  name: string
  is_control: boolean
  treatment: string
  dose: number | null
  dose_units: string
  route: string
  route_code: string
  vehicle: string
  schedule: string
  citations: string[]
}

export type DoseDraft = {
  compound: string
  route: string
  route_code: string
  groups: DraftGroup[]
  basis: { statement: string; strain: string; purpose: string; tolerability: string; citations: string[] }[]
  warnings: string[]
  set_aside: { route: string; doses: number }[]
  confirm_before_use: string[]
}

export type PkAnswer = {
  compound: string
  identity: CitedClaim[]
  summary: string
  doses: PkDose[]
  pk: PkParameter[]
  cautions: CitedClaim[]
  gaps: string[]
  key_papers: { pmid: string; why: string }[]
}

export type PkResult = {
  compound: string
  answer: PkAnswer
  draft: DoseDraft
  flagged_citations: string[]
  sources: { compounds: unknown[]; molecules: unknown[]; papers: LinePaper[] }
  searches: { tool: string; input: Record<string, unknown> }[]
  model: string
  tokens: { input: number; output: number }
  seconds: number
  cached: boolean
}

// ── Public pages ────────────────────────────────────────────────────────────

export type SiteInfo = {
  name: string
  logo_url: string
  institution: string
  contact_name: string
  contact_email: string
  it_help: string
  ai_policy_url: string
}


// ── reading files and photographs (the intake add-on) ──────────────────────
// Every one of these stops at a proposal. Nothing reaches the colony until a person applies it.

export type Reading = {
  id: number
  kind: 'genotype_file' | 'gel_photo' | 'cage_card'
  kind_label: string
  status: 'review' | 'applied' | 'discarded'
  filename: string
  source: string
  proposal: GenotypeProposal | GelProposal | CardProposal
  result: { recorded?: Applied[]; moved?: Applied[]; skipped?: Skipped[]; cage?: string; opened?: boolean }
  created_by_name: string | null
  created_at: string
  applied_at: string | null
}

export type Applied = { animal: string; locus?: string; value?: string; to?: string }
export type Skipped = { animal: string; locus?: string; why: string }

export type GenotypeRow = {
  row: number
  animal: string
  assay: string
  reported: string
  meaning: string | null
  date: string
  mouse: number | null
  mouse_uid: string | null
  locus: number | null
  locus_symbol: string | null
  alleles: string[]
  value: string
  why: string
  existing: { value: string; status: string } | null
  problems: string[]
  include: boolean
}

export type GenotypeProposal = {
  shape: string
  animal_column: string
  assays: string[]
  problems: string[]
  rows: GenotypeRow[]
}

export type Band = { size_bp?: string; position: string; intensity: string }

export type GelRow = {
  lane: number
  role: string
  label: string
  bands: Band[]
  confidence: string
  problem: string
  mouse: number | null
  mouse_uid: string | null
  locus: number | null
  locus_symbol: string | null
  alleles: string[]
  value: string
  problems: string[]
  include: boolean
}

export type GelProposal = {
  overall: string
  ladder_lane: number
  unreadable: string[]
  note: string
  locus: number | null
  locus_symbol: string | null
  rows: GelRow[]
}

export type CardAnimal = {
  id: string
  sex: 'M' | 'F' | 'U'
  date_of_birth: string
  genotype: string
  notes: string
  read_from: string
  confidence: string
  mouse: number | null
  mouse_uid: string | null
  current_cage: string | null
  problems: string[]
  include: boolean
}

export type CardProposal = {
  cage_barcode: string
  cage: number | null
  cage_exists: boolean
  protocol: string
  principal_investigator: string
  line: string
  kind: string
  date_of_birth: string
  other_text: string
  unreadable: string[]
  notes: string[]
  animals: CardAnimal[]
}

// ——— Measurements taken during a study ———————————————————————————————————————
// The shape of a measure decides how it is drawn, and the server decides the shape: a chart type
// is a property of the data, not a thing the person at the bench should have to pick.

export type Measure = {
  key: string
  label: string
  units: string
  shape: 'longitudinal' | 'curve' | 'endpoint'
  group: string
}

export type MeasureCatalogue = {
  groups: { name: string; measures: Measure[] }[]
  curve_minutes: number[]
}

export type AssaySession = {
  id: number
  experiment: number
  kind: 'gtt' | 'itt' | 'ptt' | 'meal' | 'other'
  kind_label: string
  label: string
  title: string
  performed_on: string
  fast_hours: number | null
  challenge_dose: number | null
  challenge_units: string
  route: string
  readings: number
  notes: string
}

/** One x on one group's line: every value behind it, and the summary drawn from them. */
export type SeriesPoint = {
  x: string | number | null
  values: number[]
  n: number
  mean: number | null
  sd: number | null
  sem: number | null
}

export type SeriesGroup = {
  group: number
  label: string
  code: string
  is_control: boolean
  points: SeriesPoint[]
  animals: { assignment: number; uid: string; x: string | number | null; value: number }[]
  auc?: number | null
}

export type Series = {
  measure: string
  label: string
  units: string
  shape: 'longitudinal' | 'curve' | 'endpoint'
  blinded: boolean
  auc_basis: string | null
  groups: SeriesGroup[]
}

// ── the dashboard ───────────────────────────────────────────────────────────
// One request, GET /api/overview/. Every threshold in it comes from the lab's own policy, and
// the labels arrive carrying the numbers that drew them, so the client never has to know a rule.

export type AgeBandRow = { key: string; label: string; M: number; F: number; U: number; n: number }
export type CountRow = { label: string; n: number }

export type Overview = {
  as_of: string
  policy: {
    wean_age_days: number
    wean_latest_age_days: number
    min_breeding_age_days: number
    female_retire_age_days: number
    max_adults_per_cage: number
  }
  totals: {
    mice_alive: number
    active_cages: number
    active_matings: number
    nursing_litters: number
    open_tasks: number
  }
  by_age: AgeBandRow[]
  by_sex: CountRow[]
  by_strain: CountRow[]
  cages: {
    cages: number
    empty: number
    at_limit: number
    over_limit: number
    housed: number
    places: number
    default_limit: number
    occupancy: { label: string; animals: number; n: number }[]
  }
  weaning: {
    litter: number
    cage: string
    cage_id: number | null
    birth_date: string
    age_days: number
    pups: number
    due_on: string
    stage: string
  }[]
  at_risk: {
    cage: string
    cage_id: number
    priority: number
    reasons: { task: number; title: string; priority: number }[]
  }[]
}

// A named set of tissues to take, so a necropsy is one choice instead of twelve.
export type CollectionSchema = {
  id: number
  name: string
  purpose: string
  items: { tissue: string; preservation: string; amount: number | null; amount_units: string }[]
  tissue_count: number
  notes: string
}

// ── the calendar ────────────────────────────────────────────────────────────
// Derived from the records on every request, never stored. "expected" entries are arithmetic on
// a policy number and are drawn differently from things that actually happened.

export type CalendarEntry = {
  on: string
  kind: 'birth' | 'wean_due' | 'mating_set_up' | 'litter_expected' | 'protocol_expiry' | 'task'
  certainty: 'happened' | 'expected'
  title: string
  cage: string
  detail: string
  task: number | null
  priority: number | null
}

export type DueTask = {
  task: number
  title: string
  due_on: string
  overdue_days: number
  priority: number
  cage: string
  assigned_to: string | null
}

export type CalendarMonth = {
  from: string
  to: string
  entries: CalendarEntry[]
  due_soon: DueTask[]
}
