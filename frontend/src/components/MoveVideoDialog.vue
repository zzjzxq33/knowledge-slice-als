<script setup>
import { computed, ref, watch } from 'vue'
import { listCourses, moveJob } from '../api/client'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  job: { type: Object, default: null },
  currentCourseId: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue', 'moved'])

const courses = ref([])
const targetId = ref('')
const loading = ref(false)
const moving = ref(false)
const error = ref('')

const options = computed(() =>
  courses.value
    .filter((c) => c.id !== props.currentCourseId)
    .map((c) => ({ title: c.name, value: c.id }))
)

watch(
  () => props.modelValue,
  async (open) => {
    if (!open) return
    targetId.value = ''
    error.value = ''
    loading.value = true
    try {
      courses.value = await listCourses()
    } catch (e) {
      error.value = e?.response?.data?.error || e.message || '加载课程失败'
    } finally {
      loading.value = false
    }
  }
)

function close() {
  emit('update:modelValue', false)
}

async function confirm() {
  if (!props.job || !targetId.value) {
    error.value = '请选择目标课程'
    return
  }
  moving.value = true
  error.value = ''
  try {
    const updated = await moveJob(props.job.id, targetId.value)
    emit('update:modelValue', false)
    emit('moved', updated)
  } catch (e) {
    error.value = e?.response?.data?.error || e.message || '移动失败，请重试'
  } finally {
    moving.value = false
  }
}
</script>

<template>
  <v-dialog
    :model-value="modelValue"
    max-width="480"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <v-card>
      <v-card-title class="pt-5 px-6">移动视频</v-card-title>
      <v-card-text class="px-6">
        <p class="text-body-2 text-medium-emphasis mb-3">
          将「{{ job?.original_name || '该视频' }}」移动到其他课程：
        </p>
        <v-select
          v-model="targetId"
          :items="options"
          item-title="title"
          item-value="value"
          label="目标课程"
          :loading="loading"
          :disabled="loading || !options.length"
          hide-details
        />
        <v-alert
          v-if="!loading && !options.length"
          type="info"
          variant="tonal"
          density="compact"
          class="mt-3"
        >
          还没有其他课程。请先在课程列表新建一个课程，再回来移动。
        </v-alert>
        <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mt-3">
          {{ error }}
        </v-alert>
      </v-card-text>
      <v-card-actions class="px-6 pb-4">
        <v-spacer />
        <v-btn variant="text" @click="close">取消</v-btn>
        <v-btn
          color="primary"
          :loading="moving"
          :disabled="!targetId || loading"
          @click="confirm"
        >
          移动
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>
