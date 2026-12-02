<script setup>
import { computed, ref, watch } from 'vue'
import { getMovePreview, listCourses, moveJob } from '../api/client'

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
const preview = ref(null)
const previewLoading = ref(false)
const previewError = ref('')
const linkPolicy = ref('keep')

const options = computed(() =>
  courses.value
    .filter((c) => c.id !== props.currentCourseId)
    .map((c) => ({ title: c.name, value: c.id }))
)

const canMove = computed(() => {
  if (!props.job || !targetId.value || loading.value || previewLoading.value) return false
  if (previewError.value || !preview.value) return false
  if (
    preview.value.links_total > 0 &&
    linkPolicy.value === 'move' &&
    !preview.value.target_has_graph
  ) {
    return false
  }
  return true
})

watch(
  () => props.modelValue,
  async (open) => {
    if (!open) return
    targetId.value = ''
    preview.value = null
    previewError.value = ''
    linkPolicy.value = 'keep'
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

watch(targetId, async (courseId) => {
  preview.value = null
  previewError.value = ''
  linkPolicy.value = 'keep'
  if (!courseId || !props.job) return
  previewLoading.value = true
  try {
    const data = await getMovePreview(props.job.id, courseId)
    if (targetId.value !== courseId) return
    preview.value = data
    if (
      data.links_total > 0 &&
      data.target_has_graph &&
      data.links_matched === data.links_total
    ) {
      linkPolicy.value = 'move'
    }
  } catch (e) {
    if (targetId.value === courseId) {
      previewError.value = e?.response?.data?.error || e.message || '加载关联信息失败'
    }
  } finally {
    if (targetId.value === courseId) previewLoading.value = false
  }
})

function close() {
  emit('update:modelValue', false)
}

async function confirm() {
  if (!canMove.value) return
  const policy = preview.value?.links_total ? linkPolicy.value : 'keep'
  moving.value = true
  error.value = ''
  try {
    const updated = await moveJob(props.job.id, targetId.value, policy)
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
    max-width="560"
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

        <v-progress-linear
          v-if="previewLoading"
          indeterminate
          color="secondary"
          class="mt-4"
        />

        <template v-else-if="preview">
          <v-alert
            v-if="preview.links_total"
            type="info"
            variant="tonal"
            density="compact"
            class="mt-4"
          >
            该视频有 <strong>{{ preview.links_total }}</strong> 条知识点关联
            <template v-if="preview.target_has_graph">
              （目标图谱可匹配 {{ preview.links_matched }} 条）
            </template>
            。
          </v-alert>
          <div v-else class="text-caption text-medium-emphasis mt-3">
            该视频暂无知识点关联，直接移动即可。
          </div>

          <v-radio-group
            v-if="preview.links_total"
            v-model="linkPolicy"
            color="secondary"
            class="mt-2"
            hide-details
          >
            <v-radio value="keep">
              <template #label>
                <div>
                  <div class="text-body-2">保留在原课程图谱</div>
                  <div class="text-caption text-medium-emphasis">
                    新课程图谱中不会显示这些关联
                  </div>
                </div>
              </template>
            </v-radio>
            <v-radio value="move" :disabled="!preview.target_has_graph">
              <template #label>
                <div>
                  <div class="text-body-2">迁移到目标课程图谱</div>
                  <div class="text-caption text-medium-emphasis">
                    可迁移 {{ preview.links_matched }} 条
                    <template v-if="preview.links_unmatched">
                      ，无法匹配的 {{ preview.links_unmatched }} 条将被删除
                    </template>
                  </div>
                  <div
                    v-if="preview.target_graph"
                    class="text-caption text-medium-emphasis"
                  >
                    目标图谱：{{ preview.target_graph.name }}
                    （{{ preview.target_graph.node_count }} 个节点）
                  </div>
                </div>
              </template>
            </v-radio>
            <v-radio value="drop">
              <template #label>
                <div>
                  <div class="text-body-2 text-error">清空该视频的所有关联</div>
                  <div class="text-caption text-medium-emphasis">
                    删除 {{ preview.links_total }} 条知识点关联，不可恢复
                  </div>
                </div>
              </template>
            </v-radio>
          </v-radio-group>

          <v-alert
            v-if="preview.links_total && !preview.target_has_graph"
            type="warning"
            variant="tonal"
            density="compact"
            class="mt-2"
          >
            目标课程还没有知识图谱，只能选择保留或清空关联。
          </v-alert>
        </template>

        <v-alert
          v-if="previewError"
          type="error"
          variant="tonal"
          density="compact"
          class="mt-3"
        >
          {{ previewError }}
        </v-alert>
        <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mt-3">
          {{ error }}
        </v-alert>
      </v-card-text>
      <v-card-actions class="px-6 pb-4">
        <v-spacer />
        <v-btn variant="text" :disabled="moving" @click="close">取消</v-btn>
        <v-btn
          color="primary"
          :loading="moving"
          :disabled="!canMove"
          @click="confirm"
        >
          移动
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>
