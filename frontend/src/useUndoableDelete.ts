import { useCallback, useEffect, useRef, useState } from 'react'

const UNDO_WINDOW_MS = 6000

interface Pending { id: number; label: string }

/**
 * Deletes after a short grace period so people can undo. The row disappears at once; the request is
 * only sent when the undo window closes, another delete starts, or the component unmounts.
 */
export function useUndoableDelete(commit: (id: number) => Promise<unknown>, onCommitted: () => void, onError: (message: string) => void) {
  const [pending, setPending] = useState<Pending | null>(null)
  const pendingRef = useRef<Pending | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const callbacks = useRef({ commit, onCommitted, onError })
  useEffect(() => { callbacks.current = { commit, onCommitted, onError } })

  const flush = useCallback(() => {
    clearTimeout(timer.current)
    const item = pendingRef.current
    pendingRef.current = null
    setPending(null)
    if (!item) return
    callbacks.current.commit(item.id)
      .then(() => callbacks.current.onCommitted())
      .catch((e: Error) => {
        callbacks.current.onError(`Couldn't delete ${item.label}: ${e.message}`)
        callbacks.current.onCommitted()
      })
  }, [])

  const remove = useCallback((id: number, label: string) => {
    flush()
    pendingRef.current = { id, label }
    setPending(pendingRef.current)
    timer.current = setTimeout(flush, UNDO_WINDOW_MS)
  }, [flush])

  const undo = useCallback(() => {
    clearTimeout(timer.current)
    pendingRef.current = null
    setPending(null)
  }, [])

  useEffect(() => flush, [flush])

  return { pending, remove, undo }
}
