import { Pause, Play, SkipBack, SkipForward } from 'lucide-react'
import { useMemo } from 'react'
import { Knob } from '@/components/Knob'
import type { RadioState } from '@/lib/useRadio'

export type Signal = 'standby' | 'tuning' | 'nosignal' | 'ready' | 'onair'

const SIGNAL_LABEL: Record<Signal, string> = {
  standby: 'STANDBY',
  tuning: 'TUNING',
  nosignal: 'NO SIGNAL',
  ready: 'READY',
  onair: 'ON AIR',
}

/** 没有音频时刻度窗显示的默认量程（秒）。 */
const IDLE_SPAN_SECONDS = 600
/** 主刻度候选间隔，优先选出让刻度不超过 13 个的最小值。 */
const MAJOR_STEPS = [15, 30, 60, 120, 300, 600]

interface ScaleTick {
  at: number
  major: boolean
  label?: string
}

interface RadioControlsProps {
  radio: RadioState
  signal: Signal
  stationName: string
  /** 当前任务在播客列表中的序号，-1 表示不在列表里。 */
  stationIndex: number
  stationCount: number
  onStep: (delta: number) => void
}

function formatClock(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return '0:00'
  const minutes = Math.floor(seconds / 60)
  const rest = Math.floor(seconds % 60)
  return `${minutes}:${String(rest).padStart(2, '0')}`
}

function buildScale(duration: number): { ticks: ScaleTick[] } {
  const total = duration > 0 ? duration : IDLE_SPAN_SECONDS
  const major = MAJOR_STEPS.find((candidate) => total / candidate <= 13) ?? 600
  const minor = major / 5
  const ticks: ScaleTick[] = []

  for (let index = 0; index * minor <= total + 0.001; index += 1) {
    const seconds = index * minor
    const isMajor = index % 5 === 0
    let label: string | undefined
    if (isMajor) {
      label = major < 60 ? formatClock(seconds) : `${Math.round(seconds / 60)}m`
    }
    ticks.push({ at: seconds / total, major: isMajor, label })
  }

  return { ticks }
}

function pad(value: number): string {
  return String(value).padStart(2, '0')
}

/**
 * 中仓上半部分：信号灯、刻度窗（播放进度）、TUNE 旋钮（选台）、走带键与音量旋钮。
 */
export function RadioControls({
  radio,
  signal,
  stationName,
  stationIndex,
  stationCount,
  onStep,
}: RadioControlsProps) {
  const { ticks } = useMemo(() => buildScale(radio.duration), [radio.duration])
  const progress =
    radio.duration > 0 ? Math.min(1, radio.currentTime / radio.duration) : 0
  const canStep = stationCount > 1
  const tuneValue = stationIndex >= 0 ? stationIndex : 0
  const tuneReadout =
    stationIndex >= 0 ? `${pad(stationIndex + 1)} / ${pad(stationCount)}` : '-- / --'

  return (
    <>
      <div className="now-playing">
        <div className="signal">
          <span className="led signal-led" data-status={signal} aria-hidden="true" />
          <span className="engraved">{SIGNAL_LABEL[signal]}</span>
        </div>
        <span className="station" title={stationName}>
          {stationName}
        </span>
      </div>

      <div
        className="scale"
        data-lit={radio.available}
        data-searching={signal === 'tuning'}
      >
        <div className="scale-area">
          {ticks.map((tick) => (
            <span
              key={`tick-${tick.at}`}
              className="scale-tick"
              data-major={tick.major || undefined}
              style={{ left: `${tick.at * 100}%` }}
            />
          ))}
          {ticks.map((tick) =>
            tick.label === undefined ? null : (
              <span
                key={`label-${tick.at}`}
                className="scale-label"
                style={{ left: `${tick.at * 100}%` }}
              >
                {tick.label}
              </span>
            ),
          )}
          {(radio.available || signal === 'tuning') && (
            <span
              className="scale-needle"
              style={radio.available ? { left: `${progress * 100}%` } : undefined}
            />
          )}
          {radio.available && (
            <input
              className="scale-range"
              type="range"
              min={0}
              max={radio.duration || 0}
              step={0.1}
              value={Math.min(radio.currentTime, radio.duration || 0)}
              onChange={(event) => radio.seek(Number(event.target.value))}
              aria-label="播放进度"
              aria-valuetext={`${formatClock(radio.currentTime)} / ${formatClock(radio.duration)}`}
            />
          )}
        </div>
        <span className="scale-time scale-time-start">
          {radio.available ? formatClock(radio.currentTime) : '--:--'}
        </span>
        <span className="scale-time scale-time-end">
          {radio.available ? formatClock(radio.duration) : '--:--'}
        </span>
      </div>

      <div className="transport">
        <Knob
          size="lg"
          label="TUNE"
          value={tuneValue}
          min={0}
          max={Math.max(0, stationCount - 1)}
          step={1}
          discrete
          readout={tuneReadout}
          disabled={!canStep}
          onChange={(next) => onStep(next - tuneValue)}
        />

        <div className="transport-keys">
          <button
            type="button"
            className="key"
            onClick={() => onStep(-1)}
            disabled={!canStep}
            aria-label="上一期"
          >
            <SkipBack aria-hidden="true" />
          </button>
          <button
            type="button"
            className="key key-play"
            onClick={radio.toggle}
            disabled={!radio.available}
            data-pressed={radio.playing}
            aria-label={radio.playing ? '暂停播放' : '开始播放'}
          >
            {radio.playing ? (
              <Pause aria-hidden="true" fill="currentColor" />
            ) : (
              <Play aria-hidden="true" fill="currentColor" />
            )}
          </button>
          <button
            type="button"
            className="key"
            onClick={() => onStep(1)}
            disabled={!canStep}
            aria-label="下一期"
          >
            <SkipForward aria-hidden="true" />
          </button>
        </div>

        <Knob
          size="sm"
          label="VOL"
          value={radio.volume}
          min={0}
          max={1}
          step={0.05}
          readout={`${Math.round(radio.volume * 100)}`}
          onChange={radio.setVolume}
        />
      </div>
    </>
  )
}
