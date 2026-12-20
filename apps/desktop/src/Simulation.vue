<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { invoke } from '@tauri-apps/api/core'
import { ElButton, ElDialog } from 'element-plus'
import 'element-plus/theme-chalk/el-dialog.css'
import 'element-plus/theme-chalk/el-overlay.css'
import 'element-plus/theme-chalk/el-icon.css'

interface Case {
  id:string; kind:string; title:string; setting:string; observations:string; question:string
  lon:number; lat:number; bounds:number[]; seed:number; model:string; digest:string
  note?:string; created?:string; archived?:boolean
}
interface Reply { rows?:Case[]; draft?:Case; total:number; page:number; filename?:string }
const emit=defineEmits<{exit:[]}>()
const kinds=['滑坡','崩塌','泥石流','地面塌陷','地面沉降','地裂缝']
const kind=ref('滑坡'), filter=ref(''), seed=ref<number|string>('')
const bounds=ref([100,25,105,30])
const busy=ref(''), error=ref(''), notice=ref(''), dialog=ref(''), note=ref('')
const records=ref<Case[]>([]), selected=ref<Case>(), draft=ref<Case>()
const total=ref(0), page=ref(1), archived=ref(false)
const item=computed(()=>draft.value || selected.value)
const pages=computed(()=>Math.max(1,Math.ceil(total.value/20)))
function select(row?:Case) {
  selected.value=row
  note.value=row?.note||''
}
async function run(action:string, data:Record<string,unknown>={}) {
  if (busy.value) return
  busy.value=action
  error.value=notice.value=''
  try {
    const reply=await invoke<Reply>('library',{action:'sim'+action,args:{
      filter:filter.value,showArchived:archived.value,page:page.value,...data
    }})
    if (action==='Close') {emit('exit');return}
    if (action==='Save') {
      filter.value='';archived.value=false;draft.value=undefined
      notice.value='已保存到模拟案例库'
    }
    if (action==='Discard') draft.value=undefined
    if (reply.rows) {
      records.value=reply.rows
      total.value=reply.total
      page.value=reply.page
      const id=action==='Save'?data.id:selected.value?.id
      select(reply.rows.find(row=>row.id===id)||reply.rows[0])
    }
    if (reply.draft) draft.value=reply.draft
    if (reply.filename) notice.value='已导出至数据目录的 exports 文件夹 · '+reply.filename
    if (action==='Note') notice.value='教学备注已保存'
    dialog.value=''
  } catch(e) {error.value=String(e)}
  finally {busy.value=''}
}
function list(n=1){ select();run('List',{page:n}) }
function open(title:string){error.value=notice.value='';dialog.value=title}
function confirm(){
  const id=item.value?.id
  if (dialog.value==='生成模拟案例') {
    run('Preview',{kind:kind.value,bounds:bounds.value,seed:seed.value===''?null:seed.value})
  } else if (dialog.value==='保存模拟案例') run('Save',{id,filter:'',showArchived:false,page:1})
  else if (dialog.value==='教学备注') run('Note',{id,note:note.value})
  else if (dialog.value==='导出模拟案例') run('Export',{id})
  else run('Archive',{id,archived:!archived.value})
}
onMounted(()=>list())
</script>

<template>
  <div class="cases">
    <header>
      <button :disabled="!!busy" @click="run('Close')">‹　返回工作区</button>
      <h1>地质灾害模拟案例</h1>
      <ElButton type="primary" :disabled="!!busy||!!draft" @click="open('生成模拟案例')">＋ 生成模拟案例</ElButton>
    </header>
    <div class="warning">模拟数据　·　坐标由程序生成　·　仅供教学，不代表真实事件或风险判断</div>
    <div class="workspace">
      <nav>
        <fieldset :disabled="!!busy||!!draft">
          <div class="switch">
            <button v-for="flag in [false,true]" :key="String(flag)" :class="{on:flag===archived}"
              @click="archived=flag;list()">{{ flag?'已归档':'案例库' }}</button>
          </div>
          <select v-model="filter" aria-label="按灾种筛选" @change="list()">
            <option value="">全部灾种</option><option v-for="k in kinds" :key="k">{{ k }}</option>
          </select>
          <p>共 {{ total }} 条模拟记录</p>
          <div class="rows">
            <button v-for="r in records" :key="r.id" :class="{on:r.id===selected?.id}" @click="select(r)">
              <span>{{ r.kind }}　{{ r.created?.slice(0,10) }}</span>{{ r.title }}
            </button>
          </div>
          <div class="pager">
            <button :disabled="page===1" @click="list(page-1)">上一页</button>
            {{ page }} / {{ pages }}
            <button :disabled="page>=pages" @click="list(page+1)">下一页</button>
          </div>
        </fieldset>
      </nav>
      <article aria-live="polite">
        <p v-if="busy">正在处理，请稍候…</p>
        <p v-if="error&&!dialog" role="alert">{{ error }} <button @click="list()">刷新</button></p>
        <p v-if="notice" class="notice">{{ notice }}</p>
        <template v-if="item">
          <div class="label">{{ draft?'预览 · 尚未保存':'模拟案例' }}　/　{{ item.kind }}</div>
          <h2>{{ item.title }}</h2>
          <div class="coordinates">
            <div>模拟经度<strong>{{ Number(item.lon).toFixed(6) }}°</strong></div>
            <div>模拟纬度<strong>{{ Number(item.lat).toFixed(6) }}°</strong></div>
          </div>
          <h3>地质背景</h3><p>{{ item.setting }}</p>
          <h3>观测现象</h3><p>{{ item.observations }}</p>
          <h3>课堂讨论</h3><p>{{ item.question }}</p>
          <template v-if="item.note"><h3>教学备注</h3><p>{{ item.note }}</p></template>
          <details><summary>生成记录</summary><p>经度 {{ item.bounds[0] }} 至 {{ item.bounds[2] }}，纬度 {{ item.bounds[1] }} 至 {{ item.bounds[3] }}<br>
            坐标种子 {{ item.seed }}　·　{{ item.model }}<br>模型摘要 {{ item.digest }}</p></details>
          <div class="actions" v-if="draft">
            <ElButton :disabled="!!busy" @click="run('Discard')">放弃预览</ElButton>
            <ElButton :disabled="!!busy" type="primary" @click="open('保存模拟案例')">审核并保存</ElButton>
          </div>
          <div class="actions" v-else>
            <ElButton :disabled="!!busy" @click="note=item?.note||'';open('教学备注')">教学备注</ElButton>
            <ElButton :disabled="!!busy" @click="open('导出模拟案例')">导出 JSON</ElButton>
            <ElButton :disabled="!!busy" @click="open(archived?'恢复模拟案例':'归档模拟案例')">{{ archived?'恢复':'归档' }}</ElButton>
          </div>
        </template>
        <div v-else-if="!busy&&!error" class="empty">
          <h2>{{ filter||archived?'暂无符合条件的案例':'从一份虚构的观测记录开始' }}</h2>
          <p>选择灾种和坐标范围，由本地 Qwen 生成课堂练习。审核前不会写入案例库。</p>
        </div>
      </article>
    </div>
    <ElDialog :model-value="!!dialog" :title="dialog" width="500px" top="8vh"
      :close-on-click-modal="false" :show-close="!busy" :before-close="()=>{if(!busy)dialog=''}">
      <fieldset :disabled="!!busy">
        <template v-if="dialog==='生成模拟案例'">
          <label>灾种<select v-model="kind"><option v-for="k in kinds" :key="k">{{ k }}</option></select></label>
          <div class="grid">
            <label v-for="(name,i) in ['西界经度','南界纬度','东界经度','北界纬度']" :key="name">
              {{ name }}<input type="number" step="0.000001" v-model.number="bounds[i]">
            </label>
          </div>
          <label>坐标种子（可选）<input type="number" v-model.number="seed" placeholder="留空时随机生成"></label>
          <p>仅作模拟教学。坐标范围不用于推断当地地质情况。生成需要本机 Ollama 和 qwen3.5:2b。</p>
        </template>
        <label v-else-if="dialog==='教学备注'">备注仅存入模拟库<textarea v-model="note" maxlength="500" rows="4"/></label>
        <p v-else-if="dialog==='导出模拟案例'">将当前案例和教学备注导出到 exports，JSON 明文文件含模拟标记。</p>
        <p v-else>确认{{ dialog }}「{{ item?.title }}」？此操作仅影响模拟库。</p>
        <p v-if="error" role="alert">{{ error }}</p>
        <div class="actions"><ElButton :disabled="!!busy" @click="dialog=''">取消</ElButton>
          <ElButton type="primary" :loading="!!busy" @click="confirm">{{ dialog==='生成模拟案例'?'生成预览':'确认' }}</ElButton></div>
      </fieldset>
    </ElDialog>
  </div>
</template>

<style scoped>
.cases{display:flex;flex-direction:column;height:100vh}
header,.actions,.switch,.pager,.coordinates{display:flex;align-items:center;gap:12px}
header{background:#103e3c;color:white;padding:18px 28px}
h1{flex:1;font-size:21px}
button:not(.el-button){border:0;background:none;color:inherit;cursor:pointer;font:inherit;padding:8px}
button:disabled{opacity:.55;cursor:default}
.warning{background:#fcf0da;padding:11px 32px;color:#80530d;font-size:14px}
.workspace{display:grid;grid-template-columns:280px minmax(0,1fr);min-height:0;flex:1}
nav{background:#f3f7f6;padding:20px;min-height:0}
fieldset{border:0;padding:0;margin:0;min-width:0}
nav fieldset{display:flex;flex-direction:column;height:100%}
.switch button{flex:1}
.switch .on,.rows .on{background:#d5ede5;color:#0f6355;border-radius:6px}
.rows{flex:1;overflow:auto;margin:12px 0}
.rows button{width:100%;text-align:left;overflow-wrap:anywhere;margin-bottom:6px}
.rows span{display:block;color:#557973;font-size:13px;margin-bottom:5px}
.pager{font-size:13px;justify-content:space-between}
article{overflow:auto;padding:30px 7%;overflow-wrap:anywhere}
h2{font-size:24px;margin:12px 0 20px}
h3{font-size:15px;margin:20px 0 0}
article p{color:#3d5955;white-space:pre-wrap}
.label,.notice,summary{color:#126b5b;font-weight:600}
.coordinates{padding:14px 20px;background:#f1f7f5;font-size:13px}
.coordinates div{flex:1}
.coordinates strong{display:block;font-size:19px;margin-top:4px}
details{margin-top:22px;font-size:13px}
summary{cursor:pointer}
.actions{margin-top:22px;justify-content:flex-end}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:0 16px}
label{display:block;margin-top:10px}
input,select,textarea{margin-top:7px;padding:9px;width:100%;border:1px solid #bed1c9;background:white;color:#173734;border-radius:6px;font:inherit}
.empty{max-width:430px;margin:15vh auto;text-align:center}
[role=alert]{color:#a62e23}
</style>
