import { useEffect, useRef, useState } from 'react'
import { api, type Meta, type Profile, type Rule, type Settings } from '../api'
import { useUndoableDelete } from '../useUndoableDelete'

type Section = 'firefly' | 'models'

/** Brief confirmation next to a section heading after a setting saves automatically. */
function useSaved() {
  const [saved, setSaved] = useState<Section | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => () => clearTimeout(timer.current), [])
  return {
    saved,
    flash: (section: Section) => {
      clearTimeout(timer.current)
      setSaved(section)
      timer.current = setTimeout(() => setSaved(null), 2500)
    },
  }
}

function UndoNotice({ label, onUndo }: { label: string; onUndo: () => void }) {
  return (
    <p className="notice info" role="status">
      Deleted {label}. <button className="link" onClick={onUndo}>Undo</button>
    </p>
  )
}

const EMPTY_PROFILE: Profile = { name: '', asset_account_id: '', asset_account_name: '', currency: 'CHF', keywords: '', iban_fragment: '', hints: '' }

export default function SettingsPage() {
  const [settings, setSettings] = useState<Settings | null>(null)
  const [meta, setMeta] = useState<Meta | null>(null)
  const [test, setTest] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const { saved, flash } = useSaved()

  useEffect(() => {
    api.get<Settings>('/api/settings').then(setSettings).catch((e) => setError(`Couldn't load settings: ${e.message}`))
    api.get<Meta>('/api/firefly/meta').then(setMeta).catch(() => {})
  }, [])

  async function update(section: Section, changes: Partial<Settings>) {
    setError(null)
    try {
      setSettings(await api.patch<Settings>('/api/settings', changes))
      flash(section)
    } catch (e) {
      setError(`Couldn't save the setting: ${(e as Error).message}`)
    }
  }

  async function testFirefly() {
    setTest('Testing…')
    try {
      const r = await api.post<{ ok: boolean; version?: string; error?: string }>('/api/settings/test-firefly')
      setTest(r.ok ? `Connected to Firefly III ${r.version}` : `Couldn't connect: ${r.error}. Check FIREFLY_URL and FIREFLY_TOKEN in .env.`)
      if (r.ok) api.get<Meta>('/api/firefly/meta?refresh=true').then(setMeta).catch(() => {})
    } catch (e) {
      setTest(`Couldn't reach the Lazy Firefly backend: ${(e as Error).message}`)
    }
  }

  if (!settings) return <section className="page narrow">{error ?? 'Loading…'}</section>

  return (
    <section className="page narrow">
      <h1>Settings</h1>
      {error && <p className="notice bad">{error}</p>}

      <h2>Firefly III {saved === 'firefly' && <span className="saved" role="status">Saved</span>}</h2>
      <p className="muted">URL and token are set in <code>.env</code> (FIREFLY_URL, FIREFLY_TOKEN).</p>
      <dl className="kv">
        <dt>URL</dt><dd>{settings.firefly_url || <em>not set</em>}</dd>
        <dt>Token</dt><dd>{settings.firefly_token_set ? 'set' : <em>not set</em>}</dd>
      </dl>
      <div className="row">
        <button onClick={testFirefly}>Test connection</button>
        {test && <span className="muted" role="status">{test}</span>}
      </div>
      <label className="check">
        <input type="checkbox" checked={settings.firefly_dry_run} onChange={(e) => update('firefly', { firefly_dry_run: e.target.checked })} />
        Dry run — log payloads instead of creating transactions
      </label>

      <h2>Local models {saved === 'models' && <span className="saved" role="status">Saved</span>}</h2>
      {settings.ollama_error && <p className="notice bad">Ollama not reachable at {settings.ollama_url}: {settings.ollama_error}</p>}
      <div className="form-grid">
        <label>
          LLM (extraction & categories)
          <select value={settings.llm_model} onChange={(e) => update('models', { llm_model: e.target.value })}>
            {!settings.ollama_models.includes(settings.llm_model) && <option>{settings.llm_model}</option>}
            {settings.ollama_models.map((m) => <option key={m}>{m}</option>)}
          </select>
        </label>
        <label>
          OCR engine
          <select value={settings.ocr_engine} onChange={(e) => update('models', { ocr_engine: e.target.value })}>
            <option value="apple_vision">Apple Vision (built-in)</option>
            <option value="paddle">PaddleOCR (needs extra install)</option>
          </select>
        </label>
        <label>
          Vision model for cross-check
          <select value={settings.vlm_model} onChange={(e) => update('models', { vlm_model: e.target.value })}>
            {!settings.ollama_models.includes(settings.vlm_model) && <option>{settings.vlm_model}</option>}
            {settings.ollama_models.map((m) => <option key={m}>{m}</option>)}
          </select>
        </label>
      </div>
      <label className="check">
        <input type="checkbox" checked={settings.vlm_crosscheck} onChange={(e) => update('models', { vlm_crosscheck: e.target.checked })} />
        Re-read unclear rows with the vision model
      </label>

      <Profiles meta={meta} defaultCurrency={settings.default_currency} />
      <Rules meta={meta} />
    </section>
  )
}

function Profiles({ meta, defaultCurrency }: { meta: Meta | null; defaultCurrency: string }) {
  const [profiles, setProfiles] = useState<Profile[]>([])
  const [editing, setEditing] = useState<Profile | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)
  const load = () => api.get<Profile[]>('/api/profiles').then(setProfiles)
    .catch((e: Error) => setError(`Couldn't load bank profiles: ${e.message}`))
  useEffect(() => { load() }, [])
  const deletion = useUndoableDelete((id) => api.del(`/api/profiles/${id}`), load, setError)

  async function save() {
    if (!editing) return
    setSaving(true)
    setError(null)
    const account = meta?.assets.find((a) => a.id === editing.asset_account_id)
    const body = { ...editing, asset_account_name: account?.name ?? editing.asset_account_name }
    try {
      if (editing.id) await api.put(`/api/profiles/${editing.id}`, body)
      else await api.post('/api/profiles', body)
      setEditing(null)
      load()
    } catch (e) {
      setError(`Couldn't save the profile: ${(e as Error).message}`)
    } finally { setSaving(false) }
  }

  return (
    <>
      <h2>Bank profiles</h2>
      <p className="muted">A profile links a bank's screenshots to a Firefly account. Keywords or an IBAN fragment found in the screenshot select it automatically.</p>
      {error && <p className="notice bad">{error}</p>}
      {deletion.pending && <UndoNotice label={`profile “${deletion.pending.label}”`} onUndo={deletion.undo} />}
      <table className="grid">
        <thead><tr><th>Name</th><th>Account</th><th>Keywords</th><th>IBAN</th><th><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>
          {profiles.filter((p) => p.id !== deletion.pending?.id).map((p) => (
            <tr key={p.id}>
              <td>{p.name}</td><td>{p.asset_account_name}</td><td>{p.keywords}</td><td>{p.iban_fragment}</td>
              <td className="actions">
                <button className="link" aria-label={`Edit ${p.name}`} onClick={() => setEditing(p)}>Edit</button>
                <button className="link" aria-label={`Delete ${p.name}`} onClick={() => deletion.remove(p.id!, p.name)}>Delete</button>
              </td>
            </tr>
          ))}
          {!profiles.length && <tr><td colSpan={5} className="empty">No profiles yet.</td></tr>}
        </tbody>
      </table>
      {editing ? (
        <div className="card">
          <div className="form-grid">
            <label>Name<input value={editing.name} onChange={(e) => setEditing({ ...editing, name: e.target.value })} /></label>
            <label>
              Firefly account
              <select value={editing.asset_account_id} onChange={(e) => setEditing({ ...editing, asset_account_id: e.target.value })}>
                <option value="">Choose an account</option>
                {meta?.assets.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </select>
            </label>
            <label>Keywords (comma-separated)<input value={editing.keywords} placeholder="Sparkasse, S-App" onChange={(e) => setEditing({ ...editing, keywords: e.target.value })} /></label>
            <label>IBAN fragment<input value={editing.iban_fragment} placeholder="DE12 3456" onChange={(e) => setEditing({ ...editing, iban_fragment: e.target.value })} /></label>
            <label>Currency<input value={editing.currency} onChange={(e) => setEditing({ ...editing, currency: e.target.value })} /></label>
          </div>
          <label>Layout hints for the LLM
            <textarea rows={2} value={editing.hints} placeholder="e.g. debits are shown in red without a minus sign"
              onChange={(e) => setEditing({ ...editing, hints: e.target.value })} />
          </label>
          <div className="row">
            <button className="primary" disabled={!editing.name || !editing.asset_account_id || saving} onClick={save}>{saving ? 'Saving…' : 'Save profile'}</button>
            <button onClick={() => setEditing(null)}>Cancel</button>
          </div>
        </div>
      ) : (
        <button onClick={() => setEditing({ ...EMPTY_PROFILE, currency: defaultCurrency })}>Add profile</button>
      )}
    </>
  )
}

function Rules({ meta }: { meta: Meta | null }) {
  const [rules, setRules] = useState<Rule[]>([])
  const [error, setError] = useState<string | null>(null)
  const load = () => api.get<Rule[]>('/api/rules').then(setRules)
    .catch((e: Error) => setError(`Couldn't load rules: ${e.message}`))
  useEffect(() => { load() }, [])
  const deletion = useUndoableDelete((id) => api.del(`/api/rules/${id}`), load, setError)
  const budgetName = (id: string | null) => meta?.budgets.find((b) => b.id === id)?.name ?? id ?? ''

  async function edit(rule: Rule, changes: Partial<Rule>) {
    setError(null)
    try { await api.put(`/api/rules/${rule.id}`, { ...rule, ...changes }) } catch (e) { setError(`Couldn't update the rule: ${(e as Error).message}`) }
    load()
  }

  return (
    <>
      <h2>Learned rules</h2>
      <p className="muted">Created when you correct an account, category or budget during review. Applied to matching counterparties next time.</p>
      {error && <p className="notice bad">{error}</p>}
      {deletion.pending && <UndoNotice label={`rule “${deletion.pending.label}”`} onUndo={deletion.undo} />}
      <table className="grid">
        <thead><tr><th>Counterparty contains</th><th>Account</th><th>Category</th><th>Budget</th><th>Used</th><th><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>
          {rules.filter((r) => r.id !== deletion.pending?.id).map((r) => (
            <tr key={r.id}>
              <td><input aria-label={`Pattern for rule ${r.pattern}`} defaultValue={r.pattern} onBlur={(e) => e.target.value !== r.pattern && edit(r, { pattern: e.target.value })} /></td>
              <td>{r.counterparty_name ?? '—'}</td>
              <td>
                <select aria-label={`Category for ${r.pattern}`} value={r.category ?? ''} onChange={(e) => edit(r, { category: e.target.value || null })}>
                  <option value="">—</option>
                  {meta?.categories.map((c) => <option key={c.id}>{c.name}</option>)}
                  {r.category && !meta?.categories.some((c) => c.name === r.category) && <option>{r.category}</option>}
                </select>
              </td>
              <td>{budgetName(r.budget_id) || '—'}</td>
              <td>{r.hits}</td>
              <td className="actions"><button className="link" aria-label={`Delete rule ${r.pattern}`} onClick={() => deletion.remove(r.id!, r.pattern)}>Delete</button></td>
            </tr>
          ))}
          {!rules.length && <tr><td colSpan={6} className="empty">No rules learned yet.</td></tr>}
        </tbody>
      </table>
    </>
  )
}
