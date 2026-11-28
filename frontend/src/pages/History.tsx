import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type BatchSummary } from '../api'

export default function History() {
  const [batches, setBatches] = useState<BatchSummary[]>([])
  const [error, setError] = useState<string | null>(null)

  const load = () => api.get<BatchSummary[]>('/api/batches').then(setBatches).catch((e) => setError(e.message))
  useEffect(() => { load() }, [])

  async function undo(id: number) {
    if (!confirm('Delete all pushed transactions of this batch from Firefly?')) return
    try { await api.post(`/api/batches/${id}/undo`); load() } catch (e) { setError((e as Error).message) }
  }

  async function remove(id: number) {
    if (!confirm('Delete this batch and its screenshots locally? (Firefly is not touched)')) return
    await api.del(`/api/batches/${id}`)
    load()
  }

  return (
    <section className="page">
      <h1>History</h1>
      {error && <p className="notice bad">{error}</p>}
      <table className="grid">
        <thead>
          <tr><th>#</th><th>Created</th><th>Status</th><th>Images</th><th>Pending</th><th>Pushed</th><th>Errors</th><th /></tr>
        </thead>
        <tbody>
          {batches.map((b) => (
            <tr key={b.id}>
              <td><Link to={`/batches/${b.id}`}>{b.id}</Link></td>
              <td>{new Date(b.created_at).toLocaleString('de-CH')}</td>
              <td><span className={`status ${b.status}`}>{b.status}</span></td>
              <td>{b.images}</td>
              <td>{b.pending}</td>
              <td>{b.pushed}</td>
              <td>{b.errors}</td>
              <td className="actions">
                <Link to={`/batches/${b.id}`}>open</Link>
                {b.pushed > 0 && <button className="link" onClick={() => undo(b.id)}>undo</button>}
                {b.pushed === 0 && <button className="link" onClick={() => remove(b.id)}>delete</button>}
              </td>
            </tr>
          ))}
          {!batches.length && <tr><td colSpan={8} className="empty">No imports yet.</td></tr>}
        </tbody>
      </table>
    </section>
  )
}
