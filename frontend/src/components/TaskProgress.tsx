import type { TaskStatus } from '@/lib/types'

interface TaskProgressProps {
  taskId: string
  status?: TaskStatus
  errorMsg: string
  elapsedSeconds: number
  pollError: string
  onReset: () => void
}

function formatElapsed(seconds: number): string {
  const minutes = Math.floor(seconds / 60)
  const remainder = seconds % 60
  return `${String(minutes).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`
}

/** 显示窗里的调谐中与失败状态。 */
export function TaskProgress({
  taskId,
  status,
  errorMsg,
  elapsedSeconds,
  pollError,
  onReset,
}: TaskProgressProps) {
  const failed = status === 'failed'

  return (
    <div className="display">
      <div className="display-body">
        <h2 className="display-title">{failed ? '生成未完成' : '正在调谐…'}</h2>

        {failed ? (
          <>
            <p className="display-text">
              后端报告任务失败{errorMsg ? `：${errorMsg}` : '，未返回具体原因。'}
            </p>
            <p className="display-text">
              网页抓取、文稿提取、对话生成、TTS 或音频拼接失败都会终止任务。
            </p>
            <p className="display-text mono">任务编号：{taskId}</p>
          </>
        ) : (
          <>
            <p className="display-text" aria-live="polite">
              任务已进入处理流程。完成后这里会自动切换为对话稿，无需刷新页面。
            </p>
            <div className="tuning-dots" aria-hidden="true">
              <span className="tuning-dot" style={{ width: '82%' }} />
              <span className="tuning-dot" style={{ width: '60%' }} />
              <span className="tuning-dot" style={{ width: '72%' }} />
            </div>
            <p className="display-text" style={{ marginTop: '16px' }}>
              已等待 {formatElapsed(elapsedSeconds)}
            </p>
          </>
        )}

        {pollError && (
          <p className="notice">
            <span className="led" data-status="tuning" aria-hidden="true" />
            <span>状态同步暂时中断：{pollError}</span>
          </p>
        )}

        <div className="display-actions">
          <button type="button" className="soft-key" onClick={onReset}>
            创建新任务
          </button>
        </div>
      </div>
    </div>
  )
}
