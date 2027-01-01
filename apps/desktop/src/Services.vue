<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { ElButton } from 'element-plus'

defineProps<{path:string;setup:boolean}>()
const emit=defineEmits<{exit:[available:boolean]}>()
const catalog=[
  {key:'postgres',title:'PostgreSQL',detail:'知识库、评估与模拟案例',port:15433},
  {key:'milvus',title:'Milvus',detail:'语义和混合检索',port:19530},
  {key:'attu',title:'Attu',detail:'查看向量与来源字段',port:3010}
] as const
type Key=typeof catalog[number]['key']
interface Service {status:string;health:string;storage:string;restart:string;exitCode:number;oom:boolean}
interface Snapshot {memory:number;edu:boolean;docker:boolean;services:Partial<Record<Key,Service>>}
const folders=[['root','打开数据目录'],['originals','原始文档'],['exports','导出文件'],['backups','备份'],['logs','运行日志']]
const state=ref<Snapshot>()
const busy=ref(''),error=ref(''),notice=ref(''),updated=ref('')
const memory=ref<number>()
const pending=ref<Key>()
const low=computed(()=>memory.value===undefined||memory.value<3072)
const locked=computed(()=>!!busy.value||!!pending.value)
const pair:Key[]=['postgres','milvus']
const get=(key:Key)=>state.value?.services[key]
const running=(key:Key)=>get(key)?.status==='running'
const ready=(key:Key)=>running(key)&&(!get(key)?.health||get(key)?.health==='healthy')
function label(key:Key){
  const s=get(key)
  if(!s) return state.value?.docker?'未找到':'未连接'
  if(s.status==='running') return ready(key)?'运行中':s.health==='starting'?'启动中':'异常'
  return {exited:'已停止',created:'待启动',paused:'已暂停',restarting:'重启中'}[s.status]||s.status
}
const canStart=(key:Key)=>!low.value&&['created','exited'].includes(get(key)?.status||'')
const canPair=computed(()=>pair.some(canStart)&&pair.every(k=>ready(k)||canStart(k)))
async function call<T>(action:string,args:Record<string,unknown>={}){
  return invoke<T>('library',{action,args})
}
async function read(){
  state.value=await call<Snapshot>('serviceStatus')
  memory.value=state.value.memory
  updated.value=new Date().toLocaleTimeString()
}
async function run(title:string,fn:()=>Promise<void>){
  if(busy.value)return
  busy.value=title
  error.value=notice.value=''
  try{await fn()}catch(e){error.value=String(e)}
  finally{busy.value=''}
}
function refresh(){return run('读取服务状态',read)}
function open(target:string){
  run('打开位置',async()=>{await invoke('open_location',{target})})
}
function control(keys:Key[],start:boolean){
  const confirmed=!start&&keys.length===1&&pending.value===keys[0]
  if(!start&&!confirmed)return
  pending.value=undefined
  run('检查服务',async()=>{
    try{
      await read()
      for(const key of keys){
        if(start&&ready(key))continue
        if(!start&&!running(key))continue
        if(start&&!canStart(key))throw new Error(low.value?'可用内存不足 3 GiB，已暂停启动。':'请检查容器状态后重试。')
        busy.value=(start?'正在启动 ':'正在停止 ')+catalog.find(s=>s.key===key)?.title
        await call('serviceControl',{service:key,start,confirmed})
        await read()
        if(start?!ready(key):running(key))throw new Error('状态尚未更新，请稍后刷新。')
      }
      if(!start&&get(keys[0])?.exitCode)throw new Error('服务已停止，但退出码异常。请查看 Docker 日志，下次启动后核对数据。')
      notice.value=start?'所选服务已运行。':'服务已停止。'
    }catch(e){
      await read().catch(()=>{state.value=undefined})
      throw e
    }
  })
}
let timer:number,checking=false
onMounted(()=>{
  refresh()
  timer=window.setInterval(async()=>{
    if(checking||busy.value||document.hidden)return
    checking=true
    try{memory.value=(await call<{memory:number}>('resources')).memory}
    catch{memory.value=undefined}
    finally{checking=false}
  },5000)
})
onUnmounted(()=>window.clearInterval(timer))
</script>

<template>
  <div class="center">
    <header>
      <button class="back" :disabled="locked" @click="emit('exit',!!state&&(!state.edu||ready('postgres')))">‹　{{ setup||!state||(state.edu&&!ready('postgres'))?'返回设置':'返回工作区' }}</button>
      <span>GeoRAG　/　{{ state?.edu?'edu_rag':'本机' }}</span>
    </header>
    <div class="content">
      <div class="line">
        <h1>服务与存储</h1>
        <span class="memory" :class="{low}">可用内存　{{ memory===undefined?'待检查':(memory/1024).toFixed(2)+' GiB' }}</span>
      </div>
      <div class="line tools">
        <span>服务状态 {{ updated||'读取中' }}</span>
        <ElButton :disabled="locked" @click="refresh">刷新状态</ElButton>
        <ElButton v-if="state?.edu" type="primary" :disabled="locked||!canPair" @click="control(pair,true)">启动 PostgreSQL 和 Milvus</ElButton>
      </div>
      <p role="status" :class="{low:!!error||low}">{{ busy||error||notice||(low?'启动服务需 3 GiB 可用内存。':state?.edu&&!state.docker?'请先打开 Docker Desktop，再刷新状态。':'只在点击后启动服务。语义检索还需本机 Ollama 和 BGE-M3。') }}</p>
      <template v-if="state?.edu">
        <div class="services">
          <div class="service" v-for="item in catalog" :key="item.key">
            <div class="info">
              <strong>{{ item.title }}</strong> <code>{{ item.port }}</code>
              <p>{{ item.detail }}</p>
              <p v-if="get(item.key)?.storage" class="store">{{ get(item.key)?.storage }}</p>
              <p v-if="get(item.key)?.status==='exited'&&get(item.key)?.exitCode" class="low">
                上次退出码 {{ get(item.key)?.exitCode }} · {{ get(item.key)?.oom?'内存不足':'请核对 Docker 日志' }}
              </p>
            </div>
            <div>
              <b :class="{ok:ready(item.key)}">{{ label(item.key) }}</b>
              <p v-if="get(item.key)">自启动 {{ ['no',''].includes(get(item.key)!.restart)?'已关':get(item.key)?.restart }}</p>
            </div>
            <div class="actions">
              <ElButton v-if="item.key==='attu'&&ready('attu')" :disabled="locked||!ready('milvus')" @click="open('attu')">打开 Attu</ElButton>
              <ElButton v-if="running(item.key)" :disabled="locked" @click="pending=item.key">停止 {{ item.title }}</ElButton>
              <ElButton v-else :disabled="locked||!canStart(item.key)" @click="control([item.key],true)">启动 {{ item.title }}</ElButton>
            </div>
            <div class="confirm" v-if="pending===item.key" role="alert">
              <span>停止 {{ item.title }} 可能中断其他程序，请确认当前没有任务。</span>
              <ElButton @click="pending=undefined">取消</ElButton>
              <ElButton type="danger" @click="control([item.key],false)">确认停止</ElButton>
            </div>
          </div>
        </div>
      </template>
      <p v-else-if="state">当前使用内置 PostgreSQL，打开知识库时按需运行。向量服务在「检索与问答」内管理。</p>
      <h2>本机资料</h2>
      <div class="location">
        <code>{{ path }}</code>
        <div class="folders">
          <ElButton v-for="[key,text] in folders" :key="key" :disabled="locked" @click="open(key)">{{ text }}</ElButton>
        </div>
      </div>
      <p v-if="state?.edu">数据库和向量由 Docker 单独保存。退出 GeoRAG 会保留共享服务的当前状态。</p>
    </div>
  </div>
</template>

<style scoped>
.center{height:100vh;overflow:auto}
header,.line,.actions,.confirm{display:flex;align-items:center;gap:10px}
header{background:#103e3c;color:#c8e4da;padding:14px 5%;justify-content:space-between;font-size:14px}
.back{color:white;background:none;border:0;font:inherit;cursor:pointer;padding:6px 0}
.content{max-width:1024px;margin:auto;padding:24px 5%}
.line{justify-content:space-between}
.memory{font-variant-numeric:tabular-nums;background:#edf7f2;color:#126b5b;border-radius:6px;padding:8px 14px}
.low{color:#934019;background:#fff6ed}
.tools{margin-top:16px;font-size:14px;color:#526f69}
.tools span{margin-right:auto}
.services{margin-top:14px;border-top:2px solid #1f7363}
.service{display:grid;grid-template-columns:minmax(180px,1fr) 112px 245px;align-items:center;gap:12px;padding:13px 0;border-bottom:1px solid #dae7e3}
.info code{margin-left:6px;color:#5c716f}
.service p{margin:3px 0 0;font-size:13px;line-height:1.45;overflow-wrap:anywhere}
.store{font-family:Consolas,monospace}
.actions{justify-content:flex-end}
.confirm{grid-column:1/-1;background:#fff4eb;color:#843410;padding:12px;font-size:14px}
.confirm span{flex:1}
h2{margin-top:20px}
.folders{padding:0;margin-top:8px;display:flex;gap:8px;flex-wrap:wrap}
.el-button+.el-button{margin:0}
</style>
