<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElButton } from 'element-plus'
import { invoke } from '@tauri-apps/api/core'
import Library from './Library.vue'
import Simulation from './Simulation.vue'
import Agent from './Agent.vue'
import Evaluation from './Evaluation.vue'
import Research from './Research.vue'
import Services from './Services.vue'
const page = ref<'setup'|'chat'|'library'|'simulation'|'evaluation'|'research'|'services'>('setup')
const fromSetup=ref(false)
function returnFromServices(available:boolean){
  if(fromSetup.value||!available) settings()
  else home()
  fromSetup.value=false
}
const selected = ref('')
function home(id?:string) {
  if(id) selected.value=id
  page.value='chat'
}
function settings() {
  page.value='setup'
  refresh()
}

interface Status {
  edu?: boolean
  memory: number; heavyAllowed: boolean; ollama: boolean; qwen: boolean
  bge: boolean; postgres: boolean; milvus: boolean; docker: boolean; wsl: boolean
}
interface Settings { path: string; configured: boolean; valid: boolean }

const status = ref<Status>()
const config = ref<Settings>()
const step = ref(0)
const busy = ref(false)
const error = ref('')
const steps = ['环境检查', '数据目录', '完成设置']
const labels = ['检查本机环境', '选择资料存放位置', '完成设置']
const verified = computed(() => !!(config.value?.configured && config.value.valid && status.value))
const ready = computed(() => verified.value && status.value?.postgres && status.value.heavyAllowed && !busy.value)
const rows = computed(() => {
  const s = status.value
  if (!s) return []
  return [
    ['本地后端', 'FastAPI · 仅本机访问', true, '已连接'],
    ['系统内存', '可用 ' + (s.memory / 1024).toFixed(2) + ' GiB', s.heavyAllowed, s.heavyAllowed ? '充足' : '暂停重任务'],
    ['Docker', s.wsl ? '已检测到 WSL2' : '未检测到 WSL2', s.docker, s.docker ? '管道可用' : '未连接'],
    ['Ollama', '本地模型服务', s.ollama, s.ollama ? '已连接' : '未连接'],
    ['本地模型', 'Qwen3.5 2B  /  BGE-M3', s.qwen && s.bge,
     !s.ollama ? '待检查' : [s.qwen,s.bge].filter(Boolean).length + ' / 2 已安装'],
    ['PostgreSQL', s.edu?'edu_rag · 15433':'内置知识库数据库', s.postgres, s.postgres ? (s.edu?'已连接':'按需启动') : '未就绪'],
    ['Milvus', s.edu?'edu_rag · 19530':'隔离向量服务', s.milvus, s.milvus ? '已连接' : '未连接']
  ] as const
})

async function run(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try { await task() }
  catch (e) { error.value = String(e) }
  finally { busy.value = false }
}
function refresh(first = false) {
  run(async () => {
    status.value = undefined
    config.value = await invoke<Settings>('settings')
    if (first && config.value.configured) step.value = 2
    status.value = await invoke<Status>('probe')
    if(first && verified.value && status.value.postgres && status.value.heavyAllowed) home()
  })
}
function startDatabase() {
  run(async()=>{
    await invoke('library',{action:'startDatabase',args:{}})
    status.value=await invoke<Status>('probe')
  })
}
function choose() {
  run(async () => {
    const path = await invoke<string | null>('choose')
    if (path && config.value) config.value.path = path
  })
}
function save() {
  run(async () => {
    await invoke('save', {expected: config.value?.path})
    step.value = 2
    status.value = undefined
    config.value = await invoke<Settings>('settings')
    status.value = await invoke<Status>('probe')
  })
}
function move(index: number) {
  error.value = ''
  step.value = index
}
onMounted(() => refresh(true))
</script>

<template>
  <Agent v-if="page!=='setup'&&!fromSetup" v-show="page==='chat'" :active="page==='chat'" :qwen="!!status?.qwen"
    :selected="selected" @select="selected=$event" @settings="settings" @open="page=$event"/>
  <Library v-if="page==='library'" :selected="selected" @exit="home" />
  <Simulation v-else-if="page==='simulation'" @exit="home()"/>
  <Evaluation v-else-if="page==='evaluation'" @exit="home()"/>
  <Research v-else-if="page==='research'" @exit="home()"/>
  <Services v-else-if="page==='services'" :path="config?.path||''" :setup="fromSetup" @exit="returnFromServices"/>
  <main v-else-if="page==='setup'">
    <aside>
      <div class="brand">
        <svg width="38" height="38" viewBox="0 0 40 40" fill="none" aria-hidden="true">
          <path d="M3 29 19 10 37 29" stroke="white" stroke-width="4"/>
          <path d="M10 35 19 24 29 35" stroke="#80dec2" stroke-width="4"/>
        </svg> GeoRAG
      </div>
      <ol>
        <li v-for="(label,i) in steps" :key="label" :aria-current="step===i?'step':undefined">
          <span>{{ i < step ? '✓' : i + 1 }}</span>{{ label }}
        </li>
      </ol>
      <svg class="terrain" viewBox="0 0 320 330" fill="none" aria-hidden="true">
        <g transform="rotate(-26 154 206)">
          <path v-for="n in 33" :key="n" :transform="'translate(154 177) scale('+(.08*n)+')'"
            d="M-90 -13 C-78 -41 -31 -26 -19 -62 S41 -95 59 -52 S117 -9 88 34 S43 46 22 68 S-4 120 -41 79 S-113 42 -90 -13Z"
            vector-effect="non-scaling-stroke" stroke="#88d4bf" :opacity="n%5 === 0 ? .58 : .25"/>
        </g>
        <circle cx="154" cy="177" r="4" fill="#a8efd7"/>
        <path d="M154 166 V117 H208" stroke="#a8efd7"/>
        <text x="214" y="121" fill="#a8efd7" font-size="12">2,846 m</text>
      </svg>
      <small>GeoRAG Desktop　1.0.0-rc.5</small>
    </aside>
    <section :class="{verification:step===2}">
      <header><h1>{{ labels[step] }}</h1>
        <p>{{ ['仅检查本机服务，不会启动容器或加载模型。','首次初始化会在空目录中创建资料文件夹。','查看数据位置与本地服务状态。'][step] }}</p>
      </header>
      <div class="body" aria-live="polite">
        <template v-if="step===1">
          <h2>数据根目录</h2>
          <div class="path"><code>{{ config?.path }}</code><ElButton :disabled="busy" @click="choose">浏览…</ElButton></div>
          <p>请选择本地磁盘上的空文件夹，避开同步目录和代码仓库。</p>
          <h2>将创建以下文件夹</h2>
          <div class="folders">原始文档　 /　导出文件　 /　备份<br>运行日志　 /　临时文件　 /　清单</div>
        </template>
        <template v-else>
          <div v-if="step===2" class="location">
            <strong>{{ config?.valid ? '数据目录' : '未找到原数据目录，请检查磁盘连接' }}</strong>
            <code>{{ config?.path }}</code>
            <ElButton v-if="config?.valid" text :disabled="busy" @click="fromSetup=true;page='services'">服务与存储</ElButton>
          </div>
          <div v-if="busy" class="waiting">正在检查本机服务…</div>
          <div v-for="row of rows" :key="row[0]" class="row">
            <strong>{{ row[0] }}</strong><span>{{ row[1] }}</span>
            <b :class="{ok:row[2]}">{{ row[3] }}</b>
          </div>
          <p v-if="status && step===0">模型和数据库可稍后连接，不影响数据目录初始化。</p>
          <template v-if="step===2 && !busy">
            <p v-if="ready" class="ok">验证通过。点击「完成」进入 Agent 对话检索。{{ status?.qwen ? '' : '当前可用本地关键词检索。' }}</p>
            <p v-else-if="verified && !status?.postgres">{{status?.edu?'请先打开 Docker Desktop，再手动启动知识库数据库。':'未找到内置数据库组件，请检查安装是否完整。'}}</p>
            <p v-else-if="verified">可用内存低于 3 GiB，请释放内存后重新检查。</p>
          </template>
        </template>
        <p v-if="error" role="alert">{{ error }}</p>
      </div>
      <footer>
        <ElButton v-if="step===1" :disabled="busy" @click="move(0)">上一步</ElButton>
        <ElButton v-else :loading="busy" @click="refresh()">重新检查</ElButton>
        <ElButton v-if="step===0" type="primary" :disabled="busy || !status" @click="move(config?.configured?2:1)">
          {{ config?.configured ? '返回工作区' : '下一步' }}
        </ElButton>
        <ElButton v-if="step===1" type="primary" :loading="busy" @click="save">确认并初始化</ElButton>
        <ElButton v-if="step===2 && status?.edu && !status.postgres" type="primary"
          :disabled="busy || !status.heavyAllowed || !status.docker" @click="startDatabase">启动 PostgreSQL</ElButton>
        <ElButton v-else-if="step===2" type="primary" :disabled="!ready" @click="home()">完成</ElButton>
      </footer>
    </section>
  </main>
</template>

<style scoped>
.verification{padding-block:22px}
.verification .body{margin:12px 0;overflow:auto;min-height:0}
.verification .location{padding-block:8px}
.verification .row{min-height:clamp(37px,6vh,56px)}
</style>
