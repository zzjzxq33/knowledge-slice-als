import axios from 'axios'

const api = axios.create({ baseURL: '/api', timeout: 0 })

export async function getConfig() {
  return (await api.get('/config')).data
}

// ---- 课程 ----

export async function listCourses() {
  return (await api.get('/courses')).data
}

export async function getCourse(id) {
  return (await api.get(`/courses/${id}`)).data
}

export async function createCourse(payload) {
  return (await api.post('/courses', payload)).data
}

export async function updateCourse(id, payload) {
  return (await api.patch(`/courses/${id}`, payload)).data
}

export async function deleteCourse(id) {
  return (await api.delete(`/courses/${id}`)).data
}

export async function getCourseGraph(courseId) {
  return (await api.get(`/courses/${courseId}/graph`)).data
}

export async function importCourseGraph(courseId, payload) {
  return (await api.post(`/courses/${courseId}/graph/import`, payload)).data
}

export async function getNodeLinks(courseId, externalId) {
  const id = encodeURIComponent(externalId)
  return (await api.get(`/courses/${courseId}/graph/nodes/${id}/links`)).data
}

export async function linkNodeSegment(courseId, externalId, payload) {
  const id = encodeURIComponent(externalId)
  return (await api.post(`/courses/${courseId}/graph/nodes/${id}/links`, payload)).data
}

export async function unlinkNodeSegment(courseId, externalId, linkId) {
  const id = encodeURIComponent(externalId)
  return (await api.delete(`/courses/${courseId}/graph/nodes/${id}/links/${linkId}`)).data
}

// ---- 转写任务 ----

export async function listJobs(courseId) {
  const config = courseId ? { params: { course_id: courseId } } : undefined
  return (await api.get('/transcriptions', config)).data
}

export async function getJob(id) {
  return (await api.get(`/transcriptions/${id}`)).data
}

export async function deleteJob(id) {
  return (await api.delete(`/transcriptions/${id}`)).data
}

export async function getMovePreview(jobId, courseId) {
  return (
    await api.get(`/transcriptions/${jobId}/move-preview`, {
      params: { course_id: courseId },
    })
  ).data
}

export async function moveJob(id, courseId, linkPolicy = 'keep') {
  return (
    await api.patch(`/transcriptions/${id}`, {
      course_id: courseId,
      link_policy: linkPolicy,
    })
  ).data
}

export async function getResult(id) {
  return (await api.get(`/transcriptions/${id}/result`)).data
}

export async function retryJob(id) {
  return (await api.post(`/transcriptions/${id}/retry`)).data
}

export async function autoLinkJob(id) {
  return (await api.post(`/transcriptions/${id}/auto-link`)).data
}

export function uploadVideo(file, provider, options, courseId, onProgress) {
  const form = new FormData()
  form.append('file', file)
  form.append('provider', provider)
  form.append('course_id', courseId)
  form.append('options', JSON.stringify(options))
  return api
    .post('/transcriptions', form, {
      onUploadProgress: (e) => {
        if (onProgress && e.total) onProgress(Math.round((e.loaded / e.total) * 100))
      },
    })
    .then((r) => r.data)
}

export const jobVideoUrl = (id) => `/api/transcriptions/${id}/video`
export const jobExportUrl = (id, format) => `/api/transcriptions/${id}/export?format=${format}`
