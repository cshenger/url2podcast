import { Trash2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { TaskSummary } from '@/lib/types'

const STATUS_LABEL: Record<TaskSummary['status'], string> = {
  pending: '生成中',
  success: '已完成',
  failed: '失败',
}

/** 列表里只留域名和路径，完整地址仍可通过悬停提示查看。 */
function shortenUrl(url: string): string {
  return url.replace(/^https?:\/\/(www\.)?/i, '')
}

function formatTime(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  const today = new Date()
  const sameDay =
    date.getFullYear() === today.getFullYear() &&
    date.getMonth() === today.getMonth() &&
    date.getDate() === today.getDate()
  if (sameDay) {
    return date.toLocaleTimeString('zh-CN', {
      hour12: false,
      hour: '2-digit',
      minute: '2-digit',
    })
  }
  return date.toLocaleString('zh-CN', {
    hour12: false,
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  })
}

interface TaskHistoryProps {
  tasks: TaskSummary[]
  currentTaskId: string | null
  onSelect: (taskId: string) => void
  onDelete: (taskId: string) => Promise<void>
}

/** 预设列表：每一期播客是一个带指示灯和删除键的预设台。 */
export function TaskHistory({
  tasks,
  currentTaskId,
  onSelect,
  onDelete,
}: TaskHistoryProps) {
  const windowRef = useRef<HTMLDivElement | null>(null)
  const [confirmingId, setConfirmingId] = useState<string | null>(null)
  const [error, setError] = useState('')

  // 用旋钮或走带键换台时，让当前预设留在可视范围内。
  useEffect(() => {
    const container = windowRef.current
    const node = container?.querySelector<HTMLElement>('.preset[data-active]')
    if (!container || !node) return
    const top = node.offsetTop
    const bottom = top + node.offsetHeight
    if (top < container.scrollTop) {
      container.scrollTo({ top: Math.max(0, top - 6) })
    } else if (bottom > container.scrollTop + container.clientHeight) {
      container.scrollTo({ top: bottom - container.clientHeight + 6 })
    }
  }, [currentTaskId])

  async function remove(taskId: string) {
    setError('')
    try {
      await onDelete(taskId)
      setConfirmingId(null)
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : '删除失败，请稍后重试。')
      setConfirmingId(null)
    }
  }

  return (
    <aside className="presets" aria-label="历史任务">
      <div className="bay-head">
        <span className="engraved">PRESETS</span>
        <span className="bay-head-zh">播客列表 · {tasks.length}</span>
      </div>

      {error && (
        <p className="preset-error" role="alert">
          {error}
        </p>
      )}

      <div className="preset-window" ref={windowRef}>
        {tasks.length === 0 ? (
          <p className="preset-empty">
            还没有生成过播客。在右侧输入网页地址或选择本地文稿，按下生成键即可开始。
          </p>
        ) : (
          <ul className="preset-list">
            {tasks.map((item, index) => {
              const label = item.title || shortenUrl(item.url)
              return (
                <li
                  key={item.task_id}
                  className="preset"
                  data-active={item.task_id === currentTaskId || undefined}
                >
                  {confirmingId === item.task_id ? (
                    <div className="preset-confirm">
                      <span>删除这期播客？</span>
                      <button
                        type="button"
                        className="preset-confirm-key"
                        onClick={() => setConfirmingId(null)}
                      >
                        取消
                      </button>
                      <button
                        type="button"
                        className="preset-confirm-key"
                        data-danger="true"
                        onClick={() => void remove(item.task_id)}
                      >
                        删除
                      </button>
                    </div>
                  ) : (
                    <>
                      <button
                        type="button"
                        className="preset-select"
                        onClick={() => onSelect(item.task_id)}
                        title={`${label}\n${item.url}`}
                      >
                        <span className="preset-index">
                          {String(index + 1).padStart(2, '0')}
                        </span>
                        <span
                          className="led"
                          data-status={item.status}
                          title={STATUS_LABEL[item.status] ?? item.status}
                          aria-hidden="true"
                        />
                        <span className="preset-title">{label}</span>
                        <span className="preset-time">{formatTime(item.created_at)}</span>
                        <span className="sr-only">
                          {STATUS_LABEL[item.status] ?? item.status}
                        </span>
                      </button>
                      <button
                        type="button"
                        className="preset-delete"
                        onClick={() => setConfirmingId(item.task_id)}
                        aria-label={`删除：${label}`}
                        title="删除这期播客"
                      >
                        <Trash2 aria-hidden="true" />
                      </button>
                    </>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </aside>
  )
}
