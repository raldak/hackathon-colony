export type Level = 'ok' | 'confirm' | 'error' | 'skipped' | 'history'

export type Issue = { code: string; level: 'confirm' | 'error'; message: string; field?: string; accepted: boolean }
export type Option = { value: string; label: string }

export type Mapping = {
  key: string
  field: string
  label: string
  raw: string
  count: number
  proposed: string | null
  value: string | null
  options: Option[]
  note: string
  level: 'ok' | 'confirm'
  needs_choice: boolean
}

export type Inheritance = 'autosomal' | 'x_linked'
export type LocusPlan = { column: string; symbol: string; kind: 'floxed' | 'transgene'; inheritance: Inheritance; note: string; existing: boolean; level: 'ok' | 'confirm' }

export type MouseRow = {
  key: string
  uid: string
  sheet: string
  rows: number[]
  record: Record<string, string> & { genotypes: Record<string, string> }
  issues: Issue[]
  level: Level
  sex: string | null
  dob: string | null
  status: string | null
  status_raw: string
  cage: string
  exit_date: string | null
  genotypes: Record<string, string | null>
  parents: { mom: string | null; dad: string | null }
  project: string
  skip: boolean
  notes_extra?: string[]
}

export type FounderRow = {
  key: string; uid: string; sex: string; projects: string[]; genotype_text: string; genotypes: Record<string, string>
  wild_type: boolean; skip: boolean; issues: Issue[]; level: Level
}

export type PairRow = {
  key: string
  sheet: string
  row: number
  project: string
  cage: string
  dam: string
  sire: string
  setup_date: string | null
  sire_stay?: { joined: string | null; left: string | null }
  edits?: Record<string, string>
  litter: string
  litter_plan: { birth_date: string; born: number; weaned_on: string | null; weaned: number | null; pups: string[] } | null
  notes: string
  issues: Issue[]
  level: Level
  reason: string
  skip: boolean
}

export type Analysis = {
  error?: string
  sheets: { name: string; kind: string | null; rows: number; role: string }[]
  primary_sheet: string
  loci: LocusPlan[]
  mappings: Mapping[]
  mice: MouseRow[]
  founders: FounderRow[]
  pairs: PairRow[]
  projects: string[]
  categories: { by_project: Record<string, { alive: number; exited: number }>; by_genotype: Record<string, number> }
  open_issue_codes: Record<string, number>
  plan: {
    mice: number; founders: number; alive: number; exits: number; genotypes: number; pending_genotypes: number
    matings: number; litters: number; new_cages: string[]; cages_to_close: string[]
  }
  summary: {
    mice: Partial<Record<Level, number>>; pairs: Partial<Record<Level, number>>; founders: Partial<Record<Level, number>>
    value_checks: number; blocking: number; ready: boolean
  }
}

export type Batch = {
  id: number
  lab: number
  filename: string
  status: 'review' | 'committed' | 'discarded'
  created_by: string | null
  created_at: string
  committed_at: string | null
  result: Record<string, unknown>
  analysis?: Analysis
}

export const ISSUE_LABELS: Record<string, string> = {
  other_sheet_differs: 'Another sheet disagrees',
  duplicate_rows: 'Listed twice',
  founder_created: 'Parent created as founder',
  founder_genotype_unread: 'Founder genotype text unclear',
  transfer_check: 'Transferred: check it moved',
  x_linked_male: 'X-linked: male written as a/a',
  x_linked_male_het: 'X-linked: male can’t be heterozygous',
  x_linked_female_y: 'Female with a Y',
  wean_date_guessed: 'Wean date estimated',
  litter_more_pups_than_weaned: 'More pups than weaned',
  wean_in_future: 'Wean date in the future',
  pair_in_future: 'Pairing date in the future',
  exit_in_future: 'Event date in the future',
  repeat_litter: 'Another litter of the same pair',
  rotating_sire: 'Male moved between cages',
  litter_paternity_unclear: 'Male not there at conception',
  id_too_long: 'ID too long',
  cage_name_too_long: 'Cage name too long',
  lost_tag: 'Lost ear tag',
  unusual_id: 'Unusual ID',
  no_dob: 'No birth date',
  no_cage: 'Alive without a cage',
  no_project: 'No project',
  cage_filled_down: 'Cage from merged cell',
  genotype_exclusion: "Genotype parents can't produce",
  parent_skipped: 'Parent skipped',
  pair_date_guessed: 'Pairing date estimated',
  litter_counts_text: 'Litter counts had text',
  litter_size_guessed: 'Litter size estimated',
  litter_not_weaned: 'Litter not marked weaned',
  litter_not_imported: 'Litter not recorded',
  unclear_dob: 'Unclear date',
  status_unclear: 'Status needs a meaning',
}

export const STATUS_OPTIONS: Option[] = [
  { value: 'alive', label: 'Alive' },
  { value: 'Euthanized', label: 'Euthanized' },
  { value: 'Dead', label: 'Found dead' },
  { value: 'Missing', label: 'Missing' },
]
