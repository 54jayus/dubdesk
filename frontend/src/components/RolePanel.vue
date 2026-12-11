<script setup lang="ts">
import { computed, ref } from 'vue'
import { api, errorMessage, type Role, type Voice } from '../api/client'
import { confirmDialog, toast } from '../ui'

/** 情景剧的角色面板：每个角色选一个音色。文稿在项目里时角色是项目共用的，同一部剧各集一起改。 */
const props = defineProps<{ projectId?: number; groupId?: number; roles: Role[]; voices: Voice[]; inGroup: boolean; narratorVoiceId: number | null; hasNarrator: boolean }>()

// 在文稿编辑页按文稿操作；在项目工作台（给了 groupId）直接操作项目共用的角色
const scoped = {
  create: (body: { name: string }) => (props.groupId ? api.groups.createRole(props.groupId, body) : api.projects.createRole(props.projectId!, body)),
  update: (id: number, body: { name?: string; voice_id?: number | null }) =>
    props.groupId ? api.groups.updateRole(props.groupId, id, body) : api.projects.updateRole(props.projectId!, id, body),
  remove: (id: number) => (props.groupId ? api.groups.removeRole(props.groupId, id) : api.projects.removeRole(props.projectId!, id)),
}
const where = computed(() => (props.groupId ? '本项目' : '本篇'))
const emit = defineEmits<{ changed: []; error: [string] }>()

const busy = ref(false)
const newName = ref('')
const editingId = ref<number | null>(null)
const editName = ref('')

const missing = computed(() => props.roles.filter((r) => !r.voice_id && (r.segment_count ?? 0) > 0).map((r) => r.name))

async function run(fn: () => Promise<unknown>, message?: string) {
  busy.value = true
  try {
    await fn()
    if (message) toast(message)
    emit('changed')
  } catch (e) {
    emit('error', errorMessage(e))
  } finally {
    busy.value = false
  }
}

function setVoice(r: Role, e: Event) {
  const v = Number((e.target as HTMLSelectElement).value) || null
  void run(() => scoped.update(r.id, { voice_id: v }),
    r.shared && props.inGroup ? `「${r.name}」的音色已更新，本项目各篇共用` : undefined)
}

function add() {
  const name = newName.value.trim()
  if (!name) return
  void run(async () => {
    await scoped.create({ name })
    newName.value = ''
  })
}

function startRename(r: Role) {
  editingId.value = r.id
  editName.value = r.name
}

function rename(r: Role) {
  const name = editName.value.trim()
  editingId.value = null
  if (!name || name === r.name) return
  void run(() => scoped.update(r.id, { name }))
}

async function remove(r: Role) {
  const ok = await confirmDialog({
    title: `删除角色「${r.name}」？`,
    message: (r.segment_count ? `${where.value}有 ${r.segment_count} 段是这个角色说的，删除后改为旁白。` : '')
      + (r.shared && props.inGroup && !props.groupId ? '这个角色是项目共用的，同项目其他各篇里的台词也会改为旁白。' : ''),
    confirmText: '删除',
    danger: true,
  })
  if (ok) void run(() => scoped.remove(r.id), '角色已删除')
}
</script>

<template>
  <section class="card roles">
    <div class="row">
      <h2>角色</h2>
      <span v-if="groupId" class="muted small">情景剧的角色在本项目各篇共用：在这里配一次音色，各篇都用上；旁白用各篇自己的音色</span>
      <span v-else class="muted small">每个角色一个音色；没有说话人的叙述是旁白，用上面选的音色<template v-if="inGroup">。角色在本项目各篇共用</template></span>
    </div>
    <div v-if="missing.length" class="warn small">{{ missing.join('、') }} 还没有选音色，选好后才能生成</div>
    <div v-if="!narratorVoiceId && hasNarrator" class="warn small">有旁白片段，请在上方「旁白音色」里选择音色</div>
    <ul v-if="roles.length" class="list">
      <li v-for="(r, i) in roles" :key="r.id" class="row">
        <span class="dot" :class="`role-${i % 6}`" aria-hidden="true" />
        <input
          v-if="editingId === r.id"
          v-model="editName"
          class="name-input"
          maxlength="50"
          aria-label="角色名"
          @keydown.enter="rename(r)"
          @keydown.esc="editingId = null"
          @blur="rename(r)"
        />
        <button v-else type="button" class="name" title="点击改名" :disabled="busy" @click="startRename(r)">{{ r.name }}</button>
        <span v-if="r.shared && inGroup && !groupId" class="badge plain" title="同一项目的各篇文稿共用这个角色和它的音色">项目共用</span>
        <span class="muted small nowrap">{{ r.segment_count ?? 0 }} 段</span>
        <div class="spacer" />
        <select :value="r.voice_id ?? ''" :disabled="busy" :aria-label="`${r.name}的音色`" :class="{ unset: !r.voice_id }" @change="setVoice(r, $event)">
          <option value="">（未选音色）</option>
          <option v-for="v in voices" :key="v.id" :value="v.id">{{ v.name }}</option>
        </select>
        <button type="button" class="btn small ghost" :disabled="busy" :aria-label="`删除角色${r.name}`" title="删除角色" @click="remove(r)">×</button>
      </li>
    </ul>
    <p v-else class="muted small tip">还没有角色。原文按「张三：台词」写，预处理时会自动识别；也可以在下面手动添加。</p>
    <form class="row add" @submit.prevent="add">
      <input v-model="newName" maxlength="50" placeholder="新角色名" aria-label="新角色名" />
      <button class="btn small" :disabled="busy || !newName.trim()">添加角色</button>
    </form>
  </section>
</template>

<style scoped>
.roles { padding: 18px 22px; display: flex; flex-direction: column; gap: 10px; }
.roles h2 { margin: 0; }
.list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 6px; }
.list li { gap: 10px; align-items: center; }
.dot { width: 10px; height: 10px; border-radius: 50%; flex: none; }
.name { background: none; border: none; padding: 0; font: inherit; font-weight: 600; color: var(--text); cursor: text; }
.name:hover { text-decoration: underline dotted; }
.name-input { width: 10em; }
select.unset { border-color: var(--warn); color: var(--warn); }
.add input { width: 12em; }
.tip { margin: 0; }
.role-0 { background: #c2410c; }
.role-1 { background: #1d4ed8; }
.role-2 { background: #15803d; }
.role-3 { background: #7e22ce; }
.role-4 { background: #b45309; }
.role-5 { background: #0e7490; }
</style>
