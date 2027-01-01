<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { ElButton } from 'element-plus'

interface Hit {
  doc:string; version:string; title:string; digest:string; rev:number; page:number
  start:number; end:number; parentStart:number|null; parentEnd:number|null
  text:string; parent:string|null; score:number; bm25:number|null; cosine:number|null
}
interface Results { hits:Hit[]; quotes:{citation:number;text:string}[] }
interface IndexState { indexed:number; total:number; stale:boolean; actual?:number; present?:boolean }
const props = defineProps<{kb:{id:string;name:string};files:{doc:string;title:string;rev:number}[]}>()
const emit = defineEmits<{busy:[value:boolean];close:[]}>()
const query=ref(''), doc=ref(''), page=ref<number|string>(''), limit=ref(5)
const mode=ref('bm25'), rerank=ref(false)
const state=ref<IndexState>({indexed:0,total:0,stale:false})
const result=ref<Results>()
const task=ref(''), failure=ref(''), notice=ref('')
const stop=ref(false)
const choices=[
  {value:'bm25',label:'关键词',help:'BM25 · 无需向量服务'},
  {value:'dense',label:'语义',help:'BGE-M3 · 余弦相似度'},
  {value:'hybrid',label:'混合',help:'BM25 与语义排名通过 RRF 融合'}
]
const complete=computed(()=>state.value.total>0 && state.value.total===state.value.indexed)
const indexing=computed(()=>task.value==='构建索引')
const checkedAt=ref('')
function clearAudit(){
  checkedAt.value=''
  state.value.actual=undefined
  state.value.present=undefined
}
function audit(){
  run('核对向量条数',async()=>{
    clearAudit()
    state.value=await call<IndexState>('indexState',{verify:true})
    if(state.value.actual!==undefined) checkedAt.value=new Date().toLocaleTimeString()
    else notice.value='没有当前版本的索引记录，请先构建索引。'
  })
}
const disabled=computed(()=>!!task.value || !query.value.trim() || !props.files.length ||
  (mode.value!=='bm25'&&!complete.value))

async function call<T>(action:string, args:Record<string,unknown>={}):Promise<T>{
  const reply=await invoke<T>('library',{action,args:{kb:props.kb.id,...args}})
  return reply
}
async function run(label:string, work:()=>Promise<void>){
  if(task.value) return
  task.value=label; emit('busy',true); failure.value=notice.value=''
  try { await work() }
  catch(e){ failure.value=String(e) }
  finally { task.value='';emit('busy',false) }
}
function service(start:boolean) {
  if(!start && !window.confirm('停止 Milvus 将中断其他程序的向量检索，确认停止？')) return
  run(start?'启动服务':'停止服务',async()=>{
    clearAudit()
    await call(start?'startVectors':'stopVectors',{confirmed:!start})
    notice.value=start?'向量服务已启动，可构建索引。':'向量服务已停止，索引保留。'
  })
}
function build(reset=false) {
  run('构建索引',async()=>{
    clearAudit()
    result.value=undefined
    stop.value=false
    do {
      state.value=await call<IndexState>('indexBatch',{reset})
      reset=false
    } while(!stop.value&&!complete.value)
    notice.value=complete.value?'索引已核验，可使用语义与混合检索。':'已暂停，下次可继续构建。'
  })
}
function search(){
  if(disabled.value) return
  result.value=undefined
  run(rerank.value?'检索并筛选证据':'检索中',async()=>{
    result.value=await call<Results>('search',{
      mode:mode.value,query:query.value,limit:limit.value,doc:doc.value,
      page:page.value===''?null:page.value,rerank:rerank.value
    })
  })
}
function clearResults(){
  result.value=undefined; failure.value=''
}
function cite(n:number){
  document.getElementById('source-'+n)?.focus()
}
onMounted(()=>run('读取索引',async()=>{state.value=await call<IndexState>('indexState')}))
</script>

<template>
  <article class="retrieval">
    <div class="top">
      <button type="button" :disabled="!!task" @click="emit('close')">‹　文档管理</button>
      <span>{{ kb.name }}</span>
    </div>
    <h1>检索与问答</h1>
    <form @submit.prevent="search" @input="clearResults" @change="clearResults">
      <fieldset :disabled="!!task">
        <div class="searchbox">
          <input v-model="query" aria-label="输入问题或关键词" maxlength="300" placeholder="输入问题、地名或灾害类型" />
          <ElButton type="primary" native-type="submit" :disabled="disabled">检索</ElButton>
        </div>
        <div class="options">
          <label v-for="c in choices" :key="c.value" :class="{active:mode===c.value}">
            <input v-model="mode" type="radio" :value="c.value">{{ c.label }}
          </label>
          <span>{{ choices.find(c=>c.value===mode)?.help }}</span>
        </div>
        <div class="filters">
          <label>文档<select v-model="doc"><option value="">全部有效文档</option>
            <option v-for="f in files" :key="f.doc" :value="f.doc">{{ f.title }} · V{{ f.rev }}</option>
          </select></label>
          <label>页码<input v-model.number="page" type="number" min="1" max="400" placeholder="不限"></label>
          <label>返回条数<select v-model.number="limit"><option v-for="n in [3,5,10]" :key="n" :value="n">{{ n }}</option></select></label>
        </div>
        <label class="check"><input v-model="rerank" type="checkbox">Qwen 本地重排与原文作答</label>
      </fieldset>
    </form>
    <details class="index" :open="mode!=='bm25'||indexing">
      <summary>数据库与向量索引　{{ state.indexed }} / {{ state.total }} 个切片　{{ state.stale?'资料已变化':complete?'进度已完成':'待构建' }}</summary>
      <div class="audit">
        <span>PostgreSQL</span>
        <span>{{ files.length }} 份有效文档 · {{ state.total }} 个切片 · 已登记 {{ state.indexed }} 条向量</span>
        <span>Milvus</span>
        <span aria-live="polite">
          <template v-if="state.actual===undefined">当前版本尚未核对</template>
          <template v-else>
            {{ checkedAt }} 实查 {{ state.actual }} 条 ·
            <strong :class="{warn:!state.present||state.actual!==state.total||!complete}">
              {{ !state.present?'集合缺失':state.actual!==state.indexed?'与登记数不符':complete?'条数一致':'尚未构建完毕' }}
            </strong>
          </template>
        </span>
      </div>
      <p>需要 Docker Desktop 和本机 Milvus 2.6.6。停止前请确认其他程序没有使用当前向量服务。</p>
      <div class="buttons">
        <ElButton :disabled="!!task" @click="service(true)">启动向量服务</ElButton>
        <ElButton :disabled="!!task||!state.indexed" @click="audit">核对向量条数</ElButton>
        <ElButton :disabled="!!task" @click="service(false)">停止服务</ElButton>
        <ElButton v-if="!indexing" type="primary" :disabled="!!task||!state.total" @click="build(complete)">
          {{ complete?'重新构建':state.indexed?'继续构建':'构建索引' }}
        </ElButton>
        <ElButton v-else :disabled="stop" @click="stop=true">{{ stop?'本批完成后暂停':'暂停' }}</ElButton>
      </div>
      <progress v-if="state.total" :value="state.indexed" :max="state.total"></progress>
    </details>
    <div aria-live="polite">
      <p v-if="failure" role="alert">{{ failure }}</p>
      <p v-if="task">{{ task }}，请稍候…</p>
      <p v-if="notice">{{ notice }}</p>
      <p v-if="!files.length">本库暂无文档，请返回文档管理导入资料。</p>
    </div>
    <template v-if="result">
      <div v-if="rerank" class="answer">
        <strong>原文作答</strong>
        <p v-if="!result.quotes.length">当前资料中没有筛选出足够的直接证据，暂不作答。</p>
        <p v-for="q in result.quotes" :key="q.citation">
          {{ q.text }} <button @click="cite(q.citation)">[{{ q.citation }}] 查看出处</button>
        </p>
      </div>
      <h2>检索结果　{{ result.hits.length }}</h2>
      <p v-if="!result.hits.length">没有匹配的原文。可更换关键词或放宽文档与页码限制。</p>
      <div v-for="(h,i) in result.hits" :id="'source-'+(i+1)" :key="h.version+'-'+h.page+'-'+h.start"
           class="source" tabindex="-1">
        <strong>[{{ i+1 }}]　{{ h.title }}</strong>
        <p class="meta">版本 {{ h.rev }}　·　第 {{ h.page }} 页　·　字符 {{ h.start+1 }}–{{ h.end }}
          <span v-if="mode==='hybrid'">　RRF {{ h.score.toFixed(4) }}</span>
          <span v-if="h.bm25!==null">　BM25 {{ h.bm25.toFixed(2) }}</span>
          <span v-if="h.cosine!==null">　余弦 {{ h.cosine.toFixed(3) }}</span>
        </p>
        <p class="quote">{{ h.text }}</p>
        <details><summary>{{ h.parent?'查看父块与来源':'查看来源标识' }}</summary>
          <p v-if="h.parent" class="quote">{{ h.parent }}</p>
          <p class="meta">原件 SHA-256　{{ h.digest }}</p>
        </details>
      </div>
    </template>
  </article>
</template>

<style scoped>
.retrieval{padding:28px 5% 60px;overflow:auto;overflow-wrap:anywhere}
.top,.options,.filters,.searchbox,.buttons,.check{display:flex;align-items:center;gap:12px}
.top{color:#54736e;font-size:14px;margin-bottom:20px}
button:not(.el-button),summary{font:inherit;color:#126b5b;background:none;border:0;padding:0;cursor:pointer}
button:disabled{cursor:default;opacity:.6}
fieldset{border:none;padding:0;margin:20px 0;min-width:0}
input,select{font:inherit;color:#173734;accent-color:#126b5b}
.searchbox{border:1px solid #83afa5;border-radius:8px;padding:6px 7px 6px 14px}
.searchbox:focus-within{outline:2px solid #469a85}
.searchbox input{min-width:0;flex:1;border:0;outline:0}
.searchbox .el-button{height:38px;width:88px}
.options,.filters,.check,.index,summary,.buttons{font-size:14px;margin-top:16px}
.options{flex-wrap:wrap;color:#617b76}
.active{color:#095949;font-weight:600}
.options input,.check input{margin:0 6px 0 0;vertical-align:middle}
.filters{display:grid;grid-template-columns:minmax(120px,1fr) 100px 100px}
.filters input,.filters select{display:block;width:100%;min-width:0;margin-top:6px;padding:8px;border:1px solid #c1d3cf;border-radius:5px;background:white}
.index,.answer{background:#eff7f4;padding:14px 18px;border-radius:8px}
.index summary{margin:0}
.audit{display:grid;grid-template-columns:auto 1fr;gap:9px 22px;margin-top:14px;padding:12px 0;border-block:1px solid #cadfd9;font-variant-numeric:tabular-nums}
.audit span:nth-child(odd),.audit strong{color:#126b5b;font-weight:600}
.audit .warn{color:#924407}
.buttons{flex-wrap:wrap;gap:6px}
.buttons .el-button{margin:0}
progress{width:100%;accent-color:#126b5b;margin-top:10px}
.answer{margin-top:18px;border-left:3px solid #126b5b}
.source{border-top:1px solid #dce9e4;padding:18px 0;scroll-margin:24px}
.source:focus{outline:2px solid #469a85;outline-offset:4px}
.quote,.answer p{color:#253f3d;white-space:pre-wrap;line-height:1.75;font-size:15px}
.meta{font-size:13px}
</style>
