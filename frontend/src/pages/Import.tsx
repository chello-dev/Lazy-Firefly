import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type Meta, type Profile } from '../api'

export default function Import() {
  const [files, setFiles] = useState<File[]>([])
  const [profiles, setProfiles] = useState<Profile[]>([])
  const [meta, setMeta] = useState<Meta | null>(null)
  const [profileId, setProfileId] = useState('')
  const [accountId, setAccountId] = useState('')
  const [dragging, setDragging] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const navigate = useNavigate()

  useEffect(() => {
    api.get<Profile[]>('/api/profiles').then(setProfiles)
      .catch((e: Error) => setError(`Couldn't load bank profiles, so detection runs without them: ${e.message}`))
    api.get<Meta>('/api/firefly/meta').then(setMeta).catch(() => {})
  }, [])

  const add = useCallback((list: FileList | File[]) => {
    const accepted = Array.from(list).filter((f) => f.type.startsWith('image/') || isPdf(f))
    setFiles((prev) => [...prev, ...accepted])
  }, [])

  const previews = useMemo(() => files.map((f) => (isPdf(f) ? null : URL.createObjectURL(f))), [files])
  useEffect(() => () => previews.forEach((u) => u && URL.revokeObjectURL(u)), [previews])

  // Paste screenshots straight from the clipboard (⌘⇧4 → ⌃ to copy, then ⌘V).
  useEffect(() => {
    const onPaste = (e: ClipboardEvent) => {
      const items = Array.from(e.clipboardData?.files ?? [])
      if (items.length) add(items.map((f, i) => new File([f], f.name || `pasted-${Date.now()}-${i}.png`, { type: f.type })))
    }
    window.addEventListener('paste', onPaste)
    return () => window.removeEventListener('paste', onPaste)
  }, [add])

  async function submit() {
    setBusy(true)
    setError(null)
    const form = new FormData()
    files.forEach((f) => form.append('files', f))
    if (profileId) form.append('profile_id', profileId)
    if (accountId) form.append('asset_account_id', accountId)
    try {
      const { id } = await api.post<{ id: number }>('/api/batches', form)
      navigate(`/batches/${id}`)
    } catch (e) {
      setError((e as Error).message)
      setBusy(false)
    }
  }

  return (
    <section className="page narrow">
      <h1>Import screenshots or PDFs</h1>
      <button
        type="button"
        className={`dropzone ${dragging ? 'over' : ''}`}
        onClick={() => input.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); add(e.dataTransfer.files) }}
      >
        <strong>Drop screenshots or PDF statements here</strong>
        <span>or click to choose files, or paste with ⌘V · PDFs are split into pages</span>
      </button>
      <input ref={input} type="file" accept="image/*,application/pdf,.pdf" multiple hidden
        onChange={(e) => { if (e.target.files) add(e.target.files); e.target.value = '' }} />

      {files.length > 0 && (
        <ul className="filelist">
          {files.map((f, i) => (
            <li key={i}>
              {previews[i] ? <img src={previews[i]!} alt="" /> : <div className="pdf-tile">PDF</div>}
              <span>{f.name}</span>
              <button className="link" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((_, j) => j !== i))}>Remove</button>
            </li>
          ))}
        </ul>
      )}

      <div className="form-grid">
        <label>
          Bank profile
          <select value={profileId} onChange={(e) => setProfileId(e.target.value)}>
            <option value="">Detect automatically</option>
            {profiles.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
        <label>
          Firefly account
          <select value={accountId} onChange={(e) => setAccountId(e.target.value)}>
            <option value="">From profile / IBAN</option>
            {meta?.assets.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </select>
        </label>
      </div>
      {meta?.error && <p className="notice warn">Firefly is not reachable: {meta.error}</p>}
      {error && <p className="notice bad">{error}</p>}

      <button className="primary" disabled={!files.length || busy} onClick={submit}>
        {busy ? 'Uploading…' : `Process ${files.length || ''} file${files.length === 1 ? '' : 's'}`}
      </button>
    </section>
  )
}

function isPdf(f: File) {
  return f.type === 'application/pdf' || f.name.toLowerCase().endsWith('.pdf')
}
