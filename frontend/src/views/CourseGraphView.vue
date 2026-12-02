<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useTheme } from 'vuetify'
import * as echarts from 'echarts/core'
import { TreeChart } from 'echarts/charts'
import { TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { getCourse, getCourseGraph, getNodeLinks, unlinkNodeSegment } from '../api/client'
import ImportGraphDialog from '../components/ImportGraphDialog.vue'
import LinkSegmentDialog from '../components/LinkSegmentDialog.vue'
import { formatTime } from '../utils/format'

echarts.use([TreeChart, TooltipComponent, CanvasRenderer])

const props = defineProps({ id: { type: String, required: true } })
const router = useRouter()
const theme = useTheme()

const course = ref(null)
const graphData = ref(null)
const loading = ref(true)
const error = ref('')
const selected = ref(null)
const nodeLinks = ref([])
const linksLoading = ref(false)
const linkDialogOpen = ref(false)
const unlinkingId = ref('')
const layoutMode = ref('LR')
const importOpen = ref(false)
const snackbar = ref(false)
const snackText = ref('')
const chartEl = ref(null)
let chart = null
let resizeObserver = null

const isDark = computed(() => theme.global.current.value.dark)
const isRadial = computed(() => layoutMode.value === 'radial')

const TYPE_LABELS = {
  course: '课程',
  chapter: '章',
  section: '节',
  knowledge_point: '知识点',
  ability: '能力',
  question: '问题',
}
const META_LABELS = {
  hasResource: '资源数',
  masteryValue: '掌握度',
  cj: '层级',
  label: '标签',
  source_type: '来源类型',
  mastery: '掌握等级',
}
const LEVEL_COLORS = { 1: '#4F46E5', 2: '#0D9488', 3: '#0284C7', 4: '#D97706' }
const LEGEND = [
  { level: 1, label: '课程' },
  { level: 2, label: '章' },
  { level: 3, label: '节' },
  { level: 4, label: '知识点' },
]

const metaEntries = computed(() => {
  const metadata = selected.value?.metadata
  if (!metadata) return []
  return Object.entries(metadata)
    .filter(([, value]) => value !== null && value !== undefined && value !== '')
    .map(([key, value]) => {
      let display = value
      if (key === 'masteryValue' && Number(value) < 0) display = '未检测'
      else if (typeof value === 'object') display = JSON.stringify(value)
      return [META_LABELS[key] || key, display]
    })
})

const childCount = computed(() => selected.value?.children?.length || 0)

function typeLabel(type) {
  return TYPE_LABELS[type] || type || '节点'
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    course.value = await getCourse(props.id)
  } catch (e) {
    error.value = e?.response?.data?.error || e.message || '课程加载失败'
  }
  await loadGraph()
  loading.value = false
}

async function loadGraph() {
  try {
    graphData.value = await getCourseGraph(props.id)
  } catch (e) {
    if (e?.response?.status === 404) {
      graphData.value = null
    } else {
      error.value = e?.response?.data?.error || e.message || '知识图谱加载失败'
    }
  }
}

function buildTree(data) {
  if (!data?.nodes?.length) return null
  const map = new Map()
  data.nodes.forEach((node) => map.set(node.id, { ...node, children: [] }))
  const roots = []
  data.nodes.forEach((node) => {
    const treeNode = map.get(node.id)
    if (node.parent_id && map.has(node.parent_id)) {
      map.get(node.parent_id).children.push(treeNode)
    } else {
      roots.push(treeNode)
    }
  })
  const sortTree = (nodes) => {
    nodes.sort((a, b) => {
      const ao = Number.isFinite(a.sort_order) ? a.sort_order : 0
      const bo = Number.isFinite(b.sort_order) ? b.sort_order : 0
      return ao - bo || String(a.name).localeCompare(String(b.name), 'zh')
    })
    nodes.forEach((node) => sortTree(node.children))
  }
  sortTree(roots)
  if (roots.length === 1) return roots[0]
  return {
    id: '__root__',
    name: data.graph?.name || '知识图谱',
    node_type: 'course',
    level: 0,
    children: roots,
  }
}

function decorate(node) {
  if (!node) return
  const rawLevel = Number(node.level)
  const level = rawLevel >= 1 && rawLevel <= 4 ? rawLevel : 1
  node.itemStyle = { color: LEVEL_COLORS[level] }
  node.symbolSize = level === 1 ? 15 : level === 2 ? 11 : level === 3 ? 8 : 6
  // collapsed 设在父节点上：默认只展开到「章」，点击章节逐层展开
  node.collapsed = rawLevel >= 2
  node.children?.forEach(decorate)
}

function buildOption() {
  const tree = buildTree(graphData.value)
  if (!tree) return { series: [] }
  decorate(tree)
  const labelColor = isDark.value ? '#CBD5E1' : '#334155'
  const lineColor = isDark.value ? '#475569' : '#94A3B8'
  return {
    tooltip: {
      trigger: 'item',
      formatter: (params) => {
        const data = params.data || {}
        return `${data.name || ''}<br/><span style="color:#94A3B8">${typeLabel(data.node_type)}</span>`
      },
    },
    series: [
      {
        type: 'tree',
        data: [tree],
        layout: isRadial.value ? 'radial' : 'orthogonal',
        orient: 'LR',
        top: '6%',
        left: '8%',
        right: isRadial.value ? '8%' : '22%',
        bottom: '6%',
        symbol: 'circle',
        roam: true,
        initialTreeDepth: 2,
        expandAndCollapse: true,
        animationDuration: 350,
        label: {
          show: true,
          position: isRadial.value ? 'top' : 'left',
          align: isRadial.value ? 'center' : 'right',
          verticalAlign: 'middle',
          rotate: isRadial.value ? 'radial' : 0,
          fontSize: 11,
          color: labelColor,
        },
        leaves: {
          label: {
            position: isRadial.value ? 'top' : 'right',
            align: isRadial.value ? 'center' : 'left',
            rotate: isRadial.value ? 'radial' : 0,
          },
        },
        lineStyle: { color: lineColor, width: 1, curveness: 0.5 },
        emphasis: { focus: 'descendant' },
      },
    ],
  }
}

function renderChart() {
  if (!graphData.value || !chartEl.value) return
  if (!chart) {
    chart = echarts.init(chartEl.value)
    chart.on('click', (params) => {
      if (params.data?.id) selected.value = params.data
    })
  }
  chart.setOption(buildOption(), true)
  chart.resize()
}

function showSnack(text) {
  snackText.value = text
  snackbar.value = true
}

function onImported() {
  showSnack('知识图谱已导入')
  selected.value = null
  loadGraph()
}

async function loadNodeLinks(externalId) {
  linksLoading.value = true
  try {
    const data = await getNodeLinks(props.id, externalId)
    if (selected.value?.external_id === externalId) {
      nodeLinks.value = data.links || []
    }
  } catch (e) {
    showSnack('加载关联失败：' + (e?.response?.data?.error || e.message))
  } finally {
    linksLoading.value = false
  }
}

function jumpTo(link) {
  router.push({
    name: 'job',
    params: { id: link.job_id },
    query: { t: Number(link.start_time).toFixed(2) },
  })
}

function onLinked() {
  showSnack('已关联视频片段')
  if (selected.value?.external_id) loadNodeLinks(selected.value.external_id)
}

async function removeLink(link) {
  if (!selected.value?.external_id) return
  unlinkingId.value = link.id
  try {
    await unlinkNodeSegment(props.id, selected.value.external_id, link.id)
    nodeLinks.value = nodeLinks.value.filter((item) => item.id !== link.id)
    showSnack('已取消关联')
  } catch (e) {
    showSnack('取消关联失败：' + (e?.response?.data?.error || e.message))
  } finally {
    unlinkingId.value = ''
  }
}

watch(selected, (node) => {
  nodeLinks.value = []
  linkDialogOpen.value = false
  if (node?.external_id) loadNodeLinks(node.external_id)
})

watch([graphData, layoutMode, isDark], () => nextTick(renderChart))

onMounted(async () => {
  await load()
  await nextTick()
  renderChart()
  if (chartEl.value) {
    resizeObserver = new ResizeObserver(() => chart?.resize())
    resizeObserver.observe(chartEl.value)
  }
})
onUnmounted(() => {
  resizeObserver?.disconnect()
  chart?.dispose()
  chart = null
})
</script>

<template>
  <v-container class="py-6" style="max-width: 1400px">
    <v-btn
      prepend-icon="mdi-arrow-left"
      variant="text"
      class="mb-3"
      @click="router.push({ name: 'course', params: { id } })"
    >
      返回课程
    </v-btn>

    <v-progress-linear v-if="loading" indeterminate color="secondary" class="mb-5" />

    <v-alert v-if="error" type="error" variant="tonal" class="mb-4">
      {{ error }}
    </v-alert>

    <template v-if="graphData">
      <div class="d-flex align-start flex-wrap ga-3 mb-3">
        <div class="flex-grow-1">
          <h1 class="text-h5 font-weight-bold">
            {{ graphData.graph.name || course?.name || '知识图谱' }}
          </h1>
          <p v-if="graphData.graph.source" class="text-caption text-medium-emphasis mt-1 mb-0">
            来源：{{ graphData.graph.source }}
          </p>
        </div>
        <v-btn-toggle v-model="layoutMode" mandatory density="compact" variant="tonal">
          <v-btn value="LR" prepend-icon="mdi-file-tree-outline">横向</v-btn>
          <v-btn value="radial" prepend-icon="mdi-radar">径向</v-btn>
        </v-btn-toggle>
        <v-btn
          color="secondary"
          variant="tonal"
          prepend-icon="mdi-upload"
          @click="importOpen = true"
        >
          重新导入
        </v-btn>
      </div>

      <div class="d-flex flex-wrap ga-2 mb-3">
        <v-chip size="small" color="secondary" variant="tonal">
          {{ graphData.graph.node_count }} 个节点
        </v-chip>
        <v-chip size="small" variant="tonal">
          {{ graphData.graph.edge_count }} 条关联边
        </v-chip>
        <v-chip v-if="course?.name" size="small" variant="tonal" prepend-icon="mdi-book-outline">
          {{ course.name }}
        </v-chip>
      </div>

      <v-alert
        v-if="graphData.graph.edge_count"
        type="info"
        variant="tonal"
        density="compact"
        class="mb-4"
      >
        跨层级关联边已保存；当前树视图展示父子层级，关联边将在后续图谱视图/时间轴联动中展示。
      </v-alert>

      <v-row>
        <v-col cols="12" lg="9">
          <v-card class="pa-2">
            <div ref="chartEl" class="chart" />
            <div class="text-caption text-medium-emphasis px-3 pb-2">
              点击节点展开或收起；滚轮缩放、拖拽平移。
            </div>
          </v-card>
        </v-col>

        <v-col cols="12" lg="3">
          <v-card class="node-panel">
            <v-card-title class="text-subtitle-1 font-weight-bold">节点详情</v-card-title>
            <v-divider />
            <template v-if="selected">
              <v-card-text>
                <div class="text-h6 font-weight-bold">{{ selected.name }}</div>
                <div class="d-flex flex-wrap ga-2 mt-2">
                  <v-chip size="small" color="secondary" variant="tonal">
                    {{ typeLabel(selected.node_type) }}
                  </v-chip>
                  <v-chip v-if="selected.level" size="small" variant="tonal">
                    第 {{ selected.level }} 层
                  </v-chip>
                  <v-chip v-if="selected.children?.length" size="small" variant="tonal">
                    {{ childCount }} 个子节点
                  </v-chip>
                </div>

                <p class="text-body-2 mt-3 mb-2">
                  {{ selected.description || '暂无节点描述' }}
                </p>

                <div v-if="metaEntries.length" class="meta-list mt-3">
                  <div
                    v-for="[label, value] in metaEntries"
                    :key="label"
                    class="d-flex justify-space-between text-caption py-1"
                  >
                    <span class="text-medium-emphasis">{{ label }}</span>
                    <span class="font-weight-medium text-right">{{ value }}</span>
                  </div>
                </div>

                <div class="text-caption text-medium-emphasis mt-3 text-truncate">
                  节点 ID：{{ selected.external_id || selected.id }}
                </div>

                <v-divider class="my-4" />

                <div class="d-flex align-center">
                  <div class="text-subtitle-2 font-weight-bold">关联视频片段</div>
                  <v-spacer />
                  <v-btn
                    size="small"
                    variant="tonal"
                    color="secondary"
                    prepend-icon="mdi-link-variant"
                    :disabled="!selected.external_id"
                    @click="linkDialogOpen = true"
                  >
                    关联
                  </v-btn>
                </div>

                <div v-if="linksLoading" class="text-center py-3">
                  <v-progress-circular indeterminate size="20" color="secondary" />
                </div>
                <div v-else-if="nodeLinks.length" class="mt-2">
                  <v-card
                    v-for="link in nodeLinks"
                    :key="link.id"
                    variant="outlined"
                    class="mb-2 link-item"
                    @click="jumpTo(link)"
                  >
                    <div class="pa-3">
                      <div class="d-flex align-center">
                        <v-icon
                          icon="mdi-play-circle-outline"
                          color="secondary"
                          size="20"
                          class="mr-2"
                        />
                        <div class="text-body-2 font-weight-medium text-truncate flex-grow-1">
                          {{ link.job_name }}
                        </div>
                        <v-chip
                          v-if="link.source === 'auto'"
                          size="x-small"
                          color="secondary"
                          variant="tonal"
                          class="ml-2"
                        >
                          AI<span v-if="link.confidence != null">
                            {{ Math.round(link.confidence * 100) }}%</span>
                        </v-chip>
                        <v-btn
                          icon="mdi-close"
                          size="x-small"
                          variant="text"
                          title="取消关联"
                          :loading="unlinkingId === link.id"
                          @click.stop="removeLink(link)"
                        />
                      </div>
                      <div class="text-caption text-medium-emphasis mt-1">
                        {{ formatTime(link.start_time) }} - {{ formatTime(link.end_time) }}
                      </div>
                      <div class="text-caption mt-1 link-text">{{ link.text }}</div>
                    </div>
                  </v-card>
                </div>
                <div v-else class="text-caption text-medium-emphasis mt-2">
                  还没有关联视频片段。点击「关联」从课程文字稿中选择。
                </div>
              </v-card-text>
            </template>
            <v-card-text v-else class="text-center text-medium-emphasis py-10">
              <v-icon icon="mdi-cursor-default-click-outline" size="36" class="mb-2" />
              <div class="text-body-2">点击图表中的节点查看详情</div>
            </v-card-text>

            <v-divider />
            <v-card-text>
              <div class="text-caption font-weight-bold mb-2">图例</div>
              <div
                v-for="item in LEGEND"
                :key="item.level"
                class="d-flex align-center ga-2 text-caption py-1"
              >
                <span
                  class="legend-dot"
                  :style="{ background: LEVEL_COLORS[item.level] }"
                />
                {{ item.label }}
              </div>
            </v-card-text>
          </v-card>
        </v-col>
      </v-row>
    </template>

    <v-card v-else-if="!loading && !error" class="pa-12 text-center">
      <v-icon icon="mdi-graph-outline" size="64" color="secondary" class="mb-3" />
      <h2 class="text-h6 font-weight-bold">还没有知识图谱</h2>
      <p class="text-body-2 text-medium-emphasis mt-1 mb-4">
        使用 tools/scrape_knowledge_graph.js 从知识图谱页面导出 JSON，然后在这里导入。
      </p>
      <v-btn color="secondary" prepend-icon="mdi-upload" @click="importOpen = true">
        导入知识图谱
      </v-btn>
    </v-card>

    <ImportGraphDialog
      v-model="importOpen"
      :course-id="id"
      :has-graph="!!graphData"
      :graph-name="graphData?.graph?.name || ''"
      @imported="onImported"
    />

    <LinkSegmentDialog
      v-model="linkDialogOpen"
      :course-id="id"
      :node="selected"
      :existing-links="nodeLinks"
      @linked="onLinked"
    />

    <v-snackbar v-model="snackbar" :timeout="3000" location="bottom">
      {{ snackText }}
    </v-snackbar>
  </v-container>
</template>

<style scoped>
.chart {
  width: 100%;
  height: 72vh;
  min-height: 480px;
}
.node-panel {
  position: sticky;
  top: 16px;
  max-height: calc(100vh - 110px);
  overflow-y: auto;
}
.legend-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  flex: 0 0 auto;
}
.link-item {
  cursor: pointer;
}
.link-text {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
.meta-list {
  border-top: 1px solid rgba(var(--v-border-color), var(--v-border-opacity));
  padding-top: 8px;
}
</style>
