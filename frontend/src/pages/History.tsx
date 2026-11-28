import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, BATCH_STATUS_LABELS, type BatchSummary } from '../api'

export default function History() {
  const [batches, setBatches] = useState<BatchSummary[]>([])
  const [error, setError] = useState<string | null>(null)

  const load = () => api.get<BatchSummary[]>('/api/batches').then(setBatches).catch((e) => setError(e.message))
  useEffect(() => { load() }, [])

  async function undo(id: number) {
    if (!confirm('Delete every transaction this import pushed to Firefly? This can\'t be undone.')) return
    try { await api.post(`/api/batches/${id}/undo`); load() } catch (e) { setError((e as Error).message) }
  }

  async function remove(id: number) {
    if (!confirm('Delete this import and its screenshots from this Mac? Firefly isn\'t affected.')) return
    try { await api.del(`/api/batches/${id}`) } catch (e) { setError(`Couldn't delete the import: ${(e as Error).message}`) }
    load()
  }

  return (
    <section className="page">
      <h1>History</h1>
      {error && <p className="notice bad">{error}</p>}
      <table className="grid">
        <thead>
          <tr><th>Imported</th><th>Status</th><th>Images</th><th>Pending</th><th>Pushed</th><th>Errors</th><th><span className="sr-only">Actions</span></th></tr>
        </thead>
        <tbody>
          {batches.map((b) => (
            <tr key={b.id}>
              <td><Link to={`/batches/${b.id}`}>{new Date(b.created_at).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}</Link></td>
              <td><span className={`status ${b.status}`}>{BATCH_STATUS_LABELS[b.status]}</span></td>
              <td>{b.images}</td>
              <td>{b.pending}</td>
              <td>{b.pushed}</td>
              <td>{b.errors}</td>
              <td className="actions">
                <Link to={`/batches/${b.id}`}>Open</Link>
                {b.pushed > 0 && <button className="link destructive" onClick={() => undo(b.id)}>Undo push…</button>}
                {b.pushed === 0 && <button className="link" onClick={() => remove(b.id)}>Delete…</button>}
              </td>
            </tr>
          ))}
          {!batches.length && <tr><td colSpan={7} className="empty">No imports yet. <Link to="/import">Import screenshots</Link></td></tr>}
        </tbody>
      </table>
    </section>
  )
}
