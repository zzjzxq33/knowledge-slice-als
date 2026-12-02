<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { deleteCourse, listCourses } from '../api/client'
import CourseFormDialog from '../components/CourseFormDialog.vue'
import CourseList from '../components/CourseList.vue'

const router = useRouter()
const courses = ref([])
const loading = ref(true)
const formOpen = ref(false)
const editingCourse = ref(null)
const deleteTarget = ref(null)
const deleting = ref(false)
const snackbar = ref(false)
const snackText = ref('')
let pollTimer = null

const hasActive = computed(() => courses.value.some((c) => c.active_count > 0))

async function refresh() {
  try {
    courses.value = await listCourses()
  } catch (e) {
    showSnack('刷新课程列表失败')
  } finally {
    loading.value = false
  }
}

function showSnack(text) {
  snackText.value = text
  snackbar.value = true
}

function openCreate() {
  editingCourse.value = null
  formOpen.value = true
}

function openEdit(course) {
  editingCourse.value = course
  formOpen.value = true
}

function openCourse(course) {
  router.push({ name: 'course', params: { id: course.id } })
}

function onSaved() {
  showSnack(editingCourse.value ? '课程已更新' : '课程已创建')
  refresh()
}

function askDelete(course) {
  deleteTarget.value = course
}

async function confirmDelete() {
  if (!deleteTarget.value || deleteTarget.value.active_count) return
  deleting.value = true
  try {
    await deleteCourse(deleteTarget.value.id)
    deleteTarget.value = null
    showSnack('课程已删除')
    await refresh()
  } catch (e) {
    showSnack('删除失败：' + (e?.response?.data?.error || e.message))
  } finally {
    deleting.value = false
  }
}

onMounted(() => {
  refresh()
  pollTimer = setInterval(() => {
    if (hasActive.value) refresh()
  }, 4000)
})
onUnmounted(() => {
  if (pollTimer) clearInterval(pollTimer)
})
</script>

<template>
  <v-container class="py-8" style="max-width: 1200px">
    <div class="d-flex align-start flex-wrap ga-3 mb-6">
      <div>
        <h1 class="text-h4 font-weight-bold">课程</h1>
        <p class="text-body-1 text-medium-emphasis mt-1">
          按课程组织视频，上传后自动分离音轨并生成带时间轴的文字稿。
        </p>
      </div>
      <v-spacer />
      <v-btn color="primary" size="large" prepend-icon="mdi-plus" @click="openCreate">
        新建课程
      </v-btn>
    </div>

    <v-progress-linear v-if="loading" indeterminate color="primary" class="mb-6" />

    <CourseList
      v-else-if="courses.length"
      :courses="courses"
      @open="openCourse"
      @edit="openEdit"
      @delete="askDelete"
    />

    <v-card v-else class="pa-12 text-center">
      <v-icon icon="mdi-book-education-outline" size="64" color="primary" class="mb-3" />
      <h2 class="text-h6 font-weight-bold">还没有课程</h2>
      <p class="text-body-2 text-medium-emphasis mt-1 mb-4">
        创建第一个课程，然后上传视频开始转写。
      </p>
      <v-btn color="primary" prepend-icon="mdi-plus" @click="openCreate">新建课程</v-btn>
    </v-card>

    <CourseFormDialog v-model="formOpen" :course="editingCourse" @saved="onSaved" />

    <v-dialog
      :model-value="!!deleteTarget"
      max-width="460"
      @update:model-value="deleteTarget = null"
    >
      <v-card class="pa-2">
        <v-card-title>删除课程？</v-card-title>
        <v-card-text>
          <template v-if="deleteTarget">
            <p class="mb-3">将删除课程「{{ deleteTarget.name }}」。</p>
            <v-alert
              v-if="deleteTarget.active_count"
              type="warning"
              variant="tonal"
              density="compact"
            >
              课程中有 {{ deleteTarget.active_count }} 个视频正在处理，请等待完成后再删除。
            </v-alert>
            <v-alert
              v-else-if="deleteTarget.video_count"
              type="warning"
              variant="tonal"
              density="compact"
            >
              课程内的 {{ deleteTarget.video_count }} 个视频及其文字稿会被一并删除，且不可恢复。
            </v-alert>
          </template>
        </v-card-text>
        <v-card-actions>
          <v-spacer />
          <v-btn variant="text" @click="deleteTarget = null">取消</v-btn>
          <v-btn
            color="error"
            variant="tonal"
            :loading="deleting"
            :disabled="!deleteTarget || deleteTarget.active_count > 0"
            @click="confirmDelete"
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
