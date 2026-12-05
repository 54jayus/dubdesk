<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, errorMessage, type ProjectSummary, type Voice } from '../api/client'

const router = useRouter()
const projects = ref<ProjectSummary[]>([])
const voices = ref<Voice[]>([])
const error = ref('')
const title = ref('')
const creating = ref(false)

async function load() {
  try {
    ;[projects.value, voices.value] = await Promise.all([api.projects.list(), api.voices.list()])
  } catch (e) {
    error.value = errorMessage(e)
  }
}

async function create() {
  if (!title.value.trim()) return
  creating.value = true
  try {
    const p = await api.projects.create({
      title: title.value.trim(),
      original_text: '',
      mode: 'conservative',
      voice_id: voices.value[0]?.id ?? null,
      engine_id: null,
      subject: 'general',
      segments: [],
    })
    router.push({ name: 'project', params: { id: p.id } })
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    creating.value = false
  }
}

async function remove(p: ProjectSummary) {
  if (!confirm(`删除文稿「${p.title}」及其全部音频？此操作不可撤销。`)) return
  try {
    await api.projects.remove(p.id)
    await load()
  } catch (e) {
    error.value = errorMessage(e)
  }
}

const voiceName = (id: number | null) => voices.value.find((v) => v.id === id)?.name ?? '未选择'
const fmt = (s: string) => new Date(s).toLocaleString('zh-CN', { hour12: false })

onMounted(load)
</script>

<template>
  <div class="page stack">
    <div class="row">
      <h1>文稿</h1>
      <div class="spacer" />
      <form class="row" @submit.prevent="create">
        <input v-model="title" placeholder="新文稿标题，例如：产品介绍 第1集" style="width: 320px" />
        <button class="btn primary" :disabled="creating || !title.trim()">新建文稿</button>
      </form>
    </div>
    <div v-if="error" class="error">{{ error }}</div>
    <div v-if="!voices.length" class="warn">还没有音色。先到「音色」页面上传说话人的参考录音，再生成语音。</div>

    <div class="card">
      <table>
        <thead>
          <tr><th>标题</th><th>音色</th><th>进度</th><th>更新时间</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="p in projects" :key="p.id">
            <td><router-link :to="{ name: 'project', params: { id: p.id } }">{{ p.title }}</router-link></td>
            <td>{{ voiceName(p.voice_id ?? null) }}</td>
            <td>
              <span v-if="!p.segment_count" class="muted">未分段</span>
              <span v-else>{{ p.done_count }} / {{ p.segment_count }} 段</span>
            </td>
            <td class="muted">{{ fmt(p.updated_at) }}</td>
            <td style="text-align: right"><button class="btn small danger" @click="remove(p)">删除</button></td>
          </tr>
          <tr v-if="!projects.length">
            <td colspan="5" class="muted" style="text-align: center; padding: 32px">还没有文稿，在右上角输入标题新建一个。</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
