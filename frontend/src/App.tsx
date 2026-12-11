import { useCallback, useEffect, useRef, useState } from 'react'
import { RadioControls, type Signal } from '@/components/RadioControls'
import { TaskForm } from '@/components/TaskForm'
import { TaskHistory } from '@/components/TaskHistory'
import { TaskProgress } from '@/components/TaskProgress'
import { TaskResult } from '@/components/TaskResult'
import { ApiError, createTask, deleteTask, getTask, listTasks, mediaUrl, uploadTask } from '@/lib/api'
import type {
  CreateTaskPayload,
  PodcastTask,
  TaskSubmission,
  TaskSummary,
  UploadTaskPayload,
} from '@/lib/types'
import { useRadio } from '@/lib/useRadio'

const STORAGE_KEY = 'url2podcast.currentTask'

function errorMessage(cause: unknown): string {
  return cause instanceof Error ? cause.message : '发生了未知错误。'
}

function hostOf(url: string): string {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}

export default function App() {
  const [taskId, setTaskId] = useState<string | null>(() =>
    localStorage.getItem(STORAGE_KEY),
  )
  const [task, setTask] = useState<PodcastTask | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const [pollError, setPollError] = useState('')
  const [elapsedSeconds, setElapsedSeconds] = useState(0)
  const [history, setHistory] = useState<TaskSummary[]>([])
  const deckRef = useRef<HTMLFormElement>(null)

  const refreshHistory = useCallback(async () => {
    try {
      setHistory(await listTasks())
    } catch {
      // 历史列表加载失败不打断主流程，保留上次成功的结果。
    }
  }, [])

  useEffect(() => {
    void refreshHistory()
  }, [refreshHistory])

  useEffect(() => {
    if (task?.status === 'success' || task?.status === 'failed') {
      void refreshHistory()
    }
  }, [task?.status, refreshHistory])

  useEffect(() => {
    if (!taskId || task?.status === 'success' || task?.status === 'failed') return

    let cancelled = false
    let timer: number | undefined

    const poll = async () => {
      try {
        const result = await getTask(taskId)
        if (cancelled) return
        setTask(result)
        setPollError('')
        if (result.status === 'pending') {
          timer = window.setTimeout(() => void poll(), 2500)
        }
      } catch (cause) {
        if (cancelled) return
        if (cause instanceof ApiError && cause.status === 404) {
          // 任务可能已被删除或超过 7 天保留期，清掉本地记忆回到待机页。
          localStorage.removeItem(STORAGE_KEY)
          setTask(null)
          setTaskId(null)
          setPollError('')
          setElapsedSeconds(0)
          return
        }
        setPollError(errorMessage(cause))
        timer = window.setTimeout(() => void poll(), 5000)
      }
    }

    void poll()

    return () => {
      cancelled = true
      if (timer !== undefined) window.clearTimeout(timer)
    }
  }, [taskId, task?.status])

  useEffect(() => {
    if (!taskId || task?.status !== 'pending') return
    const timer = window.setInterval(() => {
      setElapsedSeconds((seconds) => seconds + 1)
    }, 1000)
    return () => window.clearInterval(timer)
  }, [taskId, task?.status])

  const succeeded = task?.status === 'success' ? task : null
  const audioUrl = succeeded?.final_audio_path
    ? mediaUrl('audio', succeeded.task_id)
    : null
  const coverUrl = succeeded?.cover_image_path
    ? mediaUrl('cover', succeeded.task_id)
    : ''
  const radio = useRadio(audioUrl)

  const stationIndex = history.findIndex((item) => item.task_id === taskId)
  const stationName =
    task?.title || (task ? hostOf(task.url) || '本地文稿' : taskId ? '正在读取…' : '未选择电台')
  const signal: Signal = !taskId
    ? 'standby'
    : task?.status === 'success'
      ? radio.playing
        ? 'onair'
        : 'ready'
      : task?.status === 'failed'
        ? 'nosignal'
        : 'tuning'

  function startSubmitting() {
    setIsSubmitting(true)
    setSubmitError('')
    setPollError('')
    setElapsedSeconds(0)
  }

  function activateSubmission(
    submission: TaskSubmission,
    values: {
      url: string
      title: string
      enable_extend_discussion: boolean
      voice_host: string
      voice_guest: string
    },
  ) {
    localStorage.setItem(STORAGE_KEY, submission.task_id)
    setTask({
      task_id: submission.task_id,
      status: 'pending',
      url: values.url,
      title: values.title,
      enable_extend_discussion: values.enable_extend_discussion,
      voice_host: values.voice_host,
      voice_guest: values.voice_guest,
      dialogue_script: [],
      cover_prompt: '',
      cover_image_path: '',
      final_audio_path: '',
      search_records: [],
      error_msg: '',
      image_gen_error: '',
      tts_error: '',
      created_at: new Date().toISOString(),
    })
    setTaskId(submission.task_id)
    void refreshHistory()
  }

  async function handleSubmit(payload: CreateTaskPayload) {
    startSubmitting()
    try {
      const submission = await createTask(payload)
      activateSubmission(submission, { ...payload, title: '' })
    } catch (cause) {
      setSubmitError(errorMessage(cause))
    } finally {
      setIsSubmitting(false)
    }
  }

  async function handleUpload(file: File, payload: UploadTaskPayload) {
    startSubmitting()
    try {
      const submission = await uploadTask(file, payload)
      activateSubmission(submission, {
        ...payload,
        url: '',
        title: submission.title || file.name.replace(/\.[^.]+$/, ''),
      })
    } catch (cause) {
      setSubmitError(errorMessage(cause))
    } finally {
      setIsSubmitting(false)
    }
  }

  function handleSelectHistory(selected: string) {
    localStorage.setItem(STORAGE_KEY, selected)
    setTask(null)
    setTaskId(selected)
    setPollError('')
    setSubmitError('')
    setElapsedSeconds(0)
  }

  function handleStep(delta: number) {
    if (history.length === 0) return
    const next = history[stationIndex < 0 ? 0 : stationIndex + delta]
    if (next && next.task_id !== taskId) handleSelectHistory(next.task_id)
  }

  async function handleDelete(id: string) {
    await deleteTask(id)
    if (id === taskId) handleReset()
    await refreshHistory()
  }

  function handleReset() {
    localStorage.removeItem(STORAGE_KEY)
    setTaskId(null)
    setTask(null)
    setSubmitError('')
    setPollError('')
    setElapsedSeconds(0)
    window.requestAnimationFrame(() => {
      deckRef.current?.querySelector<HTMLInputElement>('#article-url, #article-file')?.focus()
    })
  }

  return (
    <div className="radio-stage">
      <div className="radio-wrap">
        <div className="radio-object">
        <div className="radio-cabinet">
          <span className="cabinet-wood cabinet-wood-top" aria-hidden="true" />
          <span className="cabinet-wood cabinet-wood-left" aria-hidden="true" />
          <span className="cabinet-wood cabinet-wood-right" aria-hidden="true" />
          <span className="cabinet-wood cabinet-wood-bottom" aria-hidden="true" />

          <div className="cabinet-face">
            <section className="bay bay-speaker" aria-label="扬声器与播客列表">
              <div className="grille">
                <div className="porthole">
                  <div className="porthole-window">
                    <div className="porthole-disc" data-playing={radio.playing}>
                      {coverUrl ? (
                        <img src={coverUrl} alt="播客封面唱片" />
                      ) : (
                        <div className="porthole-vinyl" aria-hidden="true" />
                      )}
                    </div>
                    <span className="porthole-spindle" aria-hidden="true" />
                  </div>
                </div>
                <span className="grille-badge">URL · PODCAST</span>
              </div>

              <TaskHistory
                tasks={history}
                currentTaskId={taskId}
                onSelect={handleSelectHistory}
                onDelete={handleDelete}
              />
            </section>

            <section className="bay bay-receiver" aria-label="播客主体">
              <RadioControls
                radio={radio}
                signal={signal}
                stationName={stationName}
                stationIndex={stationIndex}
                stationCount={history.length}
                onStep={handleStep}
              />

              {taskId ? (
                succeeded ? (
                  <TaskResult key={succeeded.task_id} task={succeeded} radio={radio} onReset={handleReset} />
                ) : (
                  <TaskProgress
                    taskId={taskId}
                    status={task?.status}
                    errorMsg={task?.error_msg ?? ''}
                    elapsedSeconds={elapsedSeconds}
                    pollError={pollError}
                    onReset={handleReset}
                  />
                )
              ) : (
                <div className="display">
                  <div className="display-body">
                    <h2 className="display-title">选择一期播客</h2>
                    <p className="display-text">
                      转动 TUNE 旋钮、按走带键，或在左侧预设里点选一期，回看对话稿与补充资料。
                    </p>
                    <p className="display-text">
                      想生成新的一期：在右侧输入网页地址或选择本地文稿，按下生成键。
                    </p>
                  </div>
                </div>
              )}
            </section>

            <section className="bay bay-input" aria-label="生成播客">
              <TaskForm
                isSubmitting={isSubmitting}
                submitError={submitError}
                onSubmit={handleSubmit}
                onUpload={handleUpload}
                formRef={deckRef}
              />
            </section>
          </div>
        </div>

        <span className="cabinet-foot cabinet-foot-left" aria-hidden="true" />
        <span className="cabinet-foot cabinet-foot-right" aria-hidden="true" />
        <div className="radio-shelf" aria-hidden="true" />
        </div>

        <p className="radio-caption">URL 转播客 · 本地生成 · 数据保留 7 天</p>
      </div>

      <audio {...radio.audioProps} />
    </div>
  )
}
