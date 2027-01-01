<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'
import 'element-plus/theme-chalk/el-dialog.css'
import 'element-plus/theme-chalk/el-overlay.css'
import 'element-plus/theme-chalk/el-icon.css'
import { invoke } from '@tauri-apps/api/core'
import Retrieval from './Retrieval.vue'

interface KB { id:string; name:string; note:string; deleted:boolean; demo:boolean }
interface Options { size:number; overlap:number; parent:number }
interface Doc { kb:string; doc:string; active:string; title:string; rev:number; count:number; stamp:string; deleted:boolean; options:Options }
interface Version { id:string; rev:number; title:string; digest:string; stamp:string }
interface Preview { key:string; title:string; duplicate:boolean; count:number; digest:string
  sample:{ page:number; start:number; stop:number; text:string; parentStart:number|null; parentEnd:number|null }[] }
interface Reply extends Partial<Preview> {
  cancelled?:boolean; current?:string; libraries?:KB[]; files?:Doc[]; history?:Version[]; filename?:string
}
const props = defineProps<{selected:string}>()
const emit = defineEmits<{exit:[id:string]}>()
const all = ref<KB[]>([]), docs = ref<Doc[]>([]), current = ref(props.selected)
const busy = ref(false), ready = ref(false), trash = ref(false)
const searching = ref(false)
const modal = ref(''), failure = ref(''), notice = ref(''), term = ref('')
const name = ref(''), note = ref(''), target = ref('')
const file = ref<Doc>(), history = ref<Version[]>([]), preview = ref<Preview>()
const opts = ref<Options>({size:512, overlap:64, parent:0})
const confirmed = ref(''), question = ref('')
let accept:()=>void = () => {}
const active = computed(() => all.value.filter(k=>!k.deleted))
const kb = computed(() => active.value.find(k=>k.id===current.value))
const removed = computed(() => all.value.filter(k=>k.deleted))
const recycled = computed(() => docs.value.filter(d=>d.deleted && active.value.some(k=>k.id===d.kb)))
const visible = computed(() => docs.value.filter(d=>!d.deleted && d.kb===current.value &&
  d.title.toLowerCase().includes(term.value.trim().toLowerCase())))
const destinations = computed(() => active.value.filter(k=>!k.demo&&!docs.value.some(d=>d.kb===k.id && d.doc===file.value?.doc)))
const dirty = computed(() => confirmed.value!==JSON.stringify(opts.value))

async function send(action:string, args:Record<string,unknown>={}, done?:(r:Reply)=>void) {
  if (busy.value) return
  busy.value=true
  failure.value=notice.value=''
  try {
    const r = await invoke<Reply>('library',{action,args:{kb:current.value,...args}})
    if (r.cancelled) return
    if (r.libraries && r.files) {
      ready.value=true
      all.value=r.libraries
      docs.value=r.files
      const id=r.current || current.value
      current.value=active.value.some(k=>k.id===id)?id:active.value[0]?.id||''
      modal.value=''
      term.value=''
    }
    done?.(r)
  } catch(e){ failure.value=String(e) }
  finally { busy.value=false }
}
function select(id:string) {
  searching.value=false
  current.value=id; trash.value=false; term.value=failure.value=notice.value=''
}
function edit(create:boolean) {
  name.value=create?'':kb.value!.name
  note.value=create?'':kb.value!.note
  modal.value=create?'新建知识库':'编辑知识库'
}
function ask(text:string, task:()=>void) {
  question.value=text
  accept=task
  modal.value='确认操作'
}
function toggle(item:KB|Doc) {
  const isFile='doc' in item
  const label=isFile?item.title:item.name
  ask((item.deleted?'恢复':'移入回收站')+'「'+label+'」？其他知识库中的资料不受影响。',()=>
    send(isFile?'trashFile':'trashLibrary',isFile?
      {kb:item.kb,doc:item.doc,deleted:!item.deleted}:{kb:item.id,deleted:!item.deleted}))
}
function openFile(d:Doc, mode:string) {
  file.value=d
  if(mode==='关联到其他库'){
    target.value=destinations.value[0]?.id||''
    modal.value=mode
  } else {
    send('history',{doc:d.doc},r=>{history.value=r.history!;modal.value=mode})
  }
}
function importDoc(d?:Doc) {
  file.value=d
  opts.value=d?{...d.options}:{size:512,overlap:64,parent:0}
  send('preview',{doc:d?.doc,options:opts.value},show)
}
function show(r:Reply) {
  preview.value=r as Preview
  confirmed.value=JSON.stringify(opts.value)
  modal.value='切片预览'
}
function closeModal() {
  if (busy.value) return
  if (modal.value==='切片预览') {preview.value=undefined;send('cancel')}
  modal.value=failure.value=''
}
function leave() {
  send('close',{},()=>emit('exit',current.value))
}
onMounted(()=>send('list'))
</script>

<template>
  <div class="desk" :aria-busy="busy">
    <nav>
      <div class="brand">GeoRAG</div>
      <button class="new" :disabled="busy||!ready" @click="edit(true)">＋　新建知识库</button>
      <div class="navlist">
        <button v-for="k in active" :key="k.id" :class="{chosen:current===k.id&&!trash}" :disabled="busy" @click="select(k.id)">
          {{ k.name }}
        </button>
      </div>
      <button :class="{chosen:trash}" :disabled="busy||!ready" @click="searching=false;trash=true;notice=failure=''">回收站　{{ removed.length+recycled.length }}</button>
      <button :disabled="busy||!ready" @click="searching=false;modal='备份与恢复'">备份与恢复</button>
      <button :disabled="busy" @click="leave">‹　返回工作区</button>
    </nav>
    <Retrieval v-if="searching && kb" :key="kb.id" :kb="kb" :files="docs.filter(d=>d.kb===current&&!d.deleted)"
      @busy="busy=$event" @close="searching=false"/>
    <article v-else>
      <div class="line">
        <h1>{{ trash?'回收站':kb?.name||'知识库' }}</h1>
        <template v-if="!trash&&kb">
          <ElButton v-if="!kb.demo" :disabled="busy" @click="edit(false)">编辑</ElButton>
          <ElButton :disabled="busy" @click="toggle(kb)">删除</ElButton>
          <ElButton v-if="!kb.demo" type="primary" :disabled="busy" @click="importDoc()">＋ 导入文档</ElButton>
          <ElButton type="primary" :disabled="busy" @click="searching=true">检索与问答</ElButton>
        </template>
      </div>
      <p v-if="!trash&&kb?.note" class="note">{{ kb.note }}</p>
      <p v-if="busy" role="status">正在处理，请稍候…</p>
      <p v-if="notice">{{ notice }}</p>
      <p v-if="failure&&!modal" role="alert">{{ failure }}</p>
      <ElButton v-if="!ready&&!busy" @click="send('list')">重新连接</ElButton>
      <template v-if="ready && trash">
        <p>移入回收站的资料会保留原件与历史版本。恢复知识库后可查看其文档。</p>
        <div v-for="k in removed" :key="k.id" class="line entry">
          <strong>知识库　{{ k.name }}</strong><ElButton :disabled="busy" @click="toggle(k)">恢复</ElButton>
        </div>
        <div v-for="d in recycled" :key="d.kb+d.doc" class="line entry">
          <strong>{{ all.find(k=>k.id===d.kb)?.name }}　/　{{ d.title }}</strong>
          <ElButton :disabled="busy" @click="toggle(d)">恢复</ElButton>
        </div>
        <div v-if="!removed.length&&!recycled.length" class="empty">回收站为空</div>
      </template>
      <template v-else-if="ready&&kb">
        <div class="line filter"><strong>文档　{{ visible.length }}</strong><input v-model="term" type="search" placeholder="按文件名筛选" aria-label="按文件名筛选"></div>
        <div v-for="d in visible" :key="d.doc" class="entry">
          <strong>{{ d.title }}</strong>
          <p>版本 {{ d.rev }}　 ·　{{ d.count }} 个切片　 ·　{{ d.options.parent?'父子块':'普通切片' }}　 ·　{{ d.stamp }}</p>
          <div class="links">
            <button :disabled="busy" @click="openFile(d,'历史版本')">历史版本</button>
            <button v-if="!kb.demo" :disabled="busy" @click="importDoc(d)">上传新版本</button>
            <button v-if="!kb.demo" :disabled="busy" @click="openFile(d,'关联到其他库')">关联到其他库</button>
            <button :disabled="busy" @click="toggle(d)">移入回收站</button>
          </div>
        </div>
        <div v-if="!visible.length" class="empty">{{ term?'没有匹配的文件':'从右上角导入 PDF、DOCX、TXT 或 Markdown，每次一份。' }}</div>
      </template>
      <div v-else-if="ready" class="empty">
        <h2>按研究主题整理资料</h2>
        <p>同一份原件可以关联多个知识库，各自选择使用的版本。</p>
        <ElButton type="primary" :disabled="busy" @click="edit(true)">新建第一个知识库</ElButton>
      </div>
    </article>
    <ElDialog :model-value="!!modal" :title="modal" width="min(640px,88vw)" top="6vh"
      :show-close="!busy" :close-on-click-modal="false" :before-close="closeModal" destroy-on-close>
      <div class="dialogbody">
        <template v-if="modal==='新建知识库'||modal==='编辑知识库'">
          <label>知识库名称<input v-model="name" maxlength="80" placeholder="例如：山区滑坡调查"></label>
          <label>说明<textarea v-model="note" rows="3" maxlength="500"></textarea></label>
          <ElButton type="primary" :disabled="busy||!name.trim()" @click="send(modal==='新建知识库'?'create':'edit',{name,note},()=>trash=false)">保存</ElButton>
        </template>
        <template v-if="modal==='切片预览'&&preview">
          <strong>{{ preview.title }}</strong>
          <p v-if="preview.duplicate">已找到相同原件，确认后将复用已有文档。</p>
          <p v-else-if="file">将为「{{ file.title }}」创建新版本，仅切换当前库。</p>
          <div class="params">
            <label>切片模式<select :value="opts.parent?'tree':'flat'" @change="opts.parent=opts.parent?0:Math.max(1024,opts.size*2)"><option value="flat">普通切片</option><option value="tree">父子块</option></select></label>
            <label>块长（字）<input v-model.number="opts.size" type="number" min="64" max="2048"></label>
            <label>重叠（字）<input v-model.number="opts.overlap" type="number" min="0"></label>
            <label v-if="opts.parent">父块长度<input v-model.number="opts.parent" type="number" max="8192"></label>
          </div>
          <div class="line">
            <strong>{{ dirty?'参数已更改':preview.count+' 个切片，预览前 '+Math.min(5,preview.count)+' 个' }}</strong>
            <ElButton :disabled="busy" @click="send('resplit',{key:preview.key,options:opts},show)">更新预览</ElButton>
            <ElButton type="primary" :disabled="dirty||busy" @click="send('commit',{key:preview.key,options:opts},()=>preview=undefined)">确认导入</ElButton>
          </div>
          <div v-for="(c,i) in preview.sample" :key="i" class="sample">
            <strong>片段 {{ i+1 }}　页 {{ c.page }} · 字符 {{ c.start+1 }}–{{ c.stop }}
              <span v-if="c.parentStart!==null"> · 父块 {{ c.parentStart+1 }}–{{ c.parentEnd }}</span></strong>
            <p>{{ c.text }}</p>
          </div>
        </template>
        <template v-if="modal==='关联到其他库'">
          <label v-if="destinations.length">选择目标知识库<select v-model="target"><option v-for="k in destinations" :key="k.id" :value="k.id">{{ k.name }}</option></select></label>
          <p v-else>没有可关联的知识库，请新建知识库或检查回收站。</p>
          <ElButton type="primary" :disabled="!target||busy" @click="send('link',{doc:file?.doc,target},()=>notice='已关联至目标知识库')">确认关联</ElButton>
        </template>
        <template v-if="modal==='历史版本'">
          <div v-for="v in history" :key="v.id" class="entry">
            <div class="line"><strong>V{{ v.rev }}　{{ v.title }}</strong>
              <ElButton :disabled="busy||v.id===file?.active" @click="ask('仅将当前知识库切换到版本 '+v.rev+'？',()=>send('version',{doc:file?.doc,id:v.id}))">{{ v.id===file?.active?'当前版本':'切换版本' }}</ElButton>
            </div>
            <p>{{ v.stamp }}　SHA-256　{{ v.digest }}</p>
          </div>
        </template>
        <template v-if="modal==='确认操作'">
          <p>{{ question }}</p>
          <ElButton :disabled="busy" @click="closeModal">取消</ElButton><ElButton type="primary" :disabled="busy" @click="accept()">确认</ElButton>
        </template>
        <template v-if="modal==='备份与恢复'">
          <p>备份包括全部知识库、回收站、历史版本和原件，保存在数据目录的 backups 文件夹中。仅限本机当前 Windows 账户解密。</p>
          <p>恢复仅支持全空工作区，不覆盖已有内容。</p>
          <ElButton type="primary" :disabled="busy" @click="send('backup',{},r=>{notice='已保存备份　'+r.filename;modal=''})">创建加密备份</ElButton>
          <ElButton :disabled="busy||!!all.length" @click="ask('选择本机备份并恢复到空工作区？',()=>send('restore'))">选择备份恢复</ElButton>
        </template>
        <p v-if="failure" role="alert">{{ failure }}</p>
        <p v-if="busy">正在处理，请稍候…</p>
      </div>
    </ElDialog>
  </div>
</template>

<style scoped>
.desk{display:grid; grid-template-columns:225px minmax(0,1fr); height:100vh}
nav{background:#103e3c;color:white;display:flex;flex-direction:column;gap:7px;padding:28px 16px;min-height:0}
nav .brand{padding:0 12px 20px}
button:not(.el-button){font:inherit;cursor:pointer;background:none;border:0;color:inherit;text-align:left;padding:10px 12px;border-radius:6px}
nav button:not(.el-button){overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex-shrink:0}
nav button.new{border:1px solid #7fb8a6;color:#d0f3e8;text-align:center}
nav button.chosen,nav button:hover{background:#255b55;color:#bef2d9}
.navlist{overflow:auto;flex:1;margin:14px 0}
.navlist button{width:100%;margin-bottom:5px}
article{padding:36px 5%;overflow:auto}
.line,.links,.params{display:flex;align-items:center;gap:10px}
.line{flex-wrap:wrap}
.line h1{min-width:140px}
.line strong,h1{flex:1}
h1,strong,p,.note{overflow-wrap:anywhere}
.line .el-button{margin:0}
.filter{margin-top:32px;border-bottom:2px solid #286c60;padding-bottom:12px}
.filter input{width:220px}
.entry{padding:20px 0;border-bottom:1px solid #dde8e4}
.links{margin-top:9px;gap:20px}
.links button:not(.el-button){padding:4px 0;color:#126b5b;font-size:14px}
.links button:hover{text-decoration:underline}
.empty{text-align:center;padding:15vh 8%;color:#56736f}
.empty p,.dialogbody p{margin:10px 0 18px}
label{display:block;font-size:14px;margin-bottom:18px;flex:1}
input,textarea,select{display:block;width:100%;min-width:0;margin-top:6px;border:1px solid #bbcfc9;padding:9px 10px;border-radius:6px;color:inherit;background:white;font:inherit}
.dialogbody{max-height:70vh;overflow:auto;padding:4px 6px}
.params{margin-top:18px}
.sample{padding:14px;background:#f1f7f5;margin-top:12px;border-radius:6px}
.sample p,.note{white-space:pre-wrap}
button:disabled{opacity:.6;cursor:default}
</style>
