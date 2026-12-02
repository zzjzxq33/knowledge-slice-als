<script setup>
import { formatDate, formatTime } from '../utils/format'

defineProps({ courses: { type: Array, default: () => [] } })
const emit = defineEmits(['open', 'edit', 'delete'])
</script>

<template>
  <v-row>
    <v-col v-for="course in courses" :key="course.id" cols="12" sm="6" lg="4">
      <v-card class="course-card h-100 d-flex flex-column" @click="emit('open', course)">
        <v-card-item class="pt-4">
          <template #prepend>
            <v-avatar color="primary" variant="tonal" size="46">
              <v-icon icon="mdi-book-education-outline" />
            </v-avatar>
          </template>
          <v-card-title class="text-truncate">{{ course.name }}</v-card-title>
          <v-card-subtitle>
            {{ course.video_count }} 个视频
            <template v-if="course.total_duration">
              · {{ formatTime(course.total_duration) }}
            </template>
          </v-card-subtitle>
          <template #append>
            <v-menu>
              <template #activator="{ props: menuProps }">
                <v-btn
                  v-bind="menuProps"
                  icon="mdi-dots-vertical"
                  variant="text"
                  size="small"
                  @click.stop
                />
              </template>
              <v-list density="compact">
                <v-list-item
                  prepend-icon="mdi-pencil-outline"
                  title="编辑课程"
                  @click="emit('edit', course)"
                />
                <v-list-item
                  prepend-icon="mdi-delete-outline"
                  title="删除课程"
                  base-color="error"
                  @click="emit('delete', course)"
                />
              </v-list>
            </v-menu>
          </template>
        </v-card-item>

        <v-card-text class="flex-grow-1 pt-2">
          <p class="course-desc text-body-2 text-medium-emphasis">
            {{ course.description || '暂无课程描述' }}
          </p>
          <div class="d-flex flex-wrap ga-2 mt-4">
            <v-chip
              v-if="course.graph_node_count"
              size="small"
              color="secondary"
              variant="tonal"
              prepend-icon="mdi-graph-outline"
            >
              图谱 {{ course.graph_node_count }} 节点
            </v-chip>
            <v-chip v-if="course.active_count" size="small" color="warning" variant="tonal">
              {{ course.active_count }} 个处理中
            </v-chip>
            <v-chip v-if="course.completed_count" size="small" color="success" variant="tonal">
              {{ course.completed_count }} 个已完成
            </v-chip>
            <v-chip v-if="course.failed_count" size="small" color="error" variant="tonal">
              {{ course.failed_count }} 个失败
            </v-chip>
            <v-chip v-if="!course.video_count" size="small" color="grey" variant="tonal">
              暂无视频
            </v-chip>
          </div>
        </v-card-text>

        <v-divider />
        <v-card-actions class="text-caption text-medium-emphasis px-4">
          <v-icon icon="mdi-clock-outline" size="14" class="mr-1" />
          最近活动 {{ formatDate(course.last_activity) }}
        </v-card-actions>
      </v-card>
    </v-col>
  </v-row>
</template>

<style scoped>
.course-card {
  cursor: pointer;
  transition: transform 0.15s ease, box-shadow 0.15s ease;
}
.course-card:hover {
  transform: translateY(-2px);
  box-shadow: 0 10px 28px rgba(0, 0, 0, 0.09);
}
.course-desc {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  min-height: 2.8em;
  margin: 0;
}
</style>
