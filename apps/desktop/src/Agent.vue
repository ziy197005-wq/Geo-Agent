<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { ElButton, ElDialog } from 'element-plus'

type Tool = 'search'|'count'|'cases'
interface Row {
  id:string; title:string; kind:string; total:number; observations:string; note:string
  lon:number; lat:number; page:number; rev:number; start:number; end:number; text:string
}
interface Step {tool:Tool; rows:Row[]; label?:string}
interface Proposal {title:string; token:string; before:string; after:string}
interface Reply extends Proposal {
  libraries:{id:string;name:string;documents:number;demo:boolean}[]; kinds:string[]; steps:Step[]; reason:string; saved:boolean
}
const modules=[
  {id:'library',label:'打开知识库',icon:'M3 5h6l3 3h9v12H3z M3 11h18'},
  {id:'simulation',label:'模拟案例',icon:'M2 19 9 5l4 8 3-5 6 11z M7 10l2 1 2-1'},
  {id:'evaluation',label:'评估实验',icon:'M3 3v18h18 M8 16v-5 M13 16V6 M18 16V9'},
  {id:'research',label:'研究资料',icon:'M5 3h10l4 4v14H5z M14 3v5h5 M9 12h6 M9 16h5'},
  {id:'services',label:'服务与存储',icon:'M3 4h18v6H3z M3 14h18v6H3z M6 7h2 M6 17h2'}
] as const
type Panel=typeof modules[number]['id']
const props=defineProps<{qwen:boolean;active:boolean;selected:string}>()
const emit=defineEmits<{settings:[];open:[panel:Panel];select:[id:string]}>()
const names={search:'知识库摘录',count:'按灾种统计',cases:'最近模拟案例'}
const rankings={bm25:'关键词 · BM25',dense:'语义 · BGE-M3',hybrid:'混合 · RRF'}
const retrieval=ref<keyof typeof rankings>('bm25')
const reasons:Record<string,string>={done:'已完成',limit:'已达到调用上限',repeat:'已拦截重复调用',
  timeout:'已达时间预算，停止后续调用',unsupported:'没有可用的工具，请调整任务或指定工具'}
const libraries=ref<Reply['libraries']>([]), kinds=ref<string[]>([])
const kb=ref(''), kind=ref(''), mode=ref('search'), query=ref('')
const current=computed(()=>libraries.value.find(x=>x.id===kb.value))
const demo=computed(()=>libraries.value.find(x=>x.demo&&x.documents>0))
const canEdit=ref(false)
function selectLibrary(id:string) {
  kb.value=id
  emit('select',id)
}
function tryDemo() {
  if(!demo.value) return
  selectLibrary(demo.value.id)
  mode.value='search'
  query.value='GEO001 的24小时累计降雨量是多少？'
  focusComposer()
}
const limit=ref(3), timeout=ref(60)
const busy=ref(false), error=ref(''), status=ref(''), loaded=ref(false)
const turns=ref<{question:string;scope:string;steps:Step[];reason:string}[]>([])
const input=ref<HTMLTextAreaElement>(), transcript=ref<HTMLDivElement>()
const typing=computed(()=>['auto','search'].includes(mode.value))
const missing=computed(()=>mode.value==='search'&&!kb.value)
const disabled=computed(()=>busy.value||!loaded.value||missing.value||(typing.value&&!query.value.trim()))
async function focusComposer() {
  await nextTick()
  input.value?.focus()
}
const editing=ref<Row>(), note=ref(''), proposal=ref<Proposal>()
async function send(action:string,args:Record<string,unknown>={},panel?:Panel) {
  if (busy.value) return
  busy.value=true
  error.value=''
  try {
    const data=await invoke<Reply>('library',{action:'agent'+action,args})
    if(action==='Close') {
      canEdit.value=false
      if(panel) emit('open',panel)
      else emit('settings')
    }
    if(action==='List') {
      libraries.value=data.libraries
      kinds.value=data.kinds
      selectLibrary(data.libraries.find(x=>x.id===props.selected)?.id
        ||data.libraries.find(x=>x.documents>0)?.id||data.libraries[0]?.id||'')
      if(!kb.value&&props.qwen) mode.value='auto'
      loaded.value=true
    }
    if(action==='Run') {
      canEdit.value=true
      const library=libraries.value.find(x=>x.id===kb.value)?.name
      const question=query.value.trim()
      turns.value.push({
        question:typing.value?question:mode.value==='overview'?'先统计，再列出案例':names[mode.value as Tool],
        scope:[typing.value?library:'',data.steps.some(s=>s.tool==='search')?rankings[retrieval.value]:'',
          mode.value==='search'?'':kind.value||'全部灾种'].filter(Boolean).join(' · '),
        steps:data.steps,reason:reasons[data.reason]
      })
      if(turns.value.length>12) turns.value.shift()
      if(typing.value) query.value=''
      status.value=''
      await nextTick()
      transcript.value?.lastElementChild?.scrollIntoView({block:'start'})
    }
    if(action==='Propose') proposal.value=data
    if(action==='Confirm' && data.saved) {
      turns.value=[]
      status.value='备注已保存，请重新查询以查看最新记录'
    }
  } catch(e) { error.value=String(e) }
  finally {
    if(action==='Confirm') {editing.value=undefined;proposal.value=undefined}
    busy.value=false
    if(action==='List'||action==='Run') focusComposer()
  }
}
function run() {
  if(disabled.value) return
  canEdit.value=false
  status.value=''
  const prompt=['auto','search'].includes(mode.value)?query.value.trim():''
  send('Run',{mode:mode.value,kb:kb.value,retrieval:retrieval.value,query:prompt,kind:mode.value==='search'?'':kind.value,limit:limit.value,timeout:timeout.value})
}
function enter(e:KeyboardEvent) {
  if(e.isComposing||e.shiftKey) return
  e.preventDefault()
  input.value?.form?.requestSubmit()
}
function cancel() {
  if(proposal.value) send('Confirm',{token:proposal.value.token,approve:false})
  else {editing.value=undefined;error.value=''}
}
watch(()=>props.active,active=>{
  if(active) {
    loaded.value=false
    send('List')
  }
},{immediate:true})
</script>

<template>
  <div class="workspace">
  <form class="agent" @submit.prevent="run">
    <div class="controls">
      <div class="wordmark">
        <svg viewBox="0 0 32 32" width="32" height="32" aria-hidden="true">
          <path d="M2 24 15 6 30 24" stroke="white" fill="none" stroke-width="3"/>
          <path d="M8 28 15 18 24 28" stroke="#91e2c2" fill="none" stroke-width="3"/>
        </svg> GeoRAG
      </div>
      <nav aria-label="工作区模块">
        <button v-for="item in modules" :key="item.id" type="button" :disabled="busy" @click="send('Close',{},item.id)">
          <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linejoin="round" stroke-width="1.7" aria-hidden="true"><path :d="item.icon"/></svg>
          {{ item.label }}
        </button>
      </nav>
      <fieldset :disabled="busy">
        <label>检索方式<select v-model="mode">
          <option value="auto">本机 Qwen 自动规划</option>
          <option value="overview">先统计，再列出案例</option>
          <option v-for="(name,key) in names" :key="key" :value="key">{{ name }}</option>
        </select></label>
        <template v-if="mode==='auto'||mode==='search'">
          <label>当前知识库<select v-model="kb" :required="mode==='search'" @change="selectLibrary(kb)">
            <option value="">不使用知识库</option>
            <option v-for="lib in libraries" :key="lib.id" :value="lib.id">{{ lib.name }}（{{ lib.documents }}）</option>
          </select></label>
          <label v-if="kb">知识库检索<select v-model="retrieval">
            <option v-for="(name,key) in rankings" :key="key" :value="key">{{ name }}</option>
          </select></label>
          <p v-if="kb&&retrieval!=='bm25'" class="help">需启动 Ollama、Milvus 并完成索引。可在知识库的「检索与问答」核对。</p>
        </template>
        <label v-if="mode!=='search'" class="filter">模拟案例筛选<select v-model="kind">
          <option value="">全部灾种</option><option v-for="k in kinds" :key="k">{{ k }}</option>
        </select></label>
        <details>
        <summary>调用限制</summary>
        <div class="limits">
          <label>调用上限<input v-model.number="limit" type="number" min="1" max="3" required></label>
          <label>时间预算（秒）<input v-model.number="timeout" type="number" min="10" max="90" required></label>
        </div>
        </details>
        <p class="help" v-if="!qwen">未检测到可用的 Qwen，仍可检索知识库或手动选择工具。</p>
      </fieldset>
      <button type="button" class="settings" :disabled="busy" @click="send('Close')">环境设置</button>
    </div>
    <div class="results">
      <header><h1>Agent 对话检索</h1><ElButton :disabled="busy||!turns.length" @click="turns=[];status='';error='';focusComposer()">清空对话</ElButton></header>
      <div class="connection" aria-live="polite">
        <span v-if="!loaded">{{ busy?'正在连接知识库…':'知识库未连接' }}</span>
        <span v-else-if="typing && current">已关联 · {{ current.name }} · {{ current.documents }} 份资料</span>
        <span v-else>{{ typing?'未选择知识库':'模拟案例库 · 仅供教学' }}</span>
        <button type="button" v-if="demo && loaded" :disabled="busy" @click="tryDemo">试查 GEO001</button>
      </div>
      <div class="transcript" ref="transcript" role="log" aria-label="检索记录">
        <div v-if="!turns.length && loaded" class="intro">
          <h2>{{ !libraries.length?'先准备一份本地资料':'想查找什么资料？' }}</h2>
          <p v-if="!libraries.length || current?.documents===0">选择「打开知识库」新建知识库或导入文档。也可以直接使用模拟案例工具。</p>
          <p v-else>选择知识库，输入问题或关键词，查看最多 3 条带页码的原文。</p>
          <p>每轮独立检索。保留最近 12 轮，进入环境设置或退出应用后清空。</p>
        </div>
        <div v-for="(turn,n) in turns" :key="n" class="turn">
          <div class="question">{{ turn.question }}</div>
          <p class="scope">{{ turn.scope }} · {{ turn.reason }}</p>
          <article v-for="(step,i) in turn.steps" :key="i">
        <h2>{{ i+1 }}　{{ names[step.tool] }}</h2>
        <strong v-if="step.label">{{ step.label }}</strong>
        <p v-if="!step.rows.length">没有匹配记录</p>
        <div class="record" v-for="(row,j) in step.rows" :key="j">
          <template v-if="step.tool==='search'">
            <b>{{ row.title }} · 版本 {{ row.rev }} · 第 {{ row.page }} 页</b>
            <p>字符范围 [{{ row.start }}, {{ row.end }})</p><p>{{ row.text }}</p>
          </template>
          <template v-else-if="step.tool==='count'">{{ row.kind }}　<b>{{ row.total }} 条</b></template>
          <template v-else>
            <b>{{ row.kind }} · {{ row.title }}</b>
            <p>模拟经度 {{ row.lon }}　模拟纬度 {{ row.lat }}</p>
            <p>{{ row.observations }}</p><p>备注　{{ row.note || '无' }}</p>
            <ElButton v-if="canEdit && n===turns.length-1 && !error" link type="primary" :disabled="busy" @click="editing=row;note=row.note;error=''">修改备注</ElButton>
          </template>
        </div>
      </article>
        </div>
      </div>
      <div class="composer">
        <p v-if="error && !editing" role="alert">{{ error }}</p>
        <ElButton v-if="!loaded&&!busy" @click="send('List')">重试加载</ElButton>
        <p aria-live="polite">{{ busy?'正在处理…':status||(missing?'请先选择知识库':typing?'Enter 发送，Shift + Enter 换行':'按所选条件查询模拟案例') }}</p>
        <div class="composeBox">
          <textarea v-if="typing" v-model="query" ref="input" rows="2" maxlength="300" required aria-label="检索问题"
            :disabled="busy" @keydown.enter="enter" placeholder="输入问题，例如：滑坡监测采用了哪些方法？"></textarea>
          <ElButton native-type="submit" type="primary" :loading="busy" :disabled="disabled">{{typing?'发送':'执行查询'}}</ElButton>
        </div>
      </div>
    </div>
  </form>
    <ElDialog :model-value="!!editing" :show-close="false" :close-on-click-modal="false"
      :close-on-press-escape="false" width="480px" title="模拟案例 · 教学备注">
      <b>{{ editing?.title }}</b>
      <template v-if="proposal">
        <p>原备注　{{ proposal.before || '无' }}</p>
        <p>新备注　{{ proposal.after || '（清空）' }}</p>
        <p>本次确认 2 分钟内有效。</p>
      </template>
      <textarea v-else v-model="note" :disabled="busy" maxlength="500" rows="5" aria-label="新备注"></textarea>
      <p v-if="error" role="alert">{{ error }}</p>
      <template #footer>
        <ElButton :disabled="busy" @click="cancel">取消</ElButton>
        <ElButton v-if="proposal" type="primary" :loading="busy"
          @click="send('Confirm',{token:proposal.token,approve:true})">确认保存</ElButton>
        <ElButton v-else type="primary" :loading="busy" :disabled="note===editing?.note"
          @click="send('Propose',{id:editing?.id,note})">预览修改</ElButton>
      </template>
    </ElDialog>
  </div>
</template>

<style scoped>
.agent{display:grid;grid-template-columns:286px 1fr;height:100vh;background:#f2f6f4}
.controls,.results{padding:24px;min-width:0;min-height:0}
.controls{overflow:auto;background:#103e3c;color:white;display:flex;flex-direction:column}
.wordmark{display:flex;align-items:center;gap:10px;font-size:24px;font-weight:650}
nav{display:grid;gap:3px;margin:20px 0;padding-bottom:16px;border-bottom:1px solid #376561}
nav button,.settings{display:flex;gap:13px;align-items:center;background:none;text-align:left;padding:10px;border:none;border-radius:6px;color:#edf8f4;font:inherit;cursor:pointer}
nav button svg{color:#98dfc7}
nav button:hover,.settings:hover{background:#225852}
button:disabled{cursor:default;opacity:.6}
.settings{margin-top:auto;font-size:14px;color:#c5e5d9}
summary{cursor:pointer;font-size:14px;margin-bottom:10px}
.results{display:grid;grid-template-rows:auto auto minmax(0,1fr) auto;gap:12px}
.connection{display:flex;align-items:center;justify-content:space-between;gap:8px;padding-bottom:12px;border-bottom:1px solid #d5e4dc}
.connection span{overflow-wrap:anywhere}
.connection button{color:#106659;border:1px solid #a8d3c4;background:#e6f6ef;border-radius:16px;padding:6px 12px;white-space:nowrap;cursor:pointer}
.transcript{overflow:auto;min-height:0;padding-right:8px}
.intro{max-width:420px;margin:12vh auto 0}
.intro h2{font-size:24px}
.help{color:#c5e5d9}
.question{margin-left:auto;max-width:85%;width:fit-content;background:#d2eee3;padding:12px 16px;border-radius:14px 14px 2px 14px;overflow-wrap:anywhere;white-space:pre-wrap}
.scope{text-align:right;font-size:13px}
.turn{padding:8px 0 18px}
.composer{background:white;border:1px solid #ccdcd6;padding:12px 16px;border-radius:12px}
.composer:focus-within{border-color:#126b5b}
.composer p{font-size:13px;margin:0}
.composeBox{display:flex;align-items:end;justify-content:end;gap:12px}
.composeBox textarea{resize:none;outline:none;border:none;padding:4px 0;font-size:16px}
h1{font-size:23px;margin:0}
fieldset{border:0;margin:0;padding:0;min-width:0}
label{display:block;font-size:13px;color:#d0e6dc;margin-bottom:15px}
input,select,textarea{display:block;width:100%;border:1px solid #ccdcd6;border-radius:5px;padding:8px;margin-top:6px;color:#153d35;font-family:inherit;font-size:14px}
textarea{resize:vertical}
.limits,header{display:flex;gap:14px}
.limits label{width:50%}
fieldset button{width:100%;background:#9de5c5;color:#123d36;border:0;font-weight:600;height:38px;margin-bottom:16px}
header{justify-content:space-between;font-size:20px;font-weight:600;align-items:center}
span{font-size:14px;color:#126b5b}
article{background:white;border:1px solid #dbe7e2;border-radius:10px;padding:20px;margin:18px 0}
h2{margin:0 0 10px}
strong{color:#945314;font-size:13px}
.record{border-top:1px solid #e2ebe7;padding-top:12px;margin-top:12px}
p,b{white-space:pre-wrap;overflow-wrap:anywhere}
b{display:inline;color:inherit;font-weight:600}
b:before{display:none}
[role=alert]{color:#a63a23}
</style>
