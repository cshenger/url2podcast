import { useEffect, useMemo, useRef } from 'react'
import type { DialogueLine } from '@/lib/types'

interface TranscriptProps {
  lines: DialogueLine[]
  currentTime: number
  onSeek: (seconds: number) => void
}

/**
 * 逐句文稿：播放时高亮当前这句并让它留在窗口中部，点任意一句跳转。
 */
export function Transcript({ lines, currentTime, onSeek }: TranscriptProps) {
  const containerRef = useRef<HTMLDivElement | null>(null)
  /** 用户手动滚动后，暂时暂停自动跟随，避免回看时被拽回当前句。 */
  const followPausedUntil = useRef(0)

  useEffect(() => {
    const node = containerRef.current
    if (!node) return
    const pause = () => {
      followPausedUntil.current = Date.now() + 6000
    }
    node.addEventListener('wheel', pause, { passive: true })
    node.addEventListener('touchmove', pause, { passive: true })
    return () => {
      node.removeEventListener('wheel', pause)
      node.removeEventListener('touchmove', pause)
    }
  }, [])

  const timed = useMemo(
    () => lines.filter((line) => typeof line.start === 'number'),
    [lines],
  )

  const timedIndex = useMemo(() => {
    const map = new Map<DialogueLine, number>()
    timed.forEach((line, index) => map.set(line, index))
    return map
  }, [timed])

  const active = useMemo(() => {
    let found: DialogueLine | null = null
    for (const line of timed) {
      if ((line.start ?? 0) <= currentTime + 0.15) found = line
      else break
    }
    return found
  }, [timed, currentTime])

  // 当前句变化时把它移到窗口中部；暂停跟随期间不动，播放中拖动进度条也能跟。
  useEffect(() => {
    if (!active || Date.now() < followPausedUntil.current) return
    const container = containerRef.current
    const index = timed.indexOf(active)
    const node = container?.querySelector<HTMLElement>(`[data-line-index="${index}"]`)
    if (!container || !node) return
    const target = node.offsetTop - container.clientHeight / 2 + node.clientHeight / 2
    container.scrollTo({ top: Math.max(0, target), behavior: 'smooth' })
  }, [active, timed])

  return (
    <div className="transcript" ref={containerRef}>
      {lines.map((line, index) => {
        const timedAt = timedIndex.get(line)
        return (
          <button
            type="button"
            className="line"
            key={`${line.role}-${index}`}
            data-role={line.role}
            data-active={line === active}
            data-line-index={timedAt}
            onClick={() => typeof line.start === 'number' && onSeek(line.start)}
          >
            <span className="line-role">{line.role === 'host' ? '主持人' : '嘉宾'}</span>
            <p className="line-text">{line.content}</p>
          </button>
        )
      })}
    </div>
  )
}
