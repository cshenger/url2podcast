import type {
  CreateTaskPayload,
  PodcastTask,
  TaskSubmission,
  TaskSummary,
  UploadTaskPayload,
} from './types'

const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '/api').replace(/\/$/, '')

export const MAX_UPLOAD_BYTES = 20 * 1024 * 1024

export class ApiError extends Error {
  readonly status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response

  try {
    response = await fetch(`${API_BASE}${path}`, init)
  } catch {
    throw new Error('无法连接后端服务，请确认后端已启动。')
  }

  if (!response.ok) {
    const detail = await response
      .json()
      .then((data: { detail?: string }) => data.detail)
      .catch(() => undefined)
    throw new ApiError(detail || `请求失败（HTTP ${response.status}）。`, response.status)
  }

  return response.json() as Promise<T>
}

export function createTask(payload: CreateTaskPayload): Promise<TaskSubmission> {
  return request<TaskSubmission>('/tasks', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
}

export function uploadTask(
  file: File,
  payload: UploadTaskPayload,
): Promise<TaskSubmission> {
  const form = new FormData()
  form.append('file', file)
  form.append('enable_extend_discussion', String(payload.enable_extend_discussion))
  form.append('voice_host', payload.voice_host)
  form.append('voice_guest', payload.voice_guest)
  return request<TaskSubmission>('/tasks/upload', {
    method: 'POST',
    body: form,
  })
}

export function getTask(taskId: string): Promise<PodcastTask> {
  return request<PodcastTask>(`/tasks/${encodeURIComponent(taskId)}`)
}

export function deleteTask(taskId: string): Promise<{ deleted: boolean }> {
  return request<{ deleted: boolean }>(`/tasks/${encodeURIComponent(taskId)}`, {
    method: 'DELETE',
  })
}

export function listTasks(limit = 50): Promise<TaskSummary[]> {
  return request<TaskSummary[]>(`/tasks?limit=${limit}`)
}

export function mediaUrl(kind: 'audio' | 'cover', taskId: string): string {
  return `${API_BASE}/media/${kind}/${encodeURIComponent(taskId)}`
}

export function normalizeArticleUrl(value: string): string {
  let url: URL
  try {
    url = new URL(value.trim())
  } catch {
    throw new Error('请输入有效的网页地址，例如 https://example.com/article。')
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    throw new Error('请输入以 http:// 或 https:// 开头的网页地址。')
  }
  return url.toString()
}
