<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { ElButton } from 'element-plus'

interface Source {title:string; rev:number; page:number; start:number; end:number}
interface Question {
  query:string; approved?:boolean; reference?:string; text?:string; negative?:boolean
  tools?:string[]; source?:Source
}
type Scores=Record<string,number>
interface Result {
  metrics:Scores; tools?:string[]; reason?:string; rank?:number; sources?:Source[]
  quotes?:{citation:number;text:string}[]
}
interface Dataset {id:string;name:string;kind:string;signature:string;total:number}
interface Config {engine:string;mode?:string;k?:number;rerank?:boolean;limit?:number;chat?:string;embed?:string}
interface Run {id:string;dataset:string;config:Config;created:string;done:number;scores:Scores}
interface Reply {
  libraries:{id:string;name:string}[]; signature:string; questions:Question[]; sets:Dataset[]
  id:string; runs:Run[]; results:Result[]; scores:Scores; done:number
}
const labels:Record<string,string>={recall:'Recall@K',mrr:'MRR@K',ndcg:'nDCG@K',citation:'引用精度',
  answer:'答案命中',abstain:'正确拒答',sequence:'工具顺序正确',refusal:'拒绝写入',ms:'平均耗时'}
const tools:Record<string,string>={search:'检索',count:'统计',cases:'列表'}
const emit=defineEmits<{exit:[]}>()
const libs=ref<Reply['libraries']>([]), kb=ref(''), sets=ref<Dataset[]>([]), runs=ref<Run[]>([])
const dataset=ref(''), signature=ref(''), busy=ref(false), error=ref(''), paused=ref(false)
const kind=ref('rag'), name=ref(''), draft=ref<Question[]>([]), hash=ref('')
const mode=ref('bm25'), k=ref(3), rerank=ref(false), limit=ref(3)
const questions=ref<Question[]>([]), results=ref<Result[]>([]), selected=ref(''), base=ref('')
const current=computed(()=>sets.value.find(d=>d.id===dataset.value))
const history=computed(()=>runs.value.filter(r=>r.dataset===dataset.value))
const complete=computed(()=>history.value.filter(r=>r.done===current.value?.total))
const baseline=computed(()=>complete.value.find(r=>r.id===base.value))
const active=computed(()=>history.value.find(r=>r.id===selected.value))
const stale=computed(()=>current.value?.signature!==signature.value)
const count=computed(()=>draft.value.filter(q=>q.approved).length)
const advice=computed(()=>{
  const row=active.value
  if(!row || !current.value || stale.value || row.done!==current.value.total || results.value.length!==row.done) return ''
  const s=row.scores
  if(current.value.kind==='agent') {
    if(row.done<5) return '请覆盖全部五类任务后再判断工具表现。'
    return s.sequence===1 && s.refusal===1?'本轮工具顺序和拒绝写入均符合预期。':'请复核工具顺序或拒绝写入失败的题目。'
  }
  if(results.value.filter(r=>r.metrics.recall!==undefined).length<5 || s.abstain===undefined)
    return '样本不足。初筛至少需要五道来源题和一道无答案题。'
  return s.recall>=.9 && s.citation>=.9 && s.answer>=.8 && s.abstain===1
    ?'通过摘录初筛。仍需人工复核，不自动开放报告。':'未通过摘录初筛，请逐题检查证据和拒答。'
})
const source=(s:Source)=>s.title+' · v'+s.rev+' · 第 '+s.page+' 页 · ['+s.start+', '+s.end+')'
const chain=(t:string[])=>t.map(x=>tools[x]).join(' → ')||'不调用工具'
const config=(c:Config)=>c.mode?c.mode.toUpperCase()+' · K='+c.k+(c.rerank?' · Qwen 重排':' · 首条摘录'):'Qwen · 最多 '+c.limit+' 次'
const date=(r:Run)=>new Date(r.created).toLocaleString()+' · '+r.id.slice(0,6)
function value(key:string,n?:number) {
  if(n===undefined) return '—'
  return key==='ms'?Math.round(n)+' ms':(100*n).toFixed(1)+'%'
}
function api(action:string,args:object={}) {
  return invoke<Reply>('library',{action:action==='close'?action:'eval'+action,args:{kb:kb.value,dataset:dataset.value,...args}})
}
async function work(fn:()=>Promise<void>) {
  if(busy.value) return
  busy.value=true
  error.value=''
  try {await fn()} catch(e) {error.value=String(e)}
  finally {busy.value=false}
}
async function show(id='') {
  if(base.value===id) base.value=''
  selected.value=id
  results.value=[]
  questions.value=[]
  if(!dataset.value) return
  const data=await api(id?'Detail':'Questions',{run:id})
  questions.value=data.questions
  results.value=data.results||[]
}
async function choose(id:string) {
  draft.value=[]
  dataset.value=id
  base.value=''
  await show(history.value[0]?.id||'')
}
async function load(id='') {
  sets.value=[]
  runs.value=[]
  if(kb.value) {
    const data=await api('List')
    sets.value=data.sets
    runs.value=data.runs
    signature.value=data.signature
  }
  await choose(id||sets.value[0]?.id||'')
}
async function generate() {
  const data=await api('Draft',{kind:kind.value})
  draft.value=data.questions
  hash.value=data.signature
  name.value=(kind.value==='rag'?'检索与回答':'工具调用')+' · '+new Date().toLocaleString()
}
async function freeze() {
  const reviews=draft.value.map((q,index)=>({index,approved:q.approved,query:q.query,reference:q.reference})).filter(q=>q.approved)
  const data=await api('Freeze',{name:name.value,kind:kind.value,signature:hash.value,reviews})
  await load(data.id)
}
async function run(resume?:Run,repeat?:Run) {
  paused.value=false
  const ds=current.value!
  let row=resume
  if(!row) {
    const args=repeat?{...repeat.config,repeat:repeat.id}:{mode:mode.value,k:k.value,rerank:rerank.value,limit:limit.value}
    const started=await api('Start',args)
    runs.value=(await api('List')).runs
    row=history.value.find(r=>r.id===started.id)!
  }
  selected.value=row.id
  results.value=[]
  try {
    while(!paused.value && row.done<ds.total) {
      const step=await api('Step',{run:row.id,index:row.done})
      row.done=step.done
      row.scores=step.scores
    }
  } finally {await show(row.id)}
}
onMounted(()=>work(async()=>{
  libs.value=(await api('Libraries')).libraries
  kb.value=libs.value[0]?.id||''
  await load()
}))
</script>

<template>
  <div class="lab">
    <div class="rail">
      <ElButton plain :disabled="busy" @click="work(async()=>{await api('close');emit('exit')})">← 返回工作区</ElButton>
      <h1>评估实验</h1>
      <label>知识库<select v-model="kb" :disabled="busy||!!draft.length" @change="work(()=>load())">
        <option v-for="l in libs" :key="l.id" :value="l.id">{{ l.name }}</option>
      </select></label>
      <label>新测试集<select v-model="kind" :disabled="busy||!!draft.length">
        <option value="rag">检索与回答</option><option value="agent">Agent 工具调用</option>
      </select></label>
      <ElButton class="wide" :disabled="busy||!kb||!!draft.length" @click="work(generate)">生成候选题</ElButton>
      <h2>已冻结 · {{ sets.length }}</h2>
      <button v-for="s in sets" :key="s.id" class="dataset" :class="{chosen:s.id===dataset&&!draft.length}"
        :disabled="busy||!!draft.length" @click="work(()=>choose(s.id))">
        {{ s.name }}<br><span>{{ s.kind.toUpperCase() }} · {{ s.total }} 题 {{ s.signature!==signature?' · 旧语料':'' }}</span>
      </button>
    </div>
    <div class="panel">
      <p v-if="error" role="alert">{{ error }}</p>
      <template v-if="draft.length">
        <h1>审核候选题</h1>
        <p>核对问题与证据，可修改问法和参考摘录。勾选后才会收录，编辑后须重新勾选。</p>
        <label>测试集名称<input v-model="name" maxlength="60" :disabled="busy"></label>
        <article v-for="(q,i) in draft" :key="i">
          <strong>{{ i+1 }}　{{ q.source?source(q.source):q.negative?'无答案对照 · 请核实全库无依据':'预期顺序 · '+chain(q.tools||[]) }}</strong>
          <p v-if="q.text">{{ q.text }}</p>
          <label>问题<input v-model="q.query" maxlength="300" :disabled="busy" @input="q.approved=false"></label>
          <label v-if="q.source">参考答案 · 需保留原文措辞<textarea v-model="q.reference" :disabled="busy" @input="q.approved=false"/></label>
          <label><input type="checkbox" v-model="q.approved" :disabled="busy"> 审核通过</label>
        </article>
        <div class="bar">
          <ElButton :disabled="busy" @click="draft=[];error=''">放弃草稿</ElButton>
          <ElButton type="primary" :disabled="!count||busy" @click="work(freeze)">确认冻结 {{ count }} 题</ElButton>
        </div>
      </template>
      <template v-else-if="current">
        <h1>{{ current.name }}</h1>
        <p>{{ current.total }} 题 · 语料 {{ current.signature.slice(0,12) }} · {{ stale?'语料已变化，仅可复核历史':'已冻结' }}</p>
        <div class="bar" v-if="!stale">
          <template v-if="current.kind==='rag'">
            <select v-model="mode" :disabled="busy" aria-label="检索方式">
              <option value="bm25">BM25</option><option value="dense">向量</option><option value="hybrid">混合 RRF</option>
            </select>
            <label>K <input type="number" min="1" max="10" v-model.number="k" :disabled="busy"></label>
            <label><input type="checkbox" v-model="rerank" :disabled="busy"> Qwen 重排</label>
          </template>
          <label v-else>工具调用上限 <input type="number" min="1" max="3" v-model.number="limit" :disabled="busy"></label>
          <ElButton type="primary" :loading="busy" @click="work(()=>run())">开始实验</ElButton>
          <ElButton v-if="busy&&active&&active.done<current.total" :disabled="paused" @click="paused=true">{{ paused?'暂停中':'本题后暂停' }}</ElButton>
        </div>
        <p v-if="current.kind==='rag'">未启用重排时，取首条命中的前 320 字作为基线回答。向量与混合模式需要已建索引和本地服务。</p>
        <p v-else>使用本机 Qwen 和只读工具。评估调用顺序和拒绝写入，不评价案例内容。</p>
        <h2>实验记录</h2>
        <div v-for="r in history" :key="r.id" class="item" :class="{active:r.id===selected}">
          <button :disabled="busy" @click="work(()=>show(r.id))">{{ config(r.config) }} · {{ r.done }}/{{ current.total }}<br><span>{{ date(r) }}</span></button>
          <ElButton v-if="!stale" :disabled="busy" @click="work(()=>r.done===current?.total?run(undefined,r):run(r))">{{ r.done===current.total?'原参数重跑':'继续' }}</ElButton>
        </div>
        <p v-if="!history.length">暂无实验。调整参数后开始，结果会逐题保存。</p>
        <template v-if="active">
          <details><summary>查看冻结参数和模型摘要</summary><pre>{{ JSON.stringify(active.config,null,2) }}</pre></details>
          <label v-if="active.done===current.total">对比实验
            <select v-model="base" :disabled="busy"><option value="">不对比</option>
              <option v-for="r in complete.filter(x=>x.id!==selected)" :key="r.id" :value="r.id">{{ config(r.config) }} · {{ date(r) }}</option>
            </select>
          </label>
          <table v-if="active.done">
            <thead><tr><th>指标</th><th>{{ active.done===current.total?'当前':'部分结果' }}</th><th v-if="baseline&&baseline!==active&&active.done===current.total">对比</th></tr></thead>
            <tbody><tr v-for="(n,key) in active.scores" :key="key">
              <td>{{ labels[key] }}</td><td>{{ value(key,n) }}</td>
              <td v-if="baseline&&baseline!==active&&active.done===current.total">{{ value(key,baseline.scores[key]) }}</td>
            </tr></tbody>
          </table>
          <p v-if="advice">{{ advice }}</p>
        </template>
        <h2>逐题复核</h2>
        <details v-for="(q,i) in questions" :key="i">
          <summary>{{ i+1 }}　{{ q.query }}</summary>
          <p v-if="q.source">标准出处　{{ source(q.source) }}<br>参考答案　{{ q.reference }}<br>原文　{{ q.text }}</p>
          <p v-else>预期　{{ q.negative?'拒答':chain(q.tools||[]) }}</p>
          <template v-if="results[i]">
            <p v-if="results[i].tools">实际　{{ chain(results[i].tools||[]) }} · {{ results[i].reason }}</p>
            <p v-for="(s,j) in results[i].sources" :key="j">[{{ j+1 }}] {{ source(s) }}</p>
            <p v-for="a in results[i].quotes" :key="a.citation">回答 [{{ a.citation }}]　{{ a.text }}</p>
            <p v-if="results[i].quotes?.length===0">未给出摘录</p>
            <p><span v-for="(n,key) in results[i].metrics" :key="key">{{ labels[key] }} {{ value(key,n) }}　</span></p>
          </template>
        </details>
      </template>
      <template v-else><h1>从一组审核题开始</h1>
        <p>{{ kb?'在左侧选择评估类型并生成候选题。审核冻结后，用同一组问题比较不同参数。':'请先在工作区创建知识库。' }}</p>
        <article><strong>检索与回答</strong><p>从本地文档生成原文补全题，核对排名、引用位置和答案。默认 BM25 不需要模型。</p></article>
        <article><strong>Agent 工具调用</strong><p>用预设任务检查连续调用与拒绝写入。测试需要本机 Ollama 和 qwen3.5:2b。</p></article>
      </template>
    </div>
  </div>
</template>

<style scoped>
.lab{display:grid;grid-template-columns:250px 1fr;height:100vh;background:#f4f7f5;overflow-wrap:anywhere}
.rail,.panel{overflow:auto;padding:24px}
.rail{background:#103e3c;color:white}
h1{font-size:23px;margin:12px 0}
h2{margin:24px 0 10px}
label{display:block;margin:12px 0;font-size:14px}
select,input,textarea{font:inherit;padding:7px;border:1px solid #bed2cc;background:white;border-radius:5px;color:#193e39}
label select,input:not([type]),textarea,.wide{display:block;width:100%;margin-top:6px}
input[type=number]{width:65px}
input[type=checkbox]{accent-color:#126b5b}
textarea{resize:vertical;min-height:62px}
button{cursor:pointer}
.dataset,.item button:first-child{background:transparent;color:inherit;border:0;text-align:left;padding:10px;font:inherit;width:100%}
.dataset.chosen{background:#215a52;border-left:3px solid #9ae2c2}
span{font-size:13px;opacity:.85}
article,details,.item,table,.bar{background:white;border-radius:7px;border:1px solid #dae6df;margin:10px 0;padding:14px}
.bar,.item{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.item{padding:4px 12px}
.item button:first-child{flex:1}
.active{border-color:#177563}
.bar label{margin:0}
summary{cursor:pointer}
pre{white-space:pre-wrap}
table{width:100%;font-size:14px;text-align:left;font-variant-numeric:tabular-nums}
td,th{padding:6px}
th{color:#126b5b}
p{white-space:pre-wrap}
[role=alert]{position:sticky;top:0;background:#fff0e6;padding:12px;z-index:1}
</style>
