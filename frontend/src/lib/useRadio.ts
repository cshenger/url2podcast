import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ComponentPropsWithRef,
} from 'react'

const VOLUME_KEY = 'url2podcast.volume'
const NEEDLE_INTERVAL_MS = 120

export interface RadioState {
  /** 当前是否有可播放的音频。 */
  available: boolean
  playing: boolean
  currentTime: number
  duration: number
  volume: number
  toggle: () => void
  seek: (seconds: number) => void
  setVolume: (value: number) => void
  audioProps: ComponentPropsWithRef<'audio'>
}

function readStoredVolume(): number {
  try {
    const stored = localStorage.getItem(VOLUME_KEY)
    if (stored === null) return 0.8
    const value = Number(stored)
    return Number.isFinite(value) && value >= 0 && value <= 1 ? value : 0.8
  } catch {
    return 0.8
  }
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

/**
 * 把音频元素的状态提升到页面层：网罩上的唱盘视窗与中仓的走带键共用同一套状态，
 * 指针和文稿高亮都从这里取时间。
 */
export function useRadio(src: string | null): RadioState {
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const [playing, setPlaying] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [volume, setVolumeState] = useState(readStoredVolume)

  // 换台时重置播放状态：按 React 推荐的做法在渲染阶段调整，而不是放进 effect。
  const [trackedSrc, setTrackedSrc] = useState(src)
  if (trackedSrc !== src) {
    setTrackedSrc(src)
    setPlaying(false)
    setCurrentTime(0)
    setDuration(0)
  }

  useEffect(() => {
    if (audioRef.current) audioRef.current.volume = volume
  }, [volume])

  // timeupdate 只有约 4Hz，播放时额外补一个低频轮询，让指针走得顺一些。
  useEffect(() => {
    if (!playing) return
    const timer = window.setInterval(() => {
      const audio = audioRef.current
      if (audio) setCurrentTime(audio.currentTime)
    }, NEEDLE_INTERVAL_MS)
    return () => window.clearInterval(timer)
  }, [playing])

  const toggle = useCallback(() => {
    const audio = audioRef.current
    if (!audio || !audio.getAttribute('src')) return
    if (audio.paused) {
      if (audio.ended) audio.currentTime = 0
      void audio.play().catch(() => setPlaying(false))
    } else {
      audio.pause()
    }
  }, [])

  const seek = useCallback(
    (seconds: number) => {
      const audio = audioRef.current
      if (!audio || !Number.isFinite(seconds)) return
      const target = clamp(seconds, 0, Number.isFinite(audio.duration) ? audio.duration : 0)
      audio.currentTime = target
      setCurrentTime(target)
    },
    [],
  )

  const setVolume = useCallback((value: number) => {
    const next = Math.round(clamp(value, 0, 1) * 100) / 100
    setVolumeState(next)
    try {
      localStorage.setItem(VOLUME_KEY, String(next))
    } catch {
      // 无痕模式下写入失败不影响播放。
    }
  }, [])

  const audioProps: ComponentPropsWithRef<'audio'> = {
    ref: audioRef,
    src: src ?? undefined,
    preload: 'metadata',
    hidden: true,
    onPlay: () => setPlaying(true),
    onPause: () => setPlaying(false),
    onEnded: () => setPlaying(false),
    onTimeUpdate: (event) => setCurrentTime(event.currentTarget.currentTime),
    onLoadedMetadata: (event) => {
      const value = event.currentTarget.duration
      setDuration(Number.isFinite(value) ? value : 0)
    },
  }

  return {
    available: src !== null,
    playing,
    currentTime,
    duration,
    volume,
    toggle,
    seek,
    setVolume,
    audioProps,
  }
}
