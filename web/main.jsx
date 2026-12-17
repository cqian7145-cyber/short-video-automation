import React,{useState,useEffect,useRef} from 'react'
import {createRoot} from 'react-dom/client'
import {Clapperboard,Folder,Workflow,Images,Columns3,Film,AudioLines,Settings2,Download,Activity,X} from 'lucide-react'
import '@xyflow/react/dist/style.css'
import './style.css'
import {api,create} from './model'
import Graph from './Graph'
import {Project,Inspector,Board,Assets,Takes,Timeline,Delivery,Settings} from './Panels'

const pages={'项目':[Folder,Project],'导演台':[Workflow,Graph],'分镜':[Columns3,Board],'资产':[Images,Assets],'选片':[Film,Takes],'剪辑':[AudioLines,Timeline],'交付':[Download,Delivery],'设置':[Settings2,Settings]}
function Studio(){
 const [pid,setPid]=useState(''),[list,setList]=useState([]),[d,setDoc]=useState(null),[state,status]=useState('载入中')
 const [tab,go]=useState('导演台'),[sel,select]=useState(null),[system,setSystem]=useState(null)
 const [error,warn]=useState(''),[panel,dock]=useState(false),[ticket,setTicket]=useState(null),[busy,setBusy]=useState(false)
 const [activity,setActivity]=useState({assets:[],jobs:[],reserved:0,events:[]})
 const session=useRef({}),saving=useRef(null),timer=useRef(0),past=useRef([]),future=useRef([])
 const {jobs,assets}=activity
 const active=d?.nodes.find(n=>n.id===sel)
 const url=id=>'/api/p/'+pid+'/file/'+id
 function fail(e){warn(e?.message||String(e))}
 function apply(next,history=true){
  const s=session.current
  if(history){past.current=[...past.current.slice(-59),s.doc];future.current=[]}
  s.doc=next;s.dirty=true;setDoc(next);status('保存中')
  clearTimeout(timer.current);timer.current=setTimeout(()=>flush().catch(fail),520)
 }
 function edit(fn,history=true){const draft=structuredClone(session.current.doc);fn(draft);apply(draft,history)}
 function undo(){if(past.current.length){future.current.push(session.current.doc);apply(past.current.pop(),false)}}
 function redo(){if(future.current.length){past.current.push(session.current.doc);apply(future.current.pop(),false)}}
 async function flush(){
  if(saving.current)await saving.current
  const s=session.current
  if(!s.dirty)return
  const save=async()=>{
   while(s.dirty){
    const next=s.doc
    const {rev}=await api('p/'+s.id+'?rev='+s.rev,next,'PUT')
    s.rev=rev;s.dirty=next!==s.doc
    setList(old=>old.map(x=>x.id===s.id?{...x,title:next.title}:x))
   }
   status('已保存')
  }
  saving.current=save().catch(e=>{status('保存失败');throw e}).finally(()=>saving.current=null)
  await saving.current
 }
 async function poll(id){
  if(!id)return
  const [a,sys]=await Promise.all([api('p/'+id+'/activity'),api('system')])
  if(session.current.id===id){setActivity(prev=>JSON.stringify(prev)===JSON.stringify(a)?prev:a);setSystem(sys)}
 }
 async function switchTo(id){
  await flush()
  const row=await api('p/'+id)
  session.current=row;past.current=[];future.current=[]
  setPid(id);setDoc(row.doc);localStorage.setItem('film:last',id)
  select(row.doc.nodes.find(n=>n.type==='shot')?.id);go('导演台');status('已保存')
  dock(false);setTicket(null);setActivity({assets:[],jobs:[],reserved:0,events:[]})
  await poll(id)
 }
 async function addProject(doc){
  await flush()
  const r=await api('projects',doc)
  setList(await api('projects'));await switchTo(r.id)
 }
 useEffect(()=>{
  const err=e=>fail(e.reason||e.error||'本地服务异常')
  const leave=e=>{if(session.current.dirty){e.preventDefault();e.returnValue=true}}
  window.addEventListener('unhandledrejection',err);window.addEventListener('error',err);window.addEventListener('beforeunload',leave)
  async function boot(){
   const items=await api('projects');setList(items)
   if(!items.length)return addProject(create(undefined,undefined,true))
   await switchTo(items.find(x=>x.id===localStorage.getItem('film:last'))?.id||items[0].id)
  }
  boot().catch(fail)
  const handle=setInterval(()=>poll(session.current.id).catch(fail),2400)
  return ()=>{clearInterval(handle);window.removeEventListener('error',err);window.removeEventListener('unhandledrejection',err);window.removeEventListener('beforeunload',leave)}
 },[])
 async function plan(kind,extra={}){
  if(busy || ticket)return
  setBusy(true)
  try{
   await flush()
   const data=await api('p/'+pid+'/plan',{kind,shot:active?.type==='shot'?active.id:null,rev:session.current.rev,...extra})
   if(session.current.id!==pid)return
   if(data.ticket)setTicket(data);else dock(true)
   await poll(pid)
  }finally{setBusy(false)}
 }
 async function commit(){
  const token=ticket.ticket
  setTicket(null)
  await flush()
  await api('p/'+pid+'/confirm/'+token+'?accept=true',{})
  dock(true);await poll(pid)
 }
 async function upload(file,recovery){
  await flush()
  const fd=new FormData();fd.append('file',file)
  await api('p/'+pid+'/upload'+(recovery?'?recovery='+recovery:active?.type==='shot'?'?shot='+active.id:''),fd)
  await poll(pid)
 }
 async function cancelJob(id){
  if(!confirm('停止本地任务？已提交的 Flow 任务仍可能收费。'))return
  await api('p/'+pid+'/jobs/'+id+'/cancel',{})
  await poll(pid)
 }
 async function resolveJob(id){
  const note=prompt('确认远端任务已终止或已取回素材，并填写核对依据。关闭后可提交新任务，账本仍保留核对记录。')
  if(note===null)return
  await api('p/'+pid+'/jobs/'+id+'/resolve',{note})
  await poll(pid)
 }
 async function settleJob(id,unit){
  const entry=prompt('填写在 Flow 核对的实际'+unit+'用量。确认没有消耗时填 0。')
  if(entry===null)return
  if(!/^\d{1,7}$/.test(entry.trim()))throw Error('请输入非负整数积分')
  const note=prompt('填写账单核对依据')
  if(note===null)return
  await api('p/'+pid+'/jobs/'+id+'/settlement',{charged:Number(entry),note})
  await poll(pid)
 }
 async function checkRemote(id){
  await api('p/'+pid+'/jobs/'+id+'/check-remote',{})
  await poll(pid)
 }
 async function restoreJob(id){
  await api('p/'+pid+'/jobs/'+id+'/recover-local',{})
  await poll(pid)
 }
 const toast=error&&<div className="toast">{error}<button onClick={()=>warn('')}><X/></button></div>
 if(!d||!system)return <main>映序 · 正在打开本地项目…{toast}</main>
 const Page=pages[tab][1]
 const p={d,edit,showError:fail,list,switchTo,addProject,assets,jobs,reserved:activity.reserved,active,select,go,plan,url,system,upload,undo,redo,open:id=>{select(id);go('分镜')},refresh:async()=>{await api('refresh',{});await poll(pid)}}
 const t=ticket?.preview,image=t&&['t2i','i2i'].includes(t.mode)
 return <>
 <header><div className="brand"><Clapperboard/>映序</div><button className="bare" onClick={()=>go('项目')}>{d.title}</button><small>{state}</small><div className="grow"/>
 <button className="bare" onClick={()=>go('设置')}>Flow · {system.flow.status}　{system.flow.balance??'—'} 积分</button>
 <small>预算占用 {activity.reserved} / {d.budget}</small><button className="primary" onClick={()=>go('交付')}><Download/>导出</button></header>
 <main><nav>{Object.entries(pages).map(([name,[Icon]])=><button className={name===tab?'current':''} key={name} onClick={()=>go(name)}><Icon/>{name}</button>)}</nav>
 <Page key={pid+tab} {...p}/>{['导演台','分镜'].includes(tab)&&<Inspector key={sel} {...p}/>}</main>
 <footer onClick={()=>dock(!panel)}><Activity/>任务队列　{jobs.length}　·　{jobs[0]?.state||'空闲'} <div className="grow"/>{system.worker===false?'后台队列未就绪　':''}{busy?'正在检查…':''} {(!system.ffmpeg||!system.ffprobe)&&'需要配置 FFmpeg / FFprobe'}　{d.aspect}　{d.fps} fps　{panel?'收起 ↓':'展开 ↑'}</footer>
 {panel&&<div className="dock"><div className="line"><h3>任务与运行记录</h3><button onClick={()=>dock(false)}><X/></button></div>
 {jobs.map(j=><div key={j.id} className="bar job"><small>{new Date(j.created*1000).toLocaleTimeString()}</small><b>{j.kind}　{j.payload.code}</b><span className={j.state}>{j.state}</span>{j.note}
 {['queued','checking','running'].includes(j.state)&&<button onClick={()=>cancelJob(j.id)}>取消</button>}
 {j.state==='needs_reconcile'&&<><strong>远端任务待核对</strong><button disabled={j.result.remote_check?.status==='running'} onClick={()=>resolveJob(j.id)}>人工关闭恢复</button></>}
 {j.billing&&<small>{j.billing.unit==='image_quota'?'图片额度':'视频积分'} · {j.billing.state}{j.billing.charged!==null?' · 已核对 '+j.billing.charged:''}</small>}
 {j.billing?.state==='unknown'&&<button onClick={()=>settleJob(j.id,j.billing.unit==='image_quota'?'图片额度':'视频积分')}>登记实际用量</button>}
 {j.state==='needs_reconcile'&&j.result.media_id&&<button onClick={()=>checkRemote(j.id)}>只读核对 Flow</button>}
 {j.result.remote_check&&<small>Flow 状态 {j.result.remote_check.status}</small>}
 {j.state==='needs_reconcile'&&(j.result.outcome==='completed'||j.result.remote_check?.status==='generated')&&
   <><button onClick={()=>restoreJob(j.id)}>恢复本地素材</button>
   <label className="button">导入已取回素材<input type="file" hidden accept={j.kind==='flow_image'?'image/*':'video/*'}
    onChange={e=>{const file=e.target.files[0];e.target.value='';if(file)upload(file,j.id)}}/></label></>}
 {j.stale&&<small>生成输入已更新</small>}
 {j.result.asset&&<button onClick={()=>{if(j.payload.shot)select(j.payload.shot);go(j.kind==='export'?'交付':['flow_image','extract'].includes(j.kind)?'资产':'选片');dock(false)}}>查看结果</button>}
 <details><summary>记录</summary><pre>{JSON.stringify(j,null,2)}</pre></details></div>)}
 <details><summary>本地审计事件</summary>{activity.events.map((x,i)=><p key={i}>{new Date(x.ts*1000).toLocaleString()}　{x.action}　{x.detail}</p>)}</details></div>}
 {t&&<div className="shade"><div role="dialog" className="dialog">
 <h2>{image?'将使用 Flow 图片额度':'将消耗 Flow 视频积分'}</h2>
 <h3>{t.code} · {t.title}　{t.model}　{t.aspect}　{image?'静帧':t.duration+' 秒'}</h3>
 <p>{t.profile} / {t.remote}　余额 {t.balance??'未知'}　{!image&&'本次上限 '+t.cap}</p>
 <div className="row">{[...t.frames,...(t.references||[])].map(f=><img key={f.id} src={url(f.id)} style={{width:150}}/>)}</div>
 {(t.anchors||[]).map(anchor=><p key={anchor.character}>{d.nodes.find(n=>n.id===anchor.character)?.title} · {anchor.level} · {anchor.reason}</p>)}
 <pre>{t.prompt}</pre><p>提交后取消仍可能收费。超时将锁定生成，需手动核对。确认在两分钟后失效。</p>
 <div className="bar"><button onClick={()=>setTicket(null)}>返回</button><button className="primary" onClick={commit}>确认提交一个镜头</button></div></div></div>}
 {toast}</>
}
createRoot(document.getElementById('root')).render(<Studio/>)
