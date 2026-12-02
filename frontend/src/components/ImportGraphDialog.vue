<script setup>
import { computed, ref, watch } from 'vue'
import { importCourseGraph } from '../api/client'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  courseId: { type: String, required: true },
  hasGraph: { type: Boolean, default: false },
  graphName: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue', 'imported'])

const inputRef = ref(null)
const fileName = ref('')
const payload = ref(null)
const nodeCount = ref(0)
const edgeCount = ref(0)
const previewName = ref('')
const error = ref('')
const importing = ref(false)
const dragOver = ref(false)

const canImport = computed(() => !!payload.value && !importing.value)

watch(
  () => props.modelValue,
  (open) => {
    if (open) reset()
  }
)

function reset() {
  fileName.value = ''
  payload.value = null
  nodeCount.value = 0
  edgeCount.value = 0
  previewName.value = ''
  error.value = ''
}

function close() {
  emit('update:modelValue', false)
}

function pick() {
  inputRef.value?.click()
}

async function setFile(file) {
  if (!file) return
  reset()
  fileName.value = file.name
  if (!file.name.toLowerCase().endsWith('.json')) {
    error.value = '请选择 .json 文件'
    return
  }
  if (file.size > 20 * 1024 * 1024) {
    error.value = '文件超过 20MB 限制'
    return
  }
  try {
    const data = JSON.parse(await file.text())
    if (!data || typeof data !== 'object' || !Array.isArray(data.nodes) || !data.nodes.length) {
      throw new Error('缺少非空的 nodes 数组')
    }
    if (data.edges != null && !Array.isArray(data.edges)) {
      throw new Error('edges 必须是数组')
    }
    payload.value = data
    nodeCount.value = data.nodes.length
    edgeCount.value = Array.isArray(data.edges) ? data.edges.length : 0
    previewName.value = data.graph?.name || file.name.replace(/\.json$/i, '')
  } catch (e) {
    error.value = '无法解析 JSON：' + (e.message || e)
    payload.value = null
  }
}

function onInput(event) {
  setFile(event.target.files?.[0])
  event.target.value = ''
}

function onDrop(event) {
  dragOver.value = false
  setFile(event.dataTransfer?.files?.[0])
}

async function confirm() {
  if (!payload.value) return
  importing.value = true
  error.value = ''
  try {
    const result = await importCourseGraph(props.courseId, payload.value)
    emit('update:modelValue', false)
    emit('imported', result)
  } catch (e) {
    error.value = e?.response?.data?.error || e?.message || '导入失败，请重试'
  } finally {
    importing.value = false
  }
}
</script>

<template>
  <v-dialog
    :model-value="modelValue"
    max-width="620"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <v-card>
      <v-card-title class="pt-5 px-6">导入知识图谱</v-card-title>
      <v-card-text class="px-6">
        <v-alert
          v-if="hasGraph"
          type="warning"
          variant="tonal"
          density="compact"
          class="mb-4"
        >
          导入会<strong>整体替换</strong>当前知识图谱{{ graphName ? `「${graphName}」` : '' }}。
        </v-alert>

        <div
          class="drop-zone pa-6 text-center"
          :class="{ 'drag-over': dragOver }"
          @click="pick"
          @dragover.prevent="dragOver = true"
          @dragleave.prevent="dragOver = false"
          @drop.prevent="onDrop"
        >
          <input
            ref="inputRef"
            type="file"
            accept=".json,application/json"
            class="d-none"
            @change="onInput"
          />
          <template v-if="!payload">
            <v-icon icon="mdi-file-code-outline" size="42" color="secondary" />
            <div class="text-body-1 mt-2">点击选择或拖拽知识图谱 JSON</div>
            <div class="text-caption text-medium-emphasis mt-1">
              {{ fileName || '支持从知识图谱站点导出的 JSON' }}
            </div>
          </template>
          <template v-else>
            <v-icon icon="mdi-graph-outline" size="42" color="secondary" />
            <div class="text-body-1 mt-2 font-weight-medium">{{ previewName }}</div>
            <div class="d-flex justify-center ga-2 mt-2">
              <v-chip size="small" color="secondary" variant="tonal">
                {{ nodeCount }} 个节点
              </v-chip>
              <v-chip size="small" variant="tonal">
                {{ edgeCount }} 条关联边
              </v-chip>
            </div>
            <v-btn size="small" variant="text" class="mt-1" @click.stop="reset">
              重新选择
            </v-btn>
          </template>
        </div>

        <v-alert v-if="error" type="error" variant="tonal" density="compact" class="mt-3">
          {{ error }}
        </v-alert>

        <div class="text-caption text-medium-emphasis mt-4">
          没有 JSON？在知识图谱页面打开 DevTools Console，运行
          <code>tools/scrape_knowledge_graph.js</code> 即可导出当前图谱。
        </div>
      </v-card-text>
      <v-card-actions class="px-6 pb-4">
        <v-spacer />
        <v-btn variant="text" @click="close">取消</v-btn>
        <v-btn color="secondary" :loading="importing" :disabled="!canImport" @click="confirm">
          导入
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>

<style scoped>
.drop-zone {
  border: 2px dashed rgba(var(--v-theme-secondary), 0.4);
  border-radius: 14px;
  cursor: pointer;
  transition: all 0.15s ease;
  background: rgba(var(--v-theme-secondary), 0.03);
}
.drop-zone:hover,
.drop-zone.drag-over {
  border-color: rgb(var(--v-theme-secondary));
  background: rgba(var(--v-theme-secondary), 0.08);
}
</style>
