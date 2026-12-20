<script setup lang="ts">
import { onMounted, ref } from 'vue'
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
  libraries:{id:string;name:string}[]; kinds:string[]; steps:Step[]; reason:string; saved:boolean
}
const emit=defineEmits<{exit:[]}>()
const names={search:'知识库摘录',count:'按灾种统计',cases:'最近模拟案例'}
const reasons:Record<string,string>={done:'已完成',limit:'已达到调用上限',repeat:'已拦截重复调用',
  timeout:'已达时间预算，停止后续调用',unsupported:'没有可用的工具，请调整任务或指定工具'}
const libraries=ref<Reply['libraries']>([]), kinds=ref<string[]>([])
const kb=ref(''), kind=ref(''), mode=ref('auto'), query=ref('')
const limit=ref(3), timeout=ref(60), steps=ref<Step[]>([])
const busy=ref(false), error=ref(''), status=ref(''), task=ref('')
const editing=ref<Row>(), note=ref(''), proposal=ref<Proposal>()
async function send(action:string,args:Record<string,unknown>={}) {
  if (busy.value) return
  busy.value=true
  error.value=''
  try {
    const data=await invoke<Reply>('library',{action:'agent'+action,args})
    if(action==='Close') emit('exit')
    if(action==='List') {
      libraries.value=data.libraries
      kinds.value=data.kinds
      kb.value=data.libraries[0]?.id||''
    }
    if(action==='Run') {
      steps.value=data.steps
      status.value=reasons[data.reason]
    }
    if(action==='Propose') proposal.value=data
    if(action==='Confirm' && data.saved) {
      steps.value=[]
      status.value='备注已保存，请重新查询以查看最新记录'
    }
  } catch(e) { error.value=String(e) }
  finally {
    if(action==='Confirm') {editing.value=undefined;proposal.value=undefined}
    busy.value=false
  }
}
function run() {
  steps.value=[]
  status.value=''
  const prompt=['auto','search'].includes(mode.value)?query.value.trim():''
  const library=prompt ? libraries.value.find(x=>x.id===kb.value)?.name : ''
  task.value=[prompt,library,mode.value==='search'?'':kind.value||'全部灾种'].filter(Boolean).join(' · ')
  send('Run',{mode:mode.value,kb:kb.value,query:prompt,kind:kind.value,limit:limit.value,timeout:timeout.value})
}
function cancel() {
  if(proposal.value) send('Confirm',{token:proposal.value.token,approve:false})
  else {editing.value=undefined;error.value=''}
}
onMounted(()=>send('List'))
</script>

<template>
  <div class="agent">
    <form @submit.prevent="run">
      <ElButton plain :disabled="busy" @click="send('Close')">← 返回工作区</ElButton>
      <h1>工具助手</h1>
      <fieldset :disabled="busy">
        <label>执行方式<select v-model="mode">
          <option value="auto">本机 Qwen 自动规划</option>
          <option value="overview">先统计，再列出案例</option>
          <option v-for="(name,key) in names" :key="key" :value="key">{{ name }}</option>
        </select></label>
        <template v-if="mode==='auto'||mode==='search'">
          <label>知识库<select v-model="kb" :required="mode==='search'">
            <option value="">不使用知识库</option>
            <option v-for="lib in libraries" :key="lib.id" :value="lib.id">{{ lib.name }}</option>
          </select></label>
          <label>任务或检索词<textarea v-model="query" rows="3" required maxlength="300"
            placeholder="例如，先统计模拟案例数量，再列出案例"></textarea></label>
        </template>
        <label v-if="mode!=='search'">模拟案例筛选<select v-model="kind">
          <option value="">全部灾种</option><option v-for="k in kinds" :key="k">{{ k }}</option>
        </select></label>
        <div class="limits">
          <label>调用上限<input v-model.number="limit" type="number" min="1" max="3" required></label>
          <label>时间预算（秒）<input v-model.number="timeout" type="number" min="10" max="90" required></label>
        </div>
        <ElButton type="primary" native-type="submit" :loading="busy">执行任务</ElButton>
      </fieldset>
    </form>
    <div class="results">
      <header>执行记录 <span aria-live="polite">{{ busy?'处理中…':status }}</span></header>
      <p v-if="error && !editing" role="alert">{{ error }}</p>
      <p v-if="task">{{ task }}</p>
      <article v-if="!task">
        <h2>从本地资料开始</h2>
        <p>选择知识库并输入关键词，可查阅最多 3 条带页码的原文。筛选灾种请使用左侧下拉框。</p>
        <p>自动规划需要本机 Ollama。也可以指定工具，直接查询最近 10 条模拟案例或按灾种统计。</p>
        <p>助手只读查询。修改教学备注时，你可以先核对新旧内容，再决定是否保存。</p>
      </article>
      <article v-for="(step,i) in steps" :key="i">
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
            <ElButton link type="primary" :disabled="busy" @click="editing=row;note=row.note;error=''">修改备注</ElButton>
          </template>
        </div>
      </article>
    </div>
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
form,.results{overflow:auto;padding:24px}
form{background:#103e3c;color:white}
h1{font-size:24px;margin:20px 0}
fieldset{border:0;margin:0;padding:0;min-width:0}
label{display:block;font-size:13px;color:#d0e6dc;margin-bottom:15px}
input,select,textarea{display:block;width:100%;border:1px solid #ccdcd6;border-radius:5px;padding:8px;margin-top:6px;color:#153d35;font-family:inherit;font-size:14px}
textarea{resize:vertical}
.limits,header{display:flex;gap:14px}
.limits label{width:50%}
fieldset button{width:100%;background:#9de5c5;color:#123d36;border:0;font-weight:600;height:38px}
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
