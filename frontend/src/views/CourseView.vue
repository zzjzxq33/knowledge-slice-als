<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { deleteCourse, deleteJob, getCourse, listJobs } from '../api/client'
import CourseFormDialog from '../components/CourseFormDialog.vue'
import JobList from '../components/JobList.vue'
import MoveVideoDialog from '../components/MoveVideoDialog.vue'
import UploadPanel from '../components/UploadPanel.vue'
import { formatTime } from '../utils/format'

const props = defineProps({ id: { type: String, required: true } })
const router = useRouter()

const course = ref(null)
const jobs = ref([])
const loading = ref(true)
const error = ref('')
const formOpen = ref(false)
const deleteOpen = ref(false)
const deleting = ref(false)
const moveOpen = ref(false)
const moveTarget = ref(null)
const snackbar = ref(false)
const snackText = ref('')
let pollTimer = null

const activeJobs = computed(
  () => jobs.value.filter((j) => !['completed', 'failed'].includes(j.status)).length
)
const hasActive = computed(() => activeJobs.value > 0 || (course.value?.active_count || 0) > 0)

async function refresh() {
  try {
    const [courseData, jobData] = await Promise.all([getCourse(props.id), listJobs(props.id)])
    course.value = courseData
    jobs.value = jobData
    error.value = ''
  } catch (e) {
    error.value = e?.response?.data?.error || e.message || '课程加载失败'
  } finally {
    loading.value = false
  }
}

function showSnack(text) {
  snackText.value = text
  snackbar.value = true
}

function openJob(job) {
  router.push({ name: 'job', params: { id: job.id } })
}

function openMove(job) {
  moveTarget.value = job
  moveOpen.value = true
}

function onMoved(updated) {
  showSnack(`已移动到「${updated.course_name}」`)
  refresh()
}

function onUploaded() {
  showSnack('已提交转写，任务正在排队')
  refresh()
}

async function onDeleteJob(job) {
  try {
    await deleteJob(job.id)
    showSnack('视频已删除')
    await refresh()
  } catch (e) {
    showSnack('删除失败：' + (e?.response?.data?.error || e.message))
  }
}

function onCourseSaved() {
  showSnack('课程已更新')
  refresh()
}

async function confirmDeleteCourse() {
  if ((course.value?.active_count || 0) > 0) return
  deleting.value = true
  try {
    await deleteCourse(props.id)
    router.push({ name: 'home' })
  } catch (e) {
    showSnack('删除失败：' + (e?.response?.data?.error || e.message))
    deleteOpen.value = false
    refresh()
  } finally {
    deleting.value = false
  }
}

onMounted(() => {
  refresh()
  pollTimer = setInterval(() => {
    if (hasActive.value) refresh()
  }, 3000)
})
onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer)
})
</script>

<template>
  <v-container class="py-6" style="max-width: 1280px">
    <v-btn prepend-icon="mdi-arrow-left" variant="text" class="mb-3" @click="$router.push('/')">
      返回课程列表
    </v-btn>

    <v-progress-linear v-if="loading" indeterminate color="primary" class="mb-6" />

    <v-alert v-if="error" type="error" variant="tonal" class="mb-4">
      {{ error }}
    </v-alert>

    <template v-if="course">
      <div class="d-flex align-start flex-wrap ga-4 mb-4">
        <v-avatar color="primary" variant="tonal" size="56">
          <v-icon icon="mdi-book-education-outline" size="28" />
        </v-avatar>
        <div class="flex-grow-1">
          <h1 class="text-h5 font-weight-bold">{{ course.name }}</h1>
          <p class="text-body-2 text-medium-emphasis mt-1 mb-0">
            {{ course.description || '暂无课程描述' }}
          </p>
        </div>
        <v-menu>
          <template #activator="{ props: menuProps }">
            <v-btn v-bind="menuProps" icon="mdi-dots-vertical" variant="text" />
          </template>
          <v-list density="compact">
            <v-list-item
              prepend-icon="mdi-pencil-outline"
              title="编辑课程"
              @click="formOpen = true"
            />
            <v-list-item
              prepend-icon="mdi-delete-outline"
              title="删除课程"
              base-color="error"
              @click="deleteOpen = true"
            />
          </v-list>
        </v-menu>
      </div>

      <div class="d-flex flex-wrap ga-2 mb-5">
        <v-chip variant="tonal" prepend-icon="mdi-video-outline">
          {{ course.video_count }} 个视频
        </v-chip>
        <v-chip v-if="course.total_duration" variant="tonal" prepend-icon="mdi-clock-outline">
          总时长 {{ formatTime(course.total_duration) }}
        </v-chip>
        <v-chip v-if="course.active_count" color="warning" variant="tonal">
          {{ course.active_count }} 个处理中
        </v-chip>
        <v-chip v-if="course.failed_count" color="error" variant="tonal">
          {{ course.failed_count }} 个失败
        </v-chip>
      </div>

      <v-row>
        <v-col cols="12" md="5" lg="4">
          <UploadPanel :course-id="course.id" @uploaded="onUploaded" />
        </v-col>
        <v-col cols="12" md="7" lg="8">
          <JobList
            :jobs="jobs"
            title="课程视频"
            empty-title="课程里还没有视频"
            empty-hint="上传视频后会自动转写，并在这里显示进度与文字稿入口"
            @open="openJob"
            @move="openMove"
            @delete="onDeleteJob"
            @refresh="refresh"
          />
        </v-col>
      </v-row>
    </template>

    <CourseFormDialog v-model="formOpen" :course="course" @saved="onCourseSaved" />

    <MoveVideoDialog
      v-model="moveOpen"
      :job="moveTarget"
      :current-course-id="course?.id || ''"
      @moved="onMoved"
    />

    <v-dialog v-model="deleteOpen" max-width="460">
      <v-card class="pa-2">
        <v-card-title>删除课程？</v-card-title>
        <v-card-text>
          <p class="mb-3">将删除课程「{{ course?.name }}」。</p>
          <v-alert
            v-if="course?.active_count"
            type="warning"
            variant="tonal"
            density="compact"
          >
            课程中有 {{ course.active_count }} 个视频正在处理，请等待完成后再删除。
          </v-alert>
          <v-alert
            v-else-if="course?.video_count"
            type="warning"
            variant="tonal"
            density="compact"
          >
            课程内的 {{ course.video_count }} 个视频及其文字稿会被一并删除，且不可恢复。
          </v-alert>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn variant="text" @click="deleteOpen = false">取消</v-btn>
          <v-btn
            color="error"
            variant="tonal"
            :loading="deleting"
            :disabled="!!course?.active_count"
            @click="confirmDeleteCourse"
          >
            删除
          </v-btn>
        </v-card-actions>
      </v-card>
    </v-dialog>

    <v-snackbar v-model="snackbar" :timeout="3000" location="bottom">
      {{ snackText }}
    </v-snackbar>
  </v-container>
</template>
