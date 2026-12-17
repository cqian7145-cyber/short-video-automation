import React,{useState,useEffect} from 'react'
import {ReactFlow,ReactFlowProvider,Background,Controls,Handle,Position,applyNodeChanges,useReactFlow,NodeResizer} from '@xyflow/react'
import {Plus,Copy,Trash2,ChevronDown,Network,Undo2,Redo2} from 'lucide-react'
import {make,types,labels,edge,arrange,linkError} from './model'

function Card({data,selected}){
 const {n,src,job,choose}=data
 return <div className={'node '+n.type}>
  <NodeResizer minWidth={160} maxWidth={600} minHeight={100} isVisible={selected} color="#d9b781"/>
  <Handle type="target" position={Position.Left}/>
  <div className="line small"><span>{types[n.type]}　{n.code}</span><button className="bare nodrag" title="折叠或展开" onClick={()=>choose(n.id)}><ChevronDown size={14}/></button></div>
  {!n.folded&&(src?<img src={src}/>:n.type==='shot'&&<div className={'art art'+(Number(n.code.slice(1))%4)}><i/><b/></div>)}
  <strong>{n.title}</strong>
  {!n.folded&&<div className="small clamp">{n.type==='shot'?[n.fields.景别,n.fields.运镜,n.duration+' s'].filter(Boolean).join(' · '):Object.values(n.fields).filter(Boolean).join(' · ')||'双击编辑'}</div>}
  {job&&<div className={'small '+job.state}>{job.stale?'输入已更新 · ':''}{job.state} {job.kind==='mock'?' · Mock':''}</div>}
  <Handle type="source" position={Position.Right}/>
 </div>
}
const nodeTypes={film:Card}
function Workspace({d,edit,active,select,assets,jobs,url,undo,redo,open,showError}){
 const rf=useReactFlow()
 const [kind,setKind]=useState('shot'),[rel,setRel]=useState('uses_reference'),[search,setSearch]=useState(''),[filter,setFilter]=useState('全部'),[menu,setMenu]=useState(null)
 const [nodes,setNodes]=useState([]),[edges,setEdges]=useState([])
 const fold=id=>edit(v=>{const n=v.nodes.find(n=>n.id===id);n.folded=!n.folded})
 useEffect(()=>{
  const hidden=new Set(d.nodes.filter(n=>n.type==='scene'&&n.folded).map(n=>n.id))
  const view=d.nodes.filter(n=>!hidden.has(n.scene)&&(!search||[n.title,n.code,...Object.values(n.fields)].join('').includes(search))&&(
    filter==='全部'||(filter==='已选'&&n.selected)||(filter==='待审'&&n.frame&&!d.approvals.includes(n.frame))||
    (filter==='失败'&&jobs.some(j=>j.payload.shot===n.id&&['needs_reconcile','failed'].includes(j.state)))))
  setNodes(prev=>view.map(n=>{
   const prevNode=prev.find(p=>p.id===n.id)
   return {id:n.id,type:'film',position:{x:n.x,y:n.y},style:{width:n.width||216},selected:prevNode?.selected??n.id===active?.id,
    data:{n,src:n.frame&&url(n.frame),job:jobs.find(j=>j.payload.shot===n.id),choose:fold}}
  }))
  const ids=new Set(view.map(n=>n.id))
  setEdges(d.edges.filter(e=>ids.has(e.source)&&ids.has(e.target)).map(e=>({...e,labelStyle:{fontSize:10,fill:'#a2a8ae'},labelBgStyle:{fill:'#161a1e'}})))
 },[d,search,filter,jobs])
 function add(t,copy=false){
  if(t==='shot'&&!d.nodes.some(n=>n.type==='scene'))throw Error('请先添加场景')
  const bounds=document.querySelector('.react-flow').getBoundingClientRect()
  const pos=rf.screenToFlowPosition(menu?{x:menu.x,y:menu.y}:{x:bounds.left+bounds.width/2-90,y:bounds.top+bounds.height/2-50})
  const item=make(t,pos.x,pos.y,d)
  if(copy){Object.assign(item,{title:active.title+' 副本',fields:{...active.fields},frame:active.frame,x:active.x+40,y:active.y+80,duration:active.duration,references:[...(active.references||[])]})}
  if(t==='shot'&&active?.type==='scene')item.scene=active.id
  edit(v=>{v.nodes.push(item);if(item.scene)v.edges.push(edge(item.scene,item.id,'contains'))})
  select(item.id);setMenu(null)
 }
 const removable=n=>n&&!['project','bible','script'].includes(n.type)
 function remove(){
  const targets=nodes.filter(n=>n.selected).map(n=>n.id)
  const ids=new Set(targets.length?targets:[active?.id])
  if(d.nodes.some(n=>ids.has(n.id)&&(!removable(n)||assets.some(a=>a.shot===n.id)||jobs.some(j=>j.payload.shot===n.id&&["queued","checking","running","stopping","needs_reconcile"].includes(j.state))||d.nodes.some(m=>m.scene===n.id))))throw Error('项目核心节点、有素材或待处理任务的镜头及非空场景不能删除')
  if(!confirm('删除选中节点及关联的连线？'))return
  edit(v=>{v.nodes=v.nodes.filter(n=>!ids.has(n.id));v.edges=v.edges.filter(e=>!ids.has(e.source)&&!ids.has(e.target))})
  select(null);setMenu(null)
 }
 function layout(){edit(arrange);setMenu(null);setTimeout(()=>rf.fitView({padding:.1}),100)}
 const actions=<><button onClick={()=>add(kind)} title="添加节点"><Plus/>添加</button><button onClick={()=>add(active.type,true)} disabled={!removable(active)} title="复制"><Copy/></button><button onClick={remove} title="删除所选"><Trash2/></button><button title="自动布局" onClick={layout}><Network/></button></>
 return <div className="graph">
 <div className="tools"><select value={kind} onChange={e=>setKind(e.target.value)}>{Object.keys(types).slice(3).map(k=><option key={k} value={k}>{types[k]}</option>)}</select>{actions}
 <button onClick={undo} title="撤销"><Undo2/></button><button onClick={redo} title="重做"><Redo2/></button>
 <select title="新连线语义" value={rel} onChange={e=>setRel(e.target.value)}>{labels.map(k=><option key={k}>{k}</option>)}</select>
 <input placeholder="搜索镜头、人物…" value={search} onChange={e=>setSearch(e.target.value)}/>
 <select value={filter} onChange={e=>setFilter(e.target.value)}>{['全部','失败','待审','已选'].map(x=><option key={x}>{x}</option>)}</select></div>
 <div style={{flex:1}}>
 <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} colorMode="dark" minZoom={.12} maxZoom={2.5}
  fitView={!d.viewport.zoom} defaultViewport={d.viewport.zoom?d.viewport:undefined}
  onMoveEnd={(_,vp)=>{if(JSON.stringify(vp)!==JSON.stringify(d.viewport))edit(v=>v.viewport=vp,false)}}
  onNodesChange={changes=>{setNodes(prev=>applyNodeChanges(changes,prev))
    const sized=changes.filter(c=>c.type==='dimensions'&&c.resizing===false&&c.dimensions)
    if(sized.length)edit(v=>{for(const c of sized)v.nodes.find(n=>n.id===c.id).width=Math.round(c.dimensions.width)})
  }}
  onNodeDragStop={(_,node,list)=>edit(v=>{for(const p of list.length?list:[node])Object.assign(v.nodes.find(n=>n.id===p.id),p.position)})}
  onNodeClick={(_,n)=>{select(n.id);setMenu(null)}} onNodeDoubleClick={(_,n)=>open(n.id)}
  onPaneClick={()=>setMenu(null)} onPaneContextMenu={e=>{e.preventDefault();setMenu({x:e.clientX,y:e.clientY})}}
  onNodeContextMenu={(e,n)=>{e.preventDefault();select(n.id);setNodes(prev=>prev.map(p=>({...p,selected:p.id===n.id})));setMenu({x:e.clientX,y:e.clientY})}}
  onConnect={({source,target})=>{const error=linkError(d,source,target,rel);if(error)showError(error);else edit(v=>v.edges.push(edge(source,target,rel)))}}
  onEdgeDoubleClick={(_,link)=>edit(v=>v.edges=v.edges.filter(e=>e.id!==link.id))} deleteKeyCode={null}>
  <Background gap={22} color="#424951" size={1.15}/><Controls showInteractive={false}/>
 </ReactFlow></div>
 {menu&&<div className="menu" style={{left:Math.min(menu.x,innerWidth-235),top:Math.min(menu.y,innerHeight-90)}}>{actions}</div>}
 </div>
}
export default function Graph(props){return <ReactFlowProvider><Workspace {...props}/></ReactFlowProvider>}
