<script setup>
import { computed, ref, watch } from 'vue'
import { createCourse, updateCourse } from '../api/client'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  course: { type: Object, default: null },
})
const emit = defineEmits(['update:modelValue', 'saved'])

const name = ref('')
const description = ref('')
const saving = ref(false)
const error = ref('')

const isEdit = computed(() => !!props.course?.id)

watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    name.value = props.course?.name || ''
    description.value = props.course?.description || ''
    error.value = ''
  }
)

function close() {
  emit('update:modelValue', false)
}

async function save() {
  if (!name.value.trim()) {
    error.value = '请输入课程名称'
    return
  }
  saving.value = true
  error.value = ''
  try {
    const payload = { name: name.value.trim(), description: description.value.trim() }
    const saved = isEdit.value
      ? await updateCourse(props.course.id, payload)
      : await createCourse(payload)
    emit('update:modelValue', false)
    emit('saved', saved)
  } catch (e) {
    error.value = e?.response?.data?.error || e?.message || '保存失败，请重试'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <v-dialog
    :model-value="modelValue"
    max-width="520"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <v-card>
      <v-card-title class="pt-5 px-6">{{ isEdit ? '编辑课程' : '新建课程' }}</v-card-title>
      <v-card-text class="px-6">
        <v-text-field
          v-model="name"
          label="课程名称"
          placeholder="例如：线性代数"
          counter="100"
          maxlength="100"
          autofocus
          class="mb-2"
          @keyup.enter="save"
        />
        <v-textarea
          v-model="description"
          label="课程描述（可选）"
          placeholder="简单介绍一下这门课程"
          counter="500"
          maxlength="500"
          rows="3"
        />
        <v-alert v-if="error" type="error" variant="tonal" density="compact">
          {{ error }}
        </v-alert>
      </v-card-text>
      <v-card-actions class="px-6 pb-4">
        <v-spacer />
        <v-btn variant="text" @click="close">取消</v-btn>
        <v-btn color="primary" :loading="saving" @click="save">
          {{ isEdit ? '保存' : '创建' }}
        </v-btn>
      </v-card-actions>
    </v-card>
  </v-dialog>
</template>
