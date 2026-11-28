import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import {
  accountsFor, api, BATCH_STATUS_LABELS, batchTitle, createPatchQueue, FLAG_LABELS, FLAG_TONE, formatAmount,
  pushSummary, TXN_TYPE_LABELS, type BatchDetail, type ImageInfo, type Meta, type OcrLine, type Txn,
} from '../api'

type Filter = 'all' | 'open' | 'attention'
const ATTENTION = new Set(['date_error', 'amount_error', 'low_confidence', 'sign_inferred', 'duplicate', 'duplicate_in_batch', 'no_account'])
// Vertical context around the row, in multiples of the row's line height; the last level shows the whole page.
const CONTEXT_LEVELS = [0.8, 3, 8, Infinity]

export default function Step() {
  const { id } = useParams()
  const [params, setParams] = useSearchParams()
  const [data, setData] = useState<BatchDetail | null>(null)
  const [meta, setMeta] = useState<Meta | null>(null)
  const [filter, setFilter] = useState<Filter>('all')
  const [context, setContext] = useState(0)
  const [message, setMessage] = useState<{ tone: string; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const patchQueue = useRef(createPatchQueue())

  const load = useCallback(() => api.get<BatchDetail>(`/api/batches/${id}`).then(setData), [id])
  useEffect(() => {
    load()
    api.get<Meta>('/api/firefly/meta').then(setMeta).catch(() => {})
  }, [load])

  const status = data?.batch.status
  const processing = status === 'queued' || status === 'processing'
  useEffect(() => {
    if (!processing) return
    const poll = setInterval(load, 3000)
    return () => clearInterval(poll)
  }, [processing, load])

  const txns = data?.transactions ?? []
  const visible = useMemo(() => txns.filter((t) =>
    filter === 'all' ? true
      : filter === 'open' ? !t.reviewed && t.status !== 'pushed'
        : t.flags.some((f) => ATTENTION.has(f)) || t.status === 'error'), [txns, filter])

  // Current row comes from ?row=<id> so it survives reloads and can be linked from the table.
  const rowParam = Number(params.get('row'))
  const index = Math.max(0, visible.findIndex((t) => t.id === rowParam))
  const txn: Txn | undefined = visible[index]
  const image = data?.images.find((im) => im.id === txn?.image_id)

  const goTo = useCallback((i: number) => {
    const target = visible[Math.min(Math.max(i, 0), visible.length - 1)]
    if (target) setParams({ row: String(target.id) }, { replace: true })
  }, [visible, setParams])

  // Keep the URL pointing at a row that exists in the current filter.
  useEffect(() => {
    if (visible.length && !visible.some((t) => t.id === rowParam)) goTo(0)
  }, [visible, rowParam, goTo])

  function replaceTxn(updated: Txn) {
    setData((d) => d && { ...d, transactions: d.transactions.map((t) => (t.id === updated.id ? updated : t)) })
  }

  const patch = useCallback(async (t: Txn, changes: Partial<Txn>) => {
    replaceTxn({ ...t, ...changes })
    try {
      replaceTxn(await patchQueue.current<Txn>(`/api/transactions/${t.id}`, changes))
    } catch (e) {
      setMessage({ tone: 'bad', text: (e as Error).message })
      load()
    }
  }, [load])

  const decide = useCallback(async (selected: boolean) => {
    if (!txn || txn.status === 'pushed') { goTo(index + 1); return }
    // Commit a field that is still being edited before moving on.
    if (document.activeElement instanceof HTMLElement) document.activeElement.blur()
    const nextId = visible[index + 1]?.id
    await patch(txn, { reviewed: true, selected })
    if (filter === 'open') {
      // The confirmed row drops out of the "open" list; stay on the row that took its place.
      if (nextId) setParams({ row: String(nextId) }, { replace: true })
    } else {
      goTo(index + 1)
    }
  }, [txn, index, visible, filter, patch, goTo, setParams])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return
      const typing = e.target instanceof HTMLElement && /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)
      // Enter confirms only from a text field or with nothing focused; links, selects and buttons keep their own Enter.
      const confirmTarget = e.target === document.body || (e.target instanceof HTMLInputElement && e.target.type !== 'checkbox')
      if (e.key === 'Enter' && confirmTarget) {
        e.preventDefault()
        decide(true)
      } else if (!typing) {
        if (e.key === 'ArrowRight' || e.key === 'j') goTo(index + 1)
        else if (e.key === 'ArrowLeft' || e.key === 'k') goTo(index - 1)
        else if (e.key === 's' || e.key === 'x') decide(false)
        else if (e.key === 'c') setContext((c) => (c + 1) % CONTEXT_LEVELS.length)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [decide, goTo, index])

  async function setAccount(accountId: string) {
    setBusy(true)
    try {
      setData(await api.patch<BatchDetail>(`/api/batches/${id}`, { asset_account_id: accountId || null }))
    } catch (e) {
      setMessage({ tone: 'bad', text: `Could not set the account: ${(e as Error).message}` })
    } finally { setBusy(false) }
  }

  async function push() {
    setBusy(true)
    setMessage(null)
    try {
      const { results } = await api.post<{ results: { status: string }[] }>(`/api/batches/${id}/push`)
      setMessage(pushSummary(results))
    } catch (e) {
      setMessage({ tone: 'bad', text: (e as Error).message })
    }
    await load()
    setBusy(false)
  }

  if (!data) return <section className="page">Loading…</section>

  const reviewedCount = txns.filter((t) => t.reviewed || t.status === 'pushed').length
  const toPush = txns.filter((t) => t.selected && t.status !== 'pushed')
  const allDone = txns.length > 0 && reviewedCount === txns.length

  return (
    <section className="page step">
      <div className="review-head">
        <h1>{batchTitle(data.batch, data.images)} <span className={`status ${status}`}>{BATCH_STATUS_LABELS[data.batch.status]}</span></h1>
        <label className="inline">
          Firefly account
          <select value={data.batch.asset_account_id ?? ''} disabled={busy || processing} onChange={(e) => setAccount(e.target.value)}>
            <option value="">Choose an account</option>
            {meta?.assets.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>
        <label className="inline">
          Show
          <select value={filter} onChange={(e) => setFilter(e.target.value as Filter)}>
            <option value="all">All rows</option>
            <option value="open">Not yet reviewed</option>
            <option value="attention">Needs attention</option>
          </select>
        </label>
        <div className="spacer" />
        <Link to={`/batches/${id}`}>Table view</Link>
        <button className="primary" disabled={busy || processing || !toPush.length} onClick={push}>
          Push {toPush.length} to Firefly ({formatAmount(toPush.reduce((s, t) => s + Number(t.amount ?? 0), 0).toFixed(2), txns[0]?.currency)})
        </button>
      </div>

      <div className="progress" title={`${reviewedCount} of ${txns.length} reviewed`}>
        <div style={{ width: `${txns.length ? (reviewedCount / txns.length) * 100 : 0}%` }} />
      </div>
      <p className="muted small">
        {reviewedCount} of {txns.length} reviewed{visible.length ? ` · row ${index + 1} of ${visible.length}` : ''}
        {filter !== 'all' && ` (filtered)`}
      </p>
      {processing && <p className="notice warn">Still processing — rows appear here as soon as they are ready.</p>}
      {message && <p className={`notice ${message.tone}`}>{message.text}</p>}
      {allDone && (
        <p className="notice ok">
          All rows reviewed. {toPush.length} selected — choose Push to Firefly above, or check them in the <Link to={`/batches/${id}`}>table view</Link>.
        </p>
      )}

      {!txn && !processing && (
        <p className="muted">
          {filter === 'all'
            ? <>No transactions in this import. Open the <Link to={`/batches/${id}`}>table view</Link> to reprocess it.</>
            : <>No rows match this filter. <button className="link" onClick={() => setFilter('all')}>Show all rows</button></>}
        </p>
      )}

      {txn && image && (
        <>
          <SourceCrop key={`${txn.id}-${context}`} image={image} source={sourceLines(image, txn)} context={CONTEXT_LEVELS[context]} />
          <div className="crop-tools" role="group" aria-label="Context around the row">
            <span className="muted small"><kbd>C</kbd>Context:</span>
            {['Row', 'More', 'Section', 'Page'].map((label, i) => (
              <button key={label} className={context === i ? 'active' : ''} aria-pressed={context === i} onClick={() => setContext(i)}>{label}</button>
            ))}
            <span className="muted small">{image.filename}{image.text_source === 'pdf' ? ' · PDF text layer' : ''}</span>
          </div>

          <div className="step-actions">
            <button onClick={() => goTo(index - 1)} disabled={index === 0}>← Previous</button>
            <div className="spacer" />
            {txn.status === 'pushed' ? (
              <span className="chip ok">Already pushed</span>
            ) : (
              <>
                <button onClick={() => decide(false)}>Skip row <kbd>S</kbd></button>
                <button className="primary" onClick={() => decide(true)}>Confirm &amp; next <kbd>↵</kbd></button>
              </>
            )}
            <div className="spacer" />
            <button onClick={() => goTo(index + 1)} disabled={index >= visible.length - 1}>Next →</button>
          </div>

          <div className="step-body">
            <TxnForm key={txn.id} txn={txn} meta={meta} onPatch={patch} />
            <aside className="step-side">
              <MiniMap image={image} lineIds={txn.line_ids} />
              <div className="raw">
                <div className="muted small">Read from the file</div>
                <div><span className="muted">date</span> {txn.date_raw || '—'}</div>
                <div><span className="muted">amount</span> {txn.amount_raw || '—'}</div>
                <div className="raw-lines">
                  {image.ocr_lines.filter((l) => txn.line_ids.includes(l.id)).map((l) => <span key={l.id}>{l.text}</span>)}
                </div>
              </div>
            </aside>
          </div>
        </>
      )}
    </section>
  )
}

/**
 * Lines a row was read from, plus the date line when the date came from a header above the row
 * (phone apps group rows under "Gestern", "Mo., 23. Nov." etc.).
 */
function sourceLines(image: ImageInfo, txn: Txn): { ids: number[]; dateId: number | null } {
  const ids = txn.line_ids
  const raw = txn.date_raw.trim().toLowerCase()
  const own = image.ocr_lines.filter((l) => ids.includes(l.id))
  if (!raw || !own.length || own.some((l) => l.text.toLowerCase().includes(raw))) return { ids, dateId: null }
  const top = Math.min(...own.map((l) => l.y))
  const header = image.ocr_lines
    .filter((l) => l.y < top && l.text.toLowerCase().includes(raw))
    .sort((a, b) => b.y - a.y)[0]
  return header ? { ids: [...ids, header.id], dateId: header.id } : { ids, dateId: null }
}

/** Bounding box (0..1) of a row's OCR lines, padded by `context` line heights (Infinity = whole page). */
function cropBox(lines: OcrLine[], ids: number[], context: number) {
  const boxes = lines.filter((l) => ids.includes(l.id))
  if (!boxes.length || !Number.isFinite(context)) return { x0: 0, y0: 0, x1: 1, y1: 1 }
  const lineH = Math.max(...boxes.map((b) => b.h))
  const x0 = Math.min(...boxes.map((b) => b.x))
  const x1 = Math.max(...boxes.map((b) => b.x + b.w))
  const y0 = Math.min(...boxes.map((b) => b.y))
  const y1 = Math.max(...boxes.map((b) => b.y + b.h))
  const padX = context >= 3 ? 1 : 0.03 // wider context shows the full width so columns line up
  return {
    x0: Math.max(0, x0 - padX), x1: Math.min(1, x1 + padX),
    y0: Math.max(0, y0 - lineH * context), y1: Math.min(1, y1 + lineH * context),
  }
}

/** The part of the screenshot/PDF page a row was read from, scaled up to fill the width. */
function SourceCrop({ image, source, context }: { image: ImageInfo; source: { ids: number[]; dateId: number | null }; context: number }) {
  const lineIds = source.ids
  const { x0, y0, x1, y1 } = cropBox(image.ocr_lines, lineIds, context)
  const cw = x1 - x0
  const ch = y1 - y0
  const ratio = (cw * (image.width || 1)) / (ch * (image.height || 1))
  const highlighted = new Set(lineIds)
  return (
    <div className="crop-frame">
      <div className="crop" style={{ aspectRatio: `${ratio}`, width: `min(100%, ${ratio * 45}vh)` }}>
        <div className="crop-inner" style={{ width: `${100 / cw}%`, left: `${(-x0 / cw) * 100}%`, top: `${(-y0 / ch) * 100}%` }}>
          <img src={`/api/images/${image.id}/file?s=${image.status}`} alt="" draggable={false} />
          <svg viewBox="0 0 1 1" preserveAspectRatio="none">
            {image.ocr_lines.filter((l) => highlighted.has(l.id)).map((l) => (
              <rect key={l.id} x={l.x} y={l.y} width={l.w} height={l.h} className={l.id === source.dateId ? 'hit date' : 'hit'} />
            ))}
          </svg>
        </div>
      </div>
    </div>
  )
}

/** Whole page, small, with the current row marked — for orientation. */
function MiniMap({ image, lineIds }: { image: ImageInfo; lineIds: number[] }) {
  const { x0, y0, x1, y1 } = cropBox(image.ocr_lines, lineIds, 0.3)
  // Tall phone screenshots: limit the height so the panel below stays in view.
  const aspect = (image.width || 1) / (image.height || 1)
  return (
    <div className="minimap" style={{ width: `min(100%, ${Math.round(320 * aspect)}px)` }}>
      <img src={`/api/images/${image.id}/file?s=${image.status}`} alt="" draggable={false} />
      <div className="minimap-mark" style={{ left: `${x0 * 100}%`, top: `${y0 * 100}%`, width: `${(x1 - x0) * 100}%`, height: `${(y1 - y0) * 100}%` }} />
    </div>
  )
}

function TxnForm({ txn: t, meta, onPatch }: { txn: Txn; meta: Meta | null; onPatch: (t: Txn, c: Partial<Txn>) => void }) {
  const locked = t.status === 'pushed'
  const [amount, setAmount] = useState(t.amount ?? '')
  const [counterparty, setCounterparty] = useState(t.counterparty)
  const [purpose, setPurpose] = useState(t.purpose)

  return (
    <div className="step-form">
      <div className="flags">
        {t.selected ? <span className="chip ok">Will be pushed</span> : <span className="chip warn">Skipped</span>}
        {t.reviewed && <span className="chip info">Reviewed</span>}
        {t.flags.map((f) => <span key={f} className={`chip ${FLAG_TONE[f] ?? 'info'}`}>{FLAG_LABELS[f] ?? f}</span>)}
        {t.status === 'error' && <span className="chip bad">Failed: {t.error}</span>}
      </div>
      <div className="form-grid two">
        <label>
          Date
          <input type="date" value={t.date ?? ''} disabled={locked}
            className={t.flags.includes('date_error') ? 'invalid' : ''}
            onChange={(e) => e.target.value && onPatch(t, { date: e.target.value })} />
        </label>
        <label>
          Amount ({t.currency})
          <input value={amount} disabled={locked} inputMode="decimal"
            className={`amount-big ${Number(amount) < 0 ? 'neg' : 'pos'} ${t.flags.includes('amount_error') ? 'invalid' : ''}`}
            onChange={(e) => setAmount(e.target.value)}
            onBlur={() => amount && amount !== t.amount && onPatch(t, { amount })} />
        </label>
        <label className="span2">
          Counterparty
          <input value={counterparty} disabled={locked} onChange={(e) => setCounterparty(e.target.value)}
            onBlur={() => counterparty !== t.counterparty && onPatch(t, { counterparty })} />
        </label>
        <label className="span2">
          Purpose
          <input value={purpose} disabled={locked} onChange={(e) => setPurpose(e.target.value)}
            onBlur={() => purpose !== t.purpose && onPatch(t, { purpose })} />
        </label>
        <label>
          Type
          <select value={t.type} disabled={locked} onChange={(e) => onPatch(t, { type: e.target.value as Txn['type'], counterparty_account_id: null })}>
            {Object.entries(TXN_TYPE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label>
          {t.type === 'transfer' ? 'Other own account' : 'Firefly counterparty account'}
          <select value={t.counterparty_account_id ?? ''} disabled={locked} onChange={(e) => onPatch(t, { counterparty_account_id: e.target.value || null })}>
            <option value="">{t.type === 'transfer' ? 'Choose an account' : `New: ${t.counterparty.slice(0, 30)}`}</option>
            {accountsFor(t.type, meta).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>
        <label>
          Category
          <select value={t.category ?? ''} disabled={locked || t.type === 'transfer'} onChange={(e) => onPatch(t, { category: e.target.value || null })}>
            <option value="">—</option>
            {meta?.categories.map((c) => <option key={c.id} value={c.name}>{c.name}</option>)}
          </select>
        </label>
        <label>
          Budget
          <select value={t.budget_id ?? ''} disabled={locked || t.type !== 'withdrawal'} onChange={(e) => onPatch(t, { budget_id: e.target.value || null })}>
            <option value="">—</option>
            {meta?.budgets.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        </label>
      </div>
    </div>
  )
}
