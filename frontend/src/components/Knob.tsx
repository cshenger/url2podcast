import {
  useEffect,
  useRef,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
} from 'react'

interface KnobProps {
  value: number
  min: number
  max: number
  step: number
  onChange: (value: number) => void
  label: string
  readout?: string
  size?: 'lg' | 'sm'
  /** 离散档位：每拖动一小段切换一档，而不是把整个量程映射到拖动距离。 */
  discrete?: boolean
  disabled?: boolean
}

/** 连续旋钮拖过这么多像素走完整个量程。 */
const DRAG_RANGE_PX = 150
/** 离散旋钮每拖过这么多像素切一档。 */
const DISCRETE_STEP_PX = 26

/**
 * 拟物旋钮：支持拖动、滚轮和方向键，对外暴露为 slider 语义。
 */
export function Knob({
  value,
  min,
  max,
  step,
  onChange,
  label,
  readout,
  size = 'sm',
  discrete = false,
  disabled = false,
}: KnobProps) {
  const knobRef = useRef<HTMLDivElement | null>(null)
  const drag = useRef<{ x: number; y: number; carry: number } | null>(null)
  const latest = useRef({ value, min, max, step, onChange, discrete, disabled })

  // 拖动与滚轮的处理函数需要读到最新的值，但 ref 不能在渲染期间写入。
  useEffect(() => {
    latest.current = { value, min, max, step, onChange, discrete, disabled }
  })

  const ratio = max > min ? (value - min) / (max - min) : 0
  const angle = -135 + ratio * 270

  function handlePointerDown(event: PointerEvent<HTMLDivElement>) {
    if (disabled) return
    // 个别环境下指针可能已经失效，捕获失败不应中断拖动。
    try {
      event.currentTarget.setPointerCapture(event.pointerId)
    } catch {
      // 忽略
    }
    drag.current = { x: event.clientX, y: event.clientY, carry: 0 }
  }

  function handlePointerMove(event: PointerEvent<HTMLDivElement>) {
    const state = drag.current
    if (!state) return
    const current = latest.current
    // 向右、向上为增加，与真实旋钮的顺时针一致。
    const delta = event.clientX - state.x - (event.clientY - state.y)
    state.x = event.clientX
    state.y = event.clientY

    if (current.discrete) {
      state.carry += delta
      const steps = Math.trunc(state.carry / DISCRETE_STEP_PX)
      if (steps === 0) return
      state.carry -= steps * DISCRETE_STEP_PX
      const next = clamp(current.value + steps * current.step, current.min, current.max)
      if (next !== current.value) current.onChange(next)
      return
    }

    const raw = current.value + (delta / DRAG_RANGE_PX) * (current.max - current.min)
    const snapped =
      Math.round((raw - current.min) / current.step) * current.step + current.min
    const next = clamp(Math.round(snapped * 100) / 100, current.min, current.max)
    if (next !== current.value) current.onChange(next)
  }

  function handlePointerUp(event: PointerEvent<HTMLDivElement>) {
    if (!drag.current) return
    drag.current = null
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId)
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    if (disabled) return
    const jump = event.shiftKey ? step * 5 : step
    let next: number
    switch (event.key) {
      case 'ArrowUp':
      case 'ArrowRight':
        next = value + jump
        break
      case 'ArrowDown':
      case 'ArrowLeft':
        next = value - jump
        break
      case 'PageUp':
        next = value + step * 5
        break
      case 'PageDown':
        next = value - step * 5
        break
      case 'Home':
        next = min
        break
      case 'End':
        next = max
        break
      default:
        return
    }
    event.preventDefault()
    const clamped = clamp(next, min, max)
    if (clamped !== value) onChange(clamped)
  }

  // 滚轮需要非被动监听才能阻止页面跟着滚动。
  useEffect(() => {
    const node = knobRef.current
    if (!node) return
    const handleWheel = (event: WheelEvent) => {
      const current = latest.current
      const movement = event.deltaY || event.deltaX
      if (current.disabled || movement === 0) return
      event.preventDefault()
      const direction = movement < 0 ? 1 : -1
      const next = clamp(
        current.value + direction * current.step,
        current.min,
        current.max,
      )
      if (next !== current.value) current.onChange(next)
    }
    node.addEventListener('wheel', handleWheel, { passive: false })
    return () => node.removeEventListener('wheel', handleWheel)
  }, [])

  const knob = (
    <div
      ref={knobRef}
      className={`knob knob-${size}`}
      role="slider"
      tabIndex={disabled ? -1 : 0}
      aria-label={label}
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={value}
      aria-valuetext={readout}
      aria-disabled={disabled || undefined}
      style={{ '--knob-angle': `${angle}deg` } as CSSProperties}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerCancel={handlePointerUp}
      onKeyDown={handleKeyDown}
    >
      <span className="knob-rotor">
        <span className="knob-indicator" />
      </span>
    </div>
  )

  return (
    <div className="control">
      {size === 'lg' ? <div className="knob-ring">{knob}</div> : knob}
      <span className="engraved">{label}</span>
      {readout !== undefined && <span className="control-readout">{readout}</span>}
    </div>
  )
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}
