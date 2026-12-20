"""Exercise the production Vue bundle in a disposable Edge profile with a synthetic Tauri bridge."""
import os
from pathlib import Path
import subprocess
import tempfile

DIST = Path(__file__).resolve().parents[2]/"apps/desktop/dist/assets"
EDGE = Path(os.environ["ProgramFiles(x86)"])/"Microsoft/Edge/Application/msedge.exe"
BRIDGE = """
let saved=false, healthy=true, valid=true, postgres=true, calls=0, probes=0, failure=false;
const edu=saved==='edu'
const active=new Set()
let locationOpened=''
if(edu){saved=true;postgres=false}
window.__TAURI_INTERNALS__={invoke:async(cmd,p)=>{
  if(cmd==='open_location'){locationOpened=p.target;return}
  if(cmd==='library'&&p.action==='resources')return {memory:4096}
  if(cmd==='library'&&p.action==='serviceStatus')return {
    memory:4096,docker:edu,edu,services:Object.fromEntries(['postgres','milvus','attu'].map(key=>
      [key,{status:active.has(key)?'running':'exited',restart:'no',storage:'',health:'',exitCode:key==='milvus'?134:0}]))
  }
  if(cmd==='library'&&p.action==='serviceControl'){
    const {service,start,confirmed}=p.args
    if(start)active.add(service)
    else if(confirmed)active.delete(service)
    else throw Error('no confirmation')
    postgres=active.has('postgres')
    return {running:start}
  }
  if(cmd==='settings') return {configured:saved,valid,path:'D:/Temporary'};
  if(cmd==='save') {saved=true;return}
  if(cmd==='probe') {
    probes++;
    if(failure) throw Error('probe failed');
    return {memory:healthy?4096:1024,heavyAllowed:healthy,postgres,qwen:false,ollama:false,edu,docker:edu};
  }
  if(cmd==='library'&&p.action==='startDatabase'&&edu){postgres=true;return {}}
  if(cmd==='library'&&p.action==='agentList') return {libraries:[
    {id:'abc',name:'原库',documents:1,demo:false},
    {id:'def',name:'随机测试库',documents:50,demo:true}
  ],kinds:[]};
  if(cmd==='library'&&p.action==='list') return {libraries:[{id:'abc',name:'原库'},{id:'def',name:'随机测试库',demo:true}],files:[]};
  if(cmd==='library'&&['evalLibraries','listNames'].includes(p.action)) return {libraries:[]};
  if(cmd==='library'&&p.action==='simList') return {rows:[],total:0,page:1};
  if(cmd==='library'&&['close','simClose'].includes(p.action)) return {};
  if(cmd==='library'&&p.action==='agentClose') return {};
  if(cmd==='library'&&p.action==='indexState') return {total:1,indexed:1,stale:false,
    ...(p.args.verify?{actual:1,present:true}:{})};
  if(cmd==='library'&&p.action==='agentRun'){
    const args=p.args;
    if(args.retrieval!==(calls===13?'hybrid':'bm25')) throw Error('wrong ranking');
    if(args.kb!==(args.query.includes('GEO001')?'def':'abc')||args.mode!=='search'||!args.query) throw Error('wrong tool');
    calls++;
    return {reason:'done',steps:[{tool:'search',rows:[
      {title:'资料甲',rev:1,page:3,start:1,end:5,text:'命中'+args.query}
    ]}]}
  }
  throw Error(cmd)
}}
"""
TEST = """
window.addEventListener('load',async()=>{
 const tick=()=>new Promise(res=>setTimeout(res,60))
 const ok=(value,msg)=>{if(!value)throw Error(msg)}
 const button=name=>Array.from(document.querySelectorAll('button')).find(x=>x.offsetWidth&&x.textContent.trim().endsWith(name))
 const click=async name=>{const btn=button(name);ok(btn&&!btn.disabled,name);btn.click();await tick()}
 try {
   await tick()
   if(saved) {
     if(edu){
       ok(!postgres && !button('完成') && button('启动 PostgreSQL'),'unexpected auto-start')
       await click('服务与存储')
       await click('刷新状态')
       ok(!active.size,'implicit start')
       ok(document.body.innerText.includes('退出码 134'),'nonzero exit')
       await click('启动 PostgreSQL 和 Milvus')
       ok(active.size===2 && !active.has('attu'),'pair')
       await click('启动 Attu')
       await click('打开 Attu')
       ok(locationOpened==='attu','attu')
       await click('停止 Attu')
       await click('取消')
       ok(active.has('attu'),'cancel')
       await click('停止 Attu')
       await click('确认停止')
       ok(!active.has('attu'),'stop')
       await click('备份')
       ok(locationOpened==='backups','folder')
       await click('返回设置')
       await click('完成')
     }
     ok(document.querySelector('.agent') && button('打开知识库') && !button('完成'),'existing workspace')
     document.body.textContent='GEORAG_UI_OK'
     return
   }
   ok(!button('完成'),'early finish')
   await click('下一步')
   ok(!button('完成'),'directory step')
   await click('确认并初始化')
   ok(probes===2,'missing recheck')
   ok(!button('打开知识库')&&!button('模拟案例')&&!button('评估实验')&&!button('研究资料'),'modules on setup')
   ok(button('完成').getBoundingClientRect().bottom<=innerHeight,'hidden finish')
   healthy=false; await click('重新检查');ok(button('完成').disabled,'low memory')
   healthy=true;valid=false;await click('重新检查');ok(button('完成').disabled,'invalid path')
   valid=true;postgres=false;await click('重新检查');ok(button('完成').disabled,'postgres missing')
   postgres=true;failure=true;await click('重新检查');ok(button('完成').disabled,'failed probe')
   failure=false;await click('重新检查');await click('完成')
   ok(document.querySelector('h1').textContent.includes('对话检索'),'route')
   const input=document.querySelector('.composeBox textarea')
   ok(input===document.activeElement,'autofocus')
   const enter=opts=>input.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true,...opts}))
   for(let n=1;n<=13;n++){
     input.value='问题'+n
     input.dispatchEvent(new Event('input',{bubbles:true}))
     await tick()
     if(n===1){
       enter({isComposing:true});enter({shiftKey:true});await tick()
       ok(!calls,'IME or shift submitted')
       await click('发送')
     }else{enter({}); await tick()}
     ok(calls===n && document.body.innerText.includes('命中问题'+n),'turn '+n)
   }
   ok(document.querySelectorAll('.turn').length===12,'turn limit')
   ok(document.body.innerText.includes('第 3 页'),'citation')
   for(const module of ['打开知识库','模拟案例','评估实验','研究资料','服务与存储']){
     await click(module)
     if(module==='打开知识库'){
       await click('检索与问答')
       document.querySelector('.index summary').click();await tick()
       await click('核对向量条数')
       ok(document.body.innerText.includes('条数一致'),'audit')
     }
     await click('返回工作区')
     ok(button('发送') && document.querySelectorAll('.turn').length===12,'return '+module)
   }
   await click('试查 GEO001')
   const ranking=document.querySelector('option[value="hybrid"]').parentElement
   ranking.value='hybrid';ranking.dispatchEvent(new Event('change',{bubbles:true}));await tick()
   ok(document.body.innerText.includes('50 份资料'),'document count')
   await click('发送')
   ok(calls===14 && document.body.innerText.includes('命中GEO001'),'demo')
   await click('清空对话')
   ok(!document.querySelector('.turn'),'clear')
   await click('环境设置');ok(button('完成'),'return')
   document.body.textContent='GEORAG_UI_OK'
 }catch(e){document.body.textContent='GEORAG_UI_ERROR '+e.message}
})
"""


def smoke(saved):
    js, = DIST.glob("index-*.js")
    css, = DIST.glob("index-*.css")
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        page = root/"smoke.html"
        page.write_text('<!DOCTYPE html><meta charset="utf-8"><style>'+css.read_text("utf8")+
                        '</style><div id="app"></div><script>'+BRIDGE.replace("saved=false", "saved="+saved)+TEST+
                        '</script><script type="module">'+js.read_text("utf8").replace("</script", "<\\/script")+
                        "</script>", encoding="utf8")
        result = subprocess.run([EDGE, "--headless", "--disable-gpu", "--disable-background-networking",
                                 "--disable-sync", "--no-first-run", "--disable-component-update",
                                 "--host-resolver-rules=MAP * ~NOTFOUND", "--user-data-dir="+str(root/"profile"),
                                 "--window-size=850,650", "--virtual-time-budget=6500", "--dump-dom", page.as_uri()],
                                creationflags=subprocess.CREATE_NO_WINDOW,
                                capture_output=True, timeout=60, check=True)
        body = result.stdout.decode("utf8", "replace").split("<body>")[-1]
        if not body.startswith("GEORAG_UI_OK"):
            raise RuntimeError(body[:350])
        print("GEORAG_UI_OK saved="+saved)


if __name__ == "__main__":
    for state in ("false","true","'edu'"):
        smoke(state)
