<script setup>
import { computed, ref, watch } from 'vue'
import { getResult, linkNodeSegment, listJobs } from '../api/client'
import { formatTime } from '../utils/format'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  courseId: { type: String, required: true },
  node: { type: Object, default: null },
  existingLinks: { type: Array, default: () => [] },
})
const emit = defineEmits(['update:modelValue', 'linked'])

const jobs = ref([])
const selectedJobId = ref('')
const segments = ref([])
const search = ref('')
const loading = ref(false)
const loadingSegments = ref(false)
const error = ref('')
const linkingKey = ref('')
const linkedKeys = ref([])

const jobOptions = computed(() =>
  jobs.value.map((job) => ({
    title: `${job.original_name}${job.duration ? ' · ' + formatTime(job.duration) : ''}`,
    value: job.id,
  }))
)

const filteredAll = computed(() => {
  const query = search.value.trim().toLowerCase()
  if (!query) return segments.value
  return segments.value.filter((segment) => segment.text.toLowerCase().includes(query))
})
const filteredSegments = computed(() => filteredAll.value.slice(0, 200))

function keyOf(segment) {
  return `${selectedJobId.value}:${segment.id}`
}

function isLinked(segment) {
  return linkedKeys.value.includes(keyOf(segment))
}

watch(
  () => props.modelValue,
  async (open) => {
    if (!open) return
    error.value = ''
    search.value = props.node?.name || ''
    linkedKeys.value = props.existingLinks.map((link) => `${link.job_id}:${link.segment_id}`)
    selectedJobId.value = ''
    segments.value = []
    await loadJobs()
  }
)

watch(
  () => props.existingLinks,
  (links) => {
    linkedKeys.value = links.map((link) => `${link.job_id}:${link.segment_id}`)
  }
)

watch(selectedJobId, (jobId) => {
  if (props.modelValue && jobId) loadSegments()
})

async function loadJobs() {
  loading.value = true
  try {
    const all = await listJobs(props.courseId)
    jobs.value = all.filter((job) => job.status === 'completed' && job.has_result)
    if (jobs.value.length) selectedJobId.value = jobs.value[0].id
  } catch (e) {
    error.value = e?.response?.data?.error || e.message || '加载课程视频失败'
  } finally {
    loading.value = false
  }
}

async function loadSegments() {
  if (!selectedJobId.value) return
  loadingSegments.value = true
  error.value = ''
  try {
    const result = await getResult(selectedJobId.value)
    segments.value = result.segments || []
  } catch (e) {
    error.value = e?.response?.data?.error || e.message || '加载文字稿失败'
    segments.value = []
  } finally {
    loadingSegments.value = false
  }
}

async function link(segment) {
  if (!props.node?.external_id || isLinked(segment)) return
  const key = keyOf(segment)
  linkingKey.value = key
  error.value = ''
  try {
    const link = await linkNodeSegment(props.courseId, props.node.external_id, {
      job_id: selectedJobId.value,
      segment_id: segment.id,
    })
    if (!linkedKeys.value.includes(key)) linkedKeys.value = [...linkedKeys.value, key]
    emit('linked', link)
  } catch (e) {
    error.value = e?.response?.data?.error || e.message || '关联失败，请重试'
  } finally {
    linkingKey.value = ''
  }
}
</script>

<template>
  <v-dialog
    :model-value="modelValue"
    max-width="760"
    scrollable
    @update:model-value="emit('update:modelValue', $event)"
  >
    <v-card>
      <v-card-title class="pt-5 px-6">关联视频片段</v-card-title>
      <v-card-subtitle class="px-6">
        为知识点「{{ node?.name || '' }}」选择课程视频中的文字稿片段
      </v-card-subtitle>
      <v-card-text class="px-6">
        <v-progress-linear v-if="loading" indeterminate color="secondary" class="mb-4" />

        <v-alert
          v-else-if="!jobs.length"
          type="info"
          variant="tonal"
          density="compact"
        >
          课程还没有已完成的视频转写。请先上传视频并等待转写完成。
        </v-alert>

        <template v-else>
          <v-select
            v-model="selectedJobId"
            :items="jobOptions"
            item-title="title"
            item-value="value"
            label="视频"
            class="mb-3"
          />
          <v-text-field
            v-model="search"
            label="搜索文字稿"
            placeholder="输入关键词（默认使用知识点名称）"
            prepend-inner-icon="mdi-magnify"
            clearable
            hide-details
          />

          <div class="d-flex align-center text-caption text-medium-emphasis mt-2 mb-2">
            <span>匹配 {{ filteredAll.length }} 段</span>
            <span v-if="filteredAll.length > 200" class="ml-2">（最多显示前 200 段）</span>
            <v-spacer />
            <span v-if="loadingSegments">加载中…</span>
          </div>

          <div class="segment-list">
            <v-list v-if="filteredSegments.length" density="compact" bg-color="transparent">
              <v-list-item v-for="segment in filteredSegments" :key="segment.id">
                <v-list-item-subtitle class="text-caption">
                  {{ formatTime(segment.start) }} - {{ formatTime(segment.end) }}
                </v-list-item-subtitle>
                <v-list-item-title class="segment-text text-body-2 py-1">
                  {{ segment.text }}
                </v-list-item-title>
                <template #append>
                  <v-btn
                    size="small"
                    :variant="isLinked(segment) ? 'text' : 'tonal'"
                    :color="isLinked(segment) ? 'success' : 'secondary'"
                    :disabled="isLinked(segment)"
                    :loading="linkingKey === keyOf(segment)"
                    class="ml-2"
                    @click="link(segment)"
                  >
                    {{ isLinked(segment) ? '已关联' : '关联' }}
                  </v-btn>
                </template>
              </v-list-item>
            </v-list>
            <div v-else class="text-center py-8 text-medium-emphasis">
              {{ loadingSegments ? '正在加载文字稿…' : '没有匹配的文字稿片段' }}
            </div>
          </div>
        </template>

        <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mt-3">
          {{ error }}
        </v-alert>
      </v-card-text>
      <v-card-actions class="px-6 pb-4">
        <v-spacer />
        <v-btn variant="text" @click="emit('update:modelValue', false)">完成</v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<style scoped>
.segment-list {
  max-height: 360px;
  overflow-y: auto;
  border: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  border-radius: 10px;
  padding: 4px;
}
.segment-text {
  white-space: normal;
  line-height: 1.5;
}
</style>
