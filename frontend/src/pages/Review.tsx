import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  api, BATCH_STATUS_LABELS, batchTitle, FLAG_LABELS, FLAG_TONE, formatAmount, pushSummary, TXN_TYPE_LABELS,
  type BatchDetail, type Meta, type Txn,
} from '../api'
import MoreMenu from '../components/MoreMenu'
import Screenshot, { Lightbox } from '../components/Screenshot'

const IMAGE_STEPS: Record<string, string> = {
  queued: 'Waiting', ocr: 'Reading text', extracting: 'Extracting with LLM', done: 'Done', error: 'Failed',
}

export default function Review() {
  const { id } = useParams()
  const [data, setData] = useState<BatchDetail | null>(null)
  const [meta, setMeta] = useState<Meta | null>(null)
  const [imageIdx, setImageIdx] = useState(0)
  const [enlarged, setEnlarged] = useState(false)
  const [hover, setHover] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [step, setStep] = useState<string | null>(null)
  const [message, setMessage] = useState<{ tone: string; text: string } | null>(null)

  const load = useCallback(() => api.get<BatchDetail>(`/api/batches/${id}`).then(setData), [id])

  useEffect(() => {
    load()
    api.get<Meta>('/api/firefly/meta').then(setMeta).catch(() => {})
  }, [load])

  // Live progress while the batch is processing.
  const status = data?.batch.status
  useEffect(() => {
    if (status !== 'queued' && status !== 'processing') return
    const source = new EventSource(`/api/batches/${id}/events`)
    const refresh = () => load()
    source.addEventListener('image', refresh)
    source.addEventListener('batch', (e) => {
      try { setStep(JSON.parse((e as MessageEvent).data).step ?? null) } catch { /* ignore */ }
      refresh()
    })
    const poll = setInterval(refresh, 5000) // fallback if an event was missed
    return () => { source.close(); clearInterval(poll) }
  }, [id, status, load])

  const txns = data?.transactions ?? []
  const image = data?.images[imageIdx]
  const highlighted = useMemo(() => {
    const t = txns.find((t) => t.id === hover)
    return new Set(t && t.image_id === image?.id ? t.line_ids : [])
  }, [hover, txns, image])

  function replaceTxn(updated: Txn) {
    setData((d) => d && { ...d, transactions: d.transactions.map((t) => (t.id === updated.id ? updated : t)) })
  }

  async function patch(txn: Txn, changes: Partial<Txn>) {
    replaceTxn({ ...txn, ...changes })
    try {
      replaceTxn(await api.patch<Txn>(`/api/transactions/${txn.id}`, changes))
    } catch (e) {
      setMessage({ tone: 'bad', text: (e as Error).message })
      load()
    }
  }

  async function setAccount(accountId: string) {
    setBusy(true)
    setMessage(null)
    try {
      setData(await api.patch<BatchDetail>(`/api/batches/${id}`, { asset_account_id: accountId || null }))
    } catch (e) {
      setMessage({ tone: 'bad', text: `Could not set the account: ${(e as Error).message}` })
      load()
    } finally { setBusy(false) }
  }

  async function push() {
    setBusy(true)
    setMessage(null)
    try {
      const { results } = await api.post<{ results: { status: string; error: string | null }[] }>(`/api/batches/${id}/push`)
      setMessage(pushSummary(results))
    } catch (e) {
      setMessage({ tone: 'bad', text: (e as Error).message })
    }
    await load()
    setBusy(false)
  }

  async function action(path: string, confirmText?: string) {
    if (confirmText && !confirm(confirmText)) return
    setBusy(true)
    try { await api.post(path) } catch (e) { setMessage({ tone: 'bad', text: (e as Error).message }) }
    await load()
    setBusy(false)
  }

  if (!data) return <section className="page">Loading…</section>
  const processing = status === 'queued' || status === 'processing'
  const selectedCount = txns.filter((t) => t.selected && t.status !== 'pushed').length
  const currency = txns[0]?.currency || 'CHF'
  const total = txns.filter((t) => t.selected && t.status !== 'pushed').reduce((s, t) => s + Number(t.amount ?? 0), 0)

  return (
    <section className="page review">
      <div className="review-head">
        <h1>{batchTitle(data.batch, data.images)} <span className={`status ${status}`}>{BATCH_STATUS_LABELS[data.batch.status]}</span></h1>
        <label className="inline">
          Firefly account
          <select value={data.batch.asset_account_id ?? ''} disabled={busy || processing}
            title={processing ? 'Available when processing has finished' : undefined}
            onChange={(e) => setAccount(e.target.value)}>
            <option value="">Choose an account</option>
            {meta?.assets.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>
        <div className="spacer" />
        {txns.length > 0 && (
          <Link className="button-link" to={`/batches/${id}/step`}>
            Review one by one ({txns.filter((t) => t.reviewed || t.status === 'pushed').length}/{txns.length})
          </Link>
        )}
        <MoreMenu items={[
          {
            label: 'Reprocess…', disabled: busy || processing,
            onSelect: () => action(`/api/batches/${id}/reprocess`, 'Run OCR and extraction again? Your edits in this import will be lost.'),
          },
          ...(txns.some((t) => t.status === 'pushed') ? [{
            label: 'Undo push…', destructive: true, disabled: busy,
            onSelect: () => action(`/api/batches/${id}/undo`, 'Delete every transaction this import pushed to Firefly? This can\'t be undone.'),
          }] : []),
        ]} />
        <button className="primary" disabled={busy || processing || !selectedCount} onClick={push}>
          Push {selectedCount} to Firefly ({formatAmount(total.toFixed(2), currency)})
        </button>
      </div>
      {data.batch.error && <p className="notice bad">{data.batch.error}</p>}
      {meta?.error && <p className="notice warn">Firefly not reachable — matching and duplicate checks are disabled. {meta.error}</p>}
      {message && <p className={`notice ${message.tone}`}>{message.text}</p>}

      <div className="review-body">
        <aside className="viewer">
          {data.images.length > 1 && (
            <div className="tabs">
              {data.images.map((img, i) => (
                <button key={img.id} className={i === imageIdx ? 'active' : ''} onClick={() => setImageIdx(i)}>{img.filename}</button>
              ))}
            </div>
          )}
          {image && (
            <>
              <p className="muted small">
                {IMAGE_STEPS[image.status] ?? image.status}
                {image.status === 'done' && (image.text_source === 'pdf' ? ' · PDF text layer' : ' · OCR')}
                {image.detected_bank && ` · ${image.detected_bank}`}
                {image.detected_iban && ` · ${image.detected_iban}`}
              </p>
              {image.error && <p className="notice bad">{image.error}</p>}
              <Screenshot key={image.id} image={image} highlighted={highlighted} onEnlarge={() => setEnlarged(true)} />
            </>
          )}
        </aside>
        {enlarged && data.images.length > 0 && (
          <Lightbox images={data.images} index={imageIdx} highlighted={highlighted}
            onIndex={setImageIdx} onClose={() => setEnlarged(false)} />
        )}

        <div className="table-wrap">
          {processing && (
            <p className="notice warn">
              {!txns.length || data.images.some((im) => im.status !== 'done' && im.status !== 'error')
                ? 'Reading screenshots… usually 10–30 s per image or page.'
                : `Matching accounts, checking duplicates${step ? ` and ${step}` : ''}… the account and push controls unlock when this finishes.`}
            </p>
          )}
          {!processing && !txns.length && (
            <p className="muted">
              No transactions found. Check the bank profile's layout hints in <Link to="/settings">Settings</Link>,
              then choose More › Reprocess.
            </p>
          )}
          {txns.length > 0 && (
            <table className="grid edit">
              <thead>
                <tr>
                  <th><input type="checkbox" aria-label="Select all rows" checked={txns.filter((t) => t.status !== 'pushed').every((t) => t.selected)}
                    onChange={(e) => txns.filter((t) => t.status !== 'pushed' && t.selected !== e.target.checked).forEach((t) => patch(t, { selected: e.target.checked }))} /></th>
                  <th>Date</th><th>Amount</th><th>Counterparty</th><th>Purpose</th><th>Type</th>
                  <th>Account</th><th>Category</th><th>Budget</th><th>Status</th>
                </tr>
              </thead>
              <tbody>
                {txns.map((t) => (
                  <Row key={t.id} txn={t} meta={meta} onPatch={patch}
                    active={hover === t.id}
                    onHover={(h) => { setHover(h ? t.id : null); if (h) { const i = data.images.findIndex((im) => im.id === t.image_id); if (i >= 0) setImageIdx(i) } }}
                    onUndo={() => action(`/api/transactions/${t.id}/undo`, 'Delete this transaction from Firefly? This can\'t be undone.')} />
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </section>
  )
}

interface RowProps {
  txn: Txn; meta: Meta | null; active: boolean
  onPatch: (t: Txn, c: Partial<Txn>) => void; onHover: (h: boolean) => void; onUndo: () => void
}

function Row({ txn: t, meta, active, onPatch, onHover, onUndo }: RowProps) {
  const locked = t.status === 'pushed'
  const accounts = t.type === 'transfer' ? meta?.assets : t.type === 'deposit' ? meta?.revenue : meta?.expense
  const name = t.counterparty || `row ${t.position + 1}`
  const text = (field: 'counterparty' | 'purpose') => (
    <input defaultValue={t[field]} disabled={locked} key={`${t.id}-${field}-${t[field]}`}
      aria-label={field === 'counterparty' ? `Counterparty, row ${t.position + 1}` : `Purpose, ${name}`}
      onBlur={(e) => e.target.value !== t[field] && onPatch(t, { [field]: e.target.value })} />
  )

  return (
    <tr className={`${active ? 'active' : ''} ${!t.selected && !locked ? 'dim' : ''} ${locked ? 'locked' : ''}`}
      onMouseEnter={() => onHover(true)} onMouseLeave={() => onHover(false)}
      onFocus={() => onHover(true)}
      onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) onHover(false) }}>
      <td><input type="checkbox" aria-label={`Include ${name}`} checked={t.selected} disabled={locked} onChange={(e) => onPatch(t, { selected: e.target.checked })} /></td>
      <td>
        <input type="date" aria-label={`Date, ${name}`} value={t.date ?? ''} disabled={locked} title={`OCR: ${t.date_raw}`}
          className={t.flags.includes('date_error') ? 'invalid' : ''}
          onChange={(e) => e.target.value && onPatch(t, { date: e.target.value })} />
      </td>
      <td>
        <input className={`amount ${Number(t.amount) < 0 ? 'neg' : 'pos'} ${t.flags.includes('amount_error') ? 'invalid' : ''}`}
          defaultValue={t.amount ?? ''} key={`${t.id}-amt-${t.amount}`} disabled={locked} title={`OCR: ${t.amount_raw}`}
          aria-label={`Amount, ${name}`} inputMode="decimal"
          onBlur={(e) => e.target.value && e.target.value !== t.amount && onPatch(t, { amount: e.target.value })} />
      </td>
      <td>{text('counterparty')}</td>
      <td>{text('purpose')}</td>
      <td>
        <select aria-label={`Type, ${name}`} value={t.type} disabled={locked} onChange={(e) => onPatch(t, { type: e.target.value as Txn['type'], counterparty_account_id: null })}>
          {Object.entries(TXN_TYPE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </td>
      <td>
        <select aria-label={`Account, ${name}`} value={t.counterparty_account_id ?? ''} disabled={locked} onChange={(e) => onPatch(t, { counterparty_account_id: e.target.value || null })}>
          <option value="">{t.type === 'transfer' ? 'Choose an account' : `New: ${t.counterparty.slice(0, 24)}`}</option>
          {accounts?.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </select>
      </td>
      <td>
        <select aria-label={`Category, ${name}`} value={t.category ?? ''} disabled={locked || t.type === 'transfer'} onChange={(e) => onPatch(t, { category: e.target.value || null })}>
          <option value="">—</option>
          {meta?.categories.map((c) => <option key={c.id} value={c.name}>{c.name}</option>)}
        </select>
      </td>
      <td>
        <select aria-label={`Budget, ${name}`} value={t.budget_id ?? ''} disabled={locked || t.type !== 'withdrawal'} onChange={(e) => onPatch(t, { budget_id: e.target.value || null })}>
          <option value="">—</option>
          {meta?.budgets.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
        </select>
      </td>
      <td className="flags">
        {t.reviewed && t.status !== 'pushed' && <span className="chip info">Reviewed</span>}
        {t.flags.map((f) => <span key={f} className={`chip ${FLAG_TONE[f] ?? 'info'}`}>{FLAG_LABELS[f] ?? f}</span>)}
        {t.status === 'pushed' && (
          <>
            <span className="chip ok">Pushed</span>
            <button className="link" onClick={onUndo} aria-label={`Undo push of ${name}`}>Undo</button>
          </>
        )}
        {t.status === 'error' && <span className="chip bad" title={t.error ?? ''}>Failed: {t.error}</span>}
        <Link className="link small" to={`/batches/${t.batch_id}/step?row=${t.id}`} title="Check this row with its source"
          aria-label={`Check ${name} with its source`}>Check</Link>
      </td>
    </tr>
  )
}
