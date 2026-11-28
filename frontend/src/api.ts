export type Flag =
  | 'date_error' | 'amount_error' | 'sign_inferred' | 'low_confidence' | 'duplicate'
  | 'duplicate_in_batch' | 'transfer' | 'rule' | 'no_account' | 'vlm_corrected'

export interface OcrLine { id: number; text: string; x: number; y: number; w: number; h: number; confidence: number }

export interface ImageInfo {
  id: number; batch_id: number; filename: string; width: number; height: number
  ocr_lines: OcrLine[]; layout_text: string; detected_bank: string | null; detected_iban: string | null
  source_pdf: string | null; page: number | null; text_source: 'ocr' | 'pdf'
  status: string; error: string | null
}

export interface Txn {
  id: number; batch_id: number; image_id: number; position: number
  date_raw: string; amount_raw: string; date: string | null; amount: string | null; currency: string
  counterparty: string; purpose: string; line_ids: number[]; confidence: number
  type: 'withdrawal' | 'deposit' | 'transfer'; counterparty_account_id: string | null
  category: string | null; budget_id: string | null; flags: Flag[]; duplicate_of: string | null
  user_edited: string[]; reviewed: boolean; selected: boolean; status: 'pending' | 'pushed' | 'error' | 'skipped'
  firefly_id: string | null; error: string | null
}

export interface Batch {
  id: number; created_at: string; profile_id: number | null; asset_account_id: string | null
  status: 'queued' | 'processing' | 'review' | 'done' | 'error'; error: string | null
}

export interface BatchSummary extends Batch { images: number; pending: number; pushed: number; errors: number }
export interface BatchDetail { batch: Batch; images: ImageInfo[]; transactions: Txn[] }

export interface Account { id: string; name: string; iban: string | null; currency_code: string | null }
export interface Meta {
  assets: Account[]; expense: Account[]; revenue: Account[]
  categories: { id: string; name: string }[]; budgets: { id: string; name: string }[]; error?: string
}

export interface Profile {
  id?: number; name: string; asset_account_id: string; asset_account_name: string; currency: string
  keywords: string; iban_fragment: string; hints: string
}

export interface Rule {
  id?: number; pattern: string; counterparty_account_id: string | null; counterparty_name: string | null
  category: string | null; budget_id: string | null; hits?: number
}

export interface Settings {
  firefly_url: string; firefly_token_set: boolean; firefly_dry_run: boolean; ollama_url: string
  llm_model: string; vlm_model: string; vlm_crosscheck: boolean; ocr_engine: string; default_currency: string
  ollama_models: string[]; ollama_error: string | null
}

async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  const init: RequestInit = { method }
  if (body instanceof FormData) init.body = body
  else if (body !== undefined) {
    init.body = JSON.stringify(body)
    init.headers = { 'Content-Type': 'application/json' }
  }
  const res = await fetch(url, init)
  if (!res.ok) {
    let detail = res.statusText
    try { detail = (await res.json()).detail ?? detail } catch { /* not JSON */ }
    throw new Error(typeof detail === 'string' ? detail : JSON.stringify(detail))
  }
  return res.json() as Promise<T>
}

export const api = {
  get: <T,>(url: string) => request<T>('GET', url),
  post: <T,>(url: string, body?: unknown) => request<T>('POST', url, body ?? {}),
  patch: <T,>(url: string, body: unknown) => request<T>('PATCH', url, body),
  put: <T,>(url: string, body: unknown) => request<T>('PUT', url, body),
  del: <T,>(url: string) => request<T>('DELETE', url),
}

export const FLAG_LABELS: Record<Flag, string> = {
  date_error: 'date unreadable',
  amount_error: 'amount unreadable',
  sign_inferred: 'sign inferred',
  low_confidence: 'low OCR confidence',
  duplicate: 'already in Firefly',
  duplicate_in_batch: 'duplicate in batch',
  transfer: 'transfer',
  rule: 'rule applied',
  no_account: 'no account',
  vlm_corrected: 'VLM corrected',
}

export const FLAG_TONE: Record<Flag, 'bad' | 'warn' | 'info'> = {
  date_error: 'bad', amount_error: 'bad', no_account: 'bad',
  duplicate: 'warn', duplicate_in_batch: 'warn', low_confidence: 'warn', sign_inferred: 'warn',
  transfer: 'info', rule: 'info', vlm_corrected: 'info',
}

export function formatAmount(amount: string | null, currency = 'CHF'): string {
  if (amount === null) return '—'
  return new Intl.NumberFormat('de-CH', { style: 'currency', currency }).format(Number(amount))
}


/** Firefly accounts a row's counterparty can be booked against, depending on its type. */
export function accountsFor(type: Txn['type'], meta: Meta | null): Account[] {
  if (!meta) return []
  return type === 'transfer' ? meta.assets : type === 'deposit' ? meta.revenue : meta.expense
}

/** Serialises PATCHes so responses can never arrive out of order and overwrite newer edits. */
export function createPatchQueue() {
  let chain: Promise<unknown> = Promise.resolve()
  return <T,>(url: string, body: unknown): Promise<T> => {
    const next = chain.then(() => api.patch<T>(url, body))
    chain = next.catch(() => undefined)
    return next
  }
}
