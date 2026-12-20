<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { ElButton, ElDialog } from 'element-plus'

type Level='notes'|'summary'|'report'
interface Capability {level:Level;reason:string;model?:string;experiment?:string}
interface Entry {
  id:string; topic:string; level:Level; approved:string|null; created:string; signature:string
}
interface Evidence {
  doc:string; version:string; rev:number; title:string; digest:string; page:number
  start:number; end:number; quote:string; hash:string; clipped:boolean
}
interface Detail extends Entry {evidence:Evidence[];reason:string;model?:string;experiment?:string}
interface View {record:Detail;claims:{text:string;refs:number[]}[];stale:boolean}
const titles={notes:'资料摘录',summary:'结构化摘要',report:'研究报告'}
const emit=defineEmits<{exit:[]}>()
const libs=ref<{id:string;name:string}[]>([]), kb=ref(''), topic=ref(''), level=ref<Level>('notes')
const cap=ref<Capability>(), records=ref<Entry[]>([]), signature=ref(''), detail=ref<View>()
const busy=ref(''), error=ref(''), notice=ref(''), dialog=ref<'approve'|'export'|''>('')
const checked=ref<boolean[]>([]), agreement=ref(false)
const entry=computed(()=>detail.value?.record)
const ready=computed(()=>entry.value?.evidence.every((_,i)=>checked.value[i])
  &&(entry.value?.level!=='report'||agreement.value))
const documents=computed(()=>new Set(entry.value?.evidence.map(r=>r.doc)).size)
const date=(s:string)=>new Date(s).toLocaleString()
function api<T>(action:string,args:object={}) {
  return invoke<T>('library',{action,args:{kb:kb.value,...args}})
}
async function work(label:string,fn:()=>Promise<void>) {
  if(busy.value) return
  busy.value=label
  error.value=notice.value=''
  try {await fn()} catch(e) {error.value=String(e)}
  finally {busy.value=''}
}
async function status(check=false) {
  cap.value=undefined
  level.value='notes'
  cap.value=await api<Capability>(check?'researchCheck':'researchStatus')
}
async function show(id:string) {
  checked.value=[]
  agreement.value=false
  detail.value=undefined
  detail.value=await api<View>('researchDetail',{id})
}
async function refresh(id?:string) {
  const list=await api<{records:Entry[];signature:string}>('researchList')
  records.value=list.records
  signature.value=list.signature
  if(id) await show(id)
}
async function load() {
  records.value=[]
  topic.value=''
  detail.value=undefined
  cap.value=undefined
  level.value='notes'
  if(!kb.value) return
  await refresh()
  await status()
}
async function create() {
  const saved=await api<{id:string;level:Level}>('researchCreate',{topic:topic.value.trim(),level:level.value})
  await refresh(saved.id)
  if(saved.level!==level.value) await status()
}
async function confirm() {
  const action=dialog.value
  dialog.value=''
  const row=entry.value!
  if(action==='approve') {
    if(!ready.value) return
    await api('researchApprove',{id:row.id,confirmed:true,agreement:agreement.value,
      reviews:row.evidence.map(r=>r.hash)})
    await refresh(row.id)
    notice.value='审核已保存，可以导出。'
  } else if(action==='export') {
    const data=await api<{filename:string}>('researchExport',{id:row.id,confirmed:true})
    notice.value='已保存到工作区 exports 文件夹　'+data.filename
  }
}
onMounted(()=>work('读取资料',async()=>{
  libs.value=(await api<{libraries:{id:string;name:string}[]}>('evalLibraries')).libraries
  kb.value=libs.value[0]?.id||''
  await load()
}))
</script>

<template>
  <div class="research">
    <div class="shelf">
      <ElButton plain :disabled="!!busy" @click="work('关闭',async()=>{await api('close');emit('exit')})">← 返回工作区</ElButton>
      <h1>研究资料</h1>
      <label>知识库
        <select v-model="kb" :disabled="!!busy" @change="work('切换知识库',load)">
          <option v-for="lib in libs" :key="lib.id" :value="lib.id">{{ lib.name }}</option>
        </select>
      </label>
      <div class="heading">历史记录 <span>{{ records.length }}</span></div>
      <button v-for="r in records" :key="r.id" class="record" :class="{chosen:r.id===entry?.id}"
        :disabled="!!busy" @click="work('打开记录',()=>show(r.id))">
        {{ r.topic }}
        <span>{{ titles[r.level] }} · {{ r.signature!==signature?'旧语料':r.approved?'已审核':'待审核' }}</span>
        <span>{{ date(r.created) }}</span>
      </button>
      <p v-if="!records.length">整理后会在这里保留每次记录。</p>
    </div>
    <div class="desk">
      <div class="feedback" aria-live="polite" v-if="error||notice||busy">
        <div v-if="error" role="alert">{{ error }}</div>
        <div v-else>{{ busy?busy+'…':notice }}</div>
      </div>
      <div v-if="!kb" class="sheet">请先创建知识库并导入研究资料。</div>
      <template v-else>
        <form class="sheet" @submit.prevent="work('检索并整理',create)">
          <div class="heading">
            <strong>新建研究记录</strong>
            <ElButton :disabled="!!busy" @click="work('检查本机 Qwen',()=>status(true))">检查本机模型</ElButton>
          </div>
          <p v-if="cap">{{ cap.reason }}</p>
          <p v-if="cap?.model">Qwen · {{ cap.model.slice(0,12) }}　当前可用至{{ titles[cap.level] }}</p>
          <label>研究主题
            <input v-model="topic" :disabled="!!busy" maxlength="300" required placeholder="输入问题或关键词，例如 乙站降雨量">
          </label>
          <div class="actions">
            <select aria-label="整理方式" v-model="level" :disabled="!!busy">
              <option value="notes">资料摘录 · 无需模型</option>
              <option value="summary" :disabled="!cap||cap.level==='notes'">结构化摘要</option>
              <option value="report" :disabled="cap?.level!=='report'">研究报告</option>
            </select>
            <ElButton type="primary" native-type="submit" :disabled="!!busy||!topic.trim()">整理并保存</ElButton>
          </div>
          <p>只从所选知识库取证。依据不足时会降级或停止，已有记录不会被覆盖。</p>
        </form>
        <div v-if="!entry" class="sheet guide">
          <h2>如何开放报告？</h2>
          <p>先检查本机模型，确认它能选出正确证据。再到「评估实验」完成同库 BM25、K=5、Qwen 重排实验，至少审核五道来源题和一道无答案题。</p>
          <p>通过初筛后，只有至少两份文档中出现相同的完整主题原句，才会生成报告草稿。导出前仍需逐条核查原文和上下文。</p>
        </div>
        <article v-else class="sheet">
          <div class="heading">
            <strong>{{ titles[entry.level] }} · {{ documents }} 份文档</strong>
            <span class="tag">{{ detail?.stale?'来源待复核':entry.approved?'已审核':'待审核' }}</span>
          </div>
          <h2>{{ entry.topic }}</h2>
          <p>{{ date(entry.created) }} · BM25 前 5 个候选块</p>
          <p class="warning" v-if="detail?.stale">语料或处理规则已变化。请重新整理，旧记录仅供查阅。</p>
          <p class="warning" v-if="entry.reason">{{ entry.reason }}</p>
          <details><summary>记录与处理依据</summary>
            <p>编号　{{ entry.id }}<br>语料　{{ entry.signature }}</p>
            <p v-if="entry.model">模型摘要　{{ entry.model }}</p>
            <p v-if="entry.experiment">评估编号　{{ entry.experiment }}</p>
            <p v-if="entry.approved">审核时间　{{ date(entry.approved) }}</p>
          </details>
          <template v-if="detail?.claims.length">
            <h2>{{ entry.level==='report'?'多文档共同陈述':'主题要点 · 原句摘录' }}</h2>
            <div class="point" v-for="(claim,i) in detail.claims" :key="i">
              <strong>[{{ claim.refs.join('][') }}]</strong> {{ claim.text }}
            </div>
          </template>
          <h2>原文依据</h2>
          <div class="source" v-for="(r,i) in entry.evidence" :key="i">
            <strong>[{{ i+1 }}] {{ r.title }}</strong>
            <p>版本 {{ r.rev }} · 第 {{ r.page }} 页 · 字符 [{{ r.start }}, {{ r.end }}) {{ r.clipped?' · 仅展示片段前 320 字':'' }}</p>
            <blockquote>{{ r.quote }}</blockquote>
            <details><summary>来源校验信息</summary><p>原件　{{ r.digest }}<br>摘录　{{ r.hash }}</p></details>
            <label v-if="!detail?.stale&&!entry.approved"><input type="checkbox" v-model="checked[i]" :disabled="!!busy"> 已核对原文、数字、单位和上下文</label>
          </div>
          <p>相同表述不保证来源独立。请排查引用重叠、相反语境和冲突数据，发现问题时不要确认。</p>
          <template v-if="!detail?.stale">
            <template v-if="!entry.approved">
              <label v-if="entry.level==='report'"><input type="checkbox" v-model="agreement" :disabled="!!busy"> 已跨文档核对共同陈述，语义一致且未发现矛盾</label>
              <ElButton type="primary" :disabled="!!busy||!ready" @click="dialog='approve'">确认审核</ElButton>
            </template>
            <ElButton v-else type="primary" :disabled="!!busy" @click="dialog='export'">导出文本</ElButton>
          </template>
        </article>
      </template>
    </div>
    <ElDialog :model-value="!!dialog" :title="dialog==='approve'?'确认审核记录':'导出到本地'" width="440px" @close="dialog=''">
      <strong>{{ entry?.topic }}</strong>
      <p>{{ dialog==='approve'?'确认所有摘录均已核对？审核后保留该版本，修改需重新整理。':'将完整原文摘录和来源信息写入工作区 exports 下的明文 TXT 文件。请妥善保管。' }}</p>
      <template #footer>
        <ElButton @click="dialog=''">取消</ElButton>
        <ElButton type="primary" @click="work('重新校验来源',confirm)">确认</ElButton>
      </template>
    </ElDialog>
  </div>
</template>

<style scoped>
.research{height:100vh;display:grid;grid-template-columns:244px 1fr;background:#f1f5f2;overflow-wrap:anywhere}
.shelf,.desk{overflow:auto;padding:22px}
.shelf{background:#103e3c;color:#fff}
.shelf p,.shelf label{color:#cde2da}
h1{font-size:23px;margin:20px 0}
h2{font-size:18px;margin:22px 0 8px}
label{display:block;margin:14px 0;font-size:14px}
select,input:not([type]){display:block;width:100%;margin-top:6px;padding:9px;color:#193c37;background:white;border:1px solid #bdd0c9;border-radius:5px;font:inherit}
input[type=checkbox]{accent-color:#126b5b}
.sheet,.feedback{padding:20px;background:white;border:1px solid #dae5e0;border-radius:9px;margin-bottom:16px}
.feedback{position:sticky;top:0;z-index:2;color:#126b5b;padding:12px;box-shadow:0 3px 10px #163e3510}
.heading,.actions{display:flex;align-items:center;justify-content:space-between;gap:12px}
.actions select{width:auto;flex:1;margin:0}
.shelf .heading{margin:24px 0 10px}
.record{width:100%;font:inherit;border:0;background:none;color:inherit;text-align:left;padding:12px;border-radius:5px;cursor:pointer;overflow-wrap:anywhere}
.record:hover,.chosen{background:#225b53}
.record span{display:block;font-size:12px;color:#b7dbd0;margin-top:5px}
.tag{background:#def1e9;color:#175e52;border-radius:12px;padding:4px 10px;font-size:13px}
.warning{color:#914c14;background:#fff5e7;padding:10px}
details{margin:12px 0;font-size:13px;color:#506c66}
summary{cursor:pointer}
.source{padding:16px 0;border-top:1px solid #e1eae5}
blockquote,.point{margin:12px 0;padding:12px 16px;white-space:pre-wrap;line-height:1.75;background:#f5f8f6;border-left:3px solid #80b6a7}
.point{background:#eaf5ef}
</style>
