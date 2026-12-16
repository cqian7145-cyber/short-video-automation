import React,{useState,useRef} from 'react'
import {ArrowUp,ArrowDown,Trash2,Upload,Play,Plus} from 'lucide-react'
import {types,templates,edge,make,move,merge,seconds,handoff,download,create,id} from './model'

export function Select({value,on,options,label,empty}){
 return <label>{label}<select value={value??''} onChange={e=>on(e.target.value)}>{empty&&<option value="">{empty}</option>}{options.map(o=>Array.isArray(o)?<option key={o[0]} value={o[0]}>{o[1]}</option>:<option key={o}>{o}</option>)}</select></label>
}
function Num({value,on,label,min=0,max=100000,step=1}){
 return <label>{label}<input type="number" min={min} max={max} step={step} value={value} onChange={e=>on(Number(e.target.value))}/></label>
}
function ImageGroup({label,values,images,on}){
 return <div>
 <Select label={label} value="" empty={values.length<8?'选择图片加入':'最多 8 张'}
   options={values.length<8?images.filter(([aid])=>!values.includes(aid)):[]}
   on={aid=>{if(aid)on([...values,aid])}}/>
 {values.map(aid=><div key={aid} className="row">
   <span>{images.find(([key])=>key===aid)?.[1]||aid}</span>
   <button onClick={()=>on(values.filter(value=>value!==aid))}>移除参考图</button>
 </div>)}
 </div>
}

export function Inspector({d,active:n,edit,assets,plan,system,go,url,jobs}){
 if(!n)return <aside>在画布或分镜中选择一个节点</aside>
 const update=fn=>edit(v=>fn(v.nodes.find(a=>a.id===n.id),v))
 const images=assets.filter(a=>a.kind==='image').map(a=>[a.id,a.name+' · '+a.id.slice(0,5)])
 const model=n.fields.模型
 const flowOK=system.flow.enabled&&system.flow.status==='已认证'&&!!d.remote
 const video=n.frame?'i2v':'t2v'
 const frameMode=n.frame?(n.end?'first_last':'first'):'none'
 const aspect=n.aspect||d.aspect
 const exact=(system.flow.capabilities||[]).filter(item=>item.aspect===aspect&&(
   item.mode==='t2i'||(item.mode===video&&item.duration===n.duration&&item.frames===frameMode)))
 const modelOptions=[...new Set(exact.map(item=>item.model))]
 const ready=flowOK&&exact.some(item=>item.model===model&&item.mode===video)&&
   (!n.frame||d.approvals.includes(n.frame))&&(!n.end||!!n.frame&&d.approvals.includes(n.end))&&d.cap>0
 const imageReady=flowOK&&exact.some(item=>item.model===model&&item.mode==='t2i')
 const shot=n.type==='shot'
 const consumers=new Set([n.id,n.scene,...d.edges.filter(link=>link.source===n.id&&link.label==='contains'&&
   d.nodes.some(node=>node.id===link.target&&node.type==='generation')).map(link=>link.target)])
 const characters=shot?d.nodes.filter(node=>node.type==='character'&&d.edges.some(link=>
   ['uses_character','uses_reference'].includes(link.label)&&((link.source===node.id&&consumers.has(link.target))||
   (link.target===node.id&&consumers.has(link.source))))):[]
 return <aside>
 <div className="line"><b>{types[n.type]}属性</b><small>{n.code}</small></div>
 <input aria-label="节点名" className="title" value={n.title} onChange={e=>update((a,v)=>{a.title=e.target.value;if(a.type==='project')v.title=a.title})}/>
 {shot&&<>
 <Select label="所属场景" value={n.scene} options={d.nodes.filter(a=>a.type==='scene').map(a=>[a.id,a.title])} on={val=>update((a,v)=>{a.scene=val;v.edges=v.edges.filter(e=>!(e.target===a.id&&e.label==='contains'));v.edges.push(edge(val,a.id,'contains'))})}/>
 <div className="row"><Num label="秒" value={n.duration} min={1} max={30} on={x=>update(a=>a.duration=x)}/><Select label="比例" value={n.aspect} empty={'项目 '+d.aspect} options={['16:9','9:16']} on={val=>update(a=>a.aspect=val||null)}/></div>
 </>}
 {Object.entries(n.fields).filter(([k])=>k!=='模型').map(([k,v])=><label key={k}>{k}<textarea rows={k==='正文'?8:k==='提示词'?4:v.length>18?3:1} value={v} onChange={e=>update(a=>a.fields[k]=e.target.value)}/></label>)}
 {['shot','prop','character','location','keyframe'].includes(n.type)&&<>
 <Select value={n.frame} empty="未设置" options={images} label={shot?'首帧':'参考图'} on={val=>update(a=>a.frame=val||null)}/>
 {n.frame&&<img src={url(n.frame)}/>}
 </>}
 {['character','location','prop'].includes(n.type)&&
 <ImageGroup label="参考图组" values={n.reference_images||[]} images={images}
   on={list=>update(node=>{node.reference_images=list})}/>}
 {n.type==='character'&&<details><summary>服装版本</summary>
 {(n.costumes||[]).map(variant=>{const set=change=>update(node=>change(node.costumes.find(c=>c.id===variant.id)))
  return <div key={variant.id} className="panel">
   <label>名称<input value={variant.title} onChange={e=>set(c=>{c.title=e.target.value})}/></label>
   <label>外观说明<textarea value={variant.description} onChange={e=>set(c=>{c.description=e.target.value})}/></label>
   <ImageGroup label="服装参考图" values={variant.reference_images} images={images}
    on={list=>set(c=>{c.reference_images=list})}/>
   <button disabled={d.nodes.some(node=>node.character_costumes?.[n.id]===variant.id)} onClick={()=>
    update(node=>{node.costumes=node.costumes.filter(c=>c.id!==variant.id)})}>删除未引用版本</button>
  </div>})}
 <button disabled={(n.costumes||[]).length>=16} onClick={()=>update(node=>{
  node.costumes=[...(node.costumes||[]),{id:id(),title:'新服装',description:'',reference_images:[]}]
 })}>新增服装</button></details>}
 {shot&&<>
 {characters.map(character=><Select key={character.id} label={character.title+' 的服装'}
  empty="沿用人物描述" value={n.character_costumes?.[character.id]}
  options={(character.costumes||[]).map(c=>[c.id,c.title])}
  on={value=>update(node=>{node.character_costumes||={};if(value)node.character_costumes[character.id]=value
   else delete node.character_costumes[character.id]})}/>)}
 {characters.length>0&&<small>人物参考图保留在项目和生成凭证中。当前适配器只把明确选择的首尾帧作为图像提交。</small>}
 <Select value={n.end} empty="可选" options={images} label="尾帧" on={val=>update(a=>a.end=val||null)}/>
 <button onClick={()=>go('资产')}>导入 / 审核关键帧</button>
 <Select label="当前参数下有验证记录的模型" empty="请选择模型" options={modelOptions} value={model} on={val=>update(a=>a.fields.模型=val)}/>
 {!ready&&<small>真实生成需启用 Flow，验证 CLI 能力、模型、项目 ID、积分上限并审核所用帧。可在设置中检查。</small>}
 <div className="row"><button disabled={!imageReady} onClick={()=>plan('t2i')}>生成图片</button><button disabled={!ready} onClick={()=>plan(video)}>视频预检</button></div>
 <button className="primary" disabled={!system.ffmpeg||!system.ffprobe} onClick={()=>plan('mock')}><Play/>模拟生成 · 0 积分</button>
 <button onClick={()=>go('选片')}>查看候选版本</button>
 </>}
 {['generation','take','timeline','export','audio','project'].includes(n.type)&&<button onClick={()=>go(({generation:'分镜',take:'选片',timeline:'剪辑',export:'交付',audio:'资产',project:'项目'})[n.type])}>进入工作区</button>}
 </aside>
}
export function Project({d,edit,list,switchTo,addProject,reserved}){
 const [name,set]=useState(''),[template,setT]=useState(templates[0])
 const patch=(k,x)=>edit(v=>v[k]=x)
 const bible=d.nodes.find(n=>n.type==='bible').fields
 const bibleMD=Object.entries(bible).map(([k,v])=>'## '+k+'\n\n'+v).join('\n\n')
 async function importFile(e){
   const file=e.target.files[0];e.target.value=''
   if(!file)return
   const data=JSON.parse(await file.text())
   const copy=structuredClone(d);merge(copy,data)
   if(confirm('只合并镜头文字、比例和时长。保留视觉规范、选片和预算。\n'+JSON.stringify(data,null,2).slice(0,1300)))edit(v=>merge(v,data))
 }
 return <section><h2>影片项目</h2>
 <div className="bar">{list.map(p=><button key={p.id} onClick={()=>switchTo(p.id)}>{p.title}</button>)}</div>
 <div className="panel"><h3>新建影片</h3><div className="row"><input placeholder="影片名称" value={name} onChange={e=>set(e.target.value)}/><Select options={templates} value={template} on={setT}/><button disabled={!name.trim()} onClick={()=>addProject(create(name.trim(),template))}>创建</button></div></div>
 <div className="panel"><h3>{d.title} · {d.template}</h3>
 <label>片名<input value={d.title} onChange={e=>edit(v=>{v.title=e.target.value;v.nodes.find(a=>a.type==='project').title=v.title})}/></label>
 <div className="row">
 <Num label="目标秒数" value={d.goal} on={x=>patch('goal',x)} min={1}/>
 <Select label="画幅" options={['16:9','9:16']} value={d.aspect} on={x=>patch('aspect',x)}/>
 <Select label="帧率" options={[24,25,30,60]} value={d.fps} on={x=>patch('fps',+x)}/>
 <Select label="分辨率" options={[720,1080]} value={d.resolution} on={x=>patch('resolution',+x)}/></div>
 <label>Flow Project ID<input value={d.remote} onChange={e=>patch('remote',e.target.value)}/></label>
 <div className="row"><Num label="总预算" value={d.budget} on={x=>patch('budget',x)}/><Num label="单镜上限" value={d.cap} on={x=>patch('cap',x)}/></div>
 <p>按视频上限预留 {reserved} 积分 · 可分配 {Math.max(0,d.budget-reserved)} 积分。实际账单以 Flow 为准。</p></div>
 <h3>创作文件</h3><div className="bar">
 <button onClick={()=>download('visual-bible.md',bibleMD)}>视觉规范</button>
 <button onClick={()=>download('agent-context.md','# '+d.title+'\n\n'+bibleMD+'\n\n'+handoff(d).shots.map(x=>Object.values(x).join(' · ')).join('\n\n'))}>交接 MD</button>
 <button onClick={()=>download('agent-context.json',JSON.stringify(handoff(d),null,2))}>交接 JSON</button>
 <button onClick={()=>download('project.json',JSON.stringify(d,null,2))}>项目备份 JSON</button>
 <label className="button">审核导入分镜<input hidden type="file" accept=".json" onChange={importFile}/></label></div></section>
}
export function Board({d,edit,select,active,open,go,url,jobs}){
 function add(type,scene){
   const n=make(type,610,d.nodes.length*120,d)
   if(scene)n.scene=scene
   edit(v=>{v.nodes.push(n);if(scene)v.edges.push(edge(scene,n.id,'contains'))});select(n.id)
 }
 return <section><div className="line"><h2>分镜表</h2><button onClick={()=>add('scene')}><Plus/>场景</button></div>
 {d.nodes.filter(n=>n.type==='scene').map(c=><div key={c.id}>
 <div className="line"><button onClick={()=>select(c.id)}>{c.code}　{c.title}</button><button onClick={()=>add('shot',c.id)}><Plus/>镜头</button></div>
 {d.nodes.filter(n=>n.scene===c.id).map((n,i,all)=>{
  const job=jobs.find(j=>j.payload.shot===n.id)
  return <div key={n.id} className={'shotrow '+(active?.id===n.id?'on':'')} onClick={()=>select(n.id)}>
  {n.frame?<img src={url(n.frame)}/>:<div className={'art art'+(i%4+1)}><i/><b/></div>}
  <div className="grow"><small>{n.code} · {n.duration}s · {n.fields.景别}　{n.fields.运镜}</small><h3>{n.title}</h3>{n.fields.动作}<small className={job?.state}>{n.selected?'已选片':job?.state||'草稿'}</small></div>
  {[i-1,i+1].map(j=><button key={j} disabled={!all[j]} onClick={()=>edit(v=>move(v.nodes,v.nodes.findIndex(x=>x.id===n.id),v.nodes.findIndex(x=>x.id===all[j].id)))}>{j<i?<ArrowUp/>:<ArrowDown/>}</button>)}
  <button onClick={()=>go('选片')}>选片</button></div>})}</div>)}</section>
}
export function ShotPick({d,active,select}){
 return <Select options={d.nodes.filter(n=>n.type==='shot').map(n=>[n.id,n.code+' · '+n.title])} value={active?.type==='shot'?active.id:''} empty="选择镜头" on={select}/>
}
export function Assets(p){
 const {assets,url,upload,d,edit,active,system}=p
 return <section><h2>资产库</h2><div className="bar"><ShotPick {...p}/><label className="button"><Upload/>导入图片、视频、声音<input type="file" hidden multiple accept="audio/*,image/*,video/*" onChange={async e=>{const files=Array.from(e.target.files);e.target.value='';for(const f of files)await upload(f)}}/></label></div>
 <p>视频将作为当前镜头的候选版本。图片通过审核后才可用于 Flow。{!system.ffprobe&&'当前缺少 FFprobe。'}</p>
 <div className="grid">{assets.map(a=><div className="panel" key={a.id}>
 {a.missing?'本地文件缺失，请恢复 '+a.path:a.kind==='audio'?<audio src={url(a.id)} controls/>:a.kind==='image'?<img src={url(a.id)}/>:<video src={url(a.id)} controls/>}
 <h3>{a.name}</h3><small>{a.meta.codec} · {(a.meta.bytes/1048576).toFixed(2)} MB · {a.id.slice(0,5)}</small>
 {a.kind==='image'&&<div className="bar"><button onClick={()=>edit(v=>{v.approvals=v.approvals.includes(a.id)?v.approvals.filter(k=>k!==a.id):[...v.approvals,a.id]})}>{d.approvals.includes(a.id)?'已批准 · 撤回':'批准关键帧'}</button>
 <button disabled={active?.type!=='shot'} onClick={()=>edit(v=>v.nodes.find(n=>n.id===active.id).frame=a.id)}>设为首帧</button></div>}</div>)}</div></section>
}
function Take({a,p}){
 const {d,edit,jobs,url,active,plan,go}=p
 const player=useRef(null),job=jobs.find(j=>j.id===a.job)
 const review=d.reviews[a.id]||{scores:{},note:''}
 const rate=fn=>edit(v=>fn(v.reviews[a.id]??={scores:{},note:''}))
 function pick(send){
  edit(v=>{v.nodes.find(n=>n.id===a.shot).selected=a.id
  if(send)v.cut.clips.push({shot:a.shot,asset:a.id,start:0,end:a.meta.duration,fade:false})})
  if(send)go('剪辑')
 }
 return <div className="panel"><video controls muted loop ref={player} src={url(a.id)}/>
 <div className="line"><h3>{a.name}</h3><small>{a.meta.width}×{a.meta.height} · {a.meta.duration.toFixed(2)}s</small></div>
 <div className="bar"><button onClick={()=>pick(false)}>{active.selected===a.id?'✓ 已选用':'选用'}</button><button className="primary" onClick={()=>pick(true)}>选用并加入时间线</button>
 <button onClick={()=>plan('extract',{aid:a.id,at:player.current.currentTime})}>提取当前帧</button></div>
 <details><summary>提示词、模型与费用快照</summary><pre>{JSON.stringify(job||{source:'本地导入'},null,2)}</pre></details>
 <div className="scores">{['人物一致','动作自然','运镜质量','空间关系','画面质量','叙事适配'].map(k=><Select key={k} label={k} options={[1,2,3,4,5]} empty="未评" value={review.scores[k]} on={x=>rate(r=>{if(x)r.scores[k]=+x;else delete r.scores[k]})}/>)}</div>
 <textarea value={review.note} placeholder="记下穿帮、光影或动作问题…" onChange={e=>rate(r=>r.note=e.target.value)}/></div>
}
export function Takes(p){
 const list=p.assets.filter(a=>a.kind==='video'&&a.shot===p.active?.id)
 return <section><div className="line"><h2>候选版本 · {list.length}</h2><ShotPick {...p}/></div>
 {!list.length&&<p>请先在分镜页生成模拟镜头，或在资产库导入视频。</p>}<div className="grid">{list.map(a=><Take key={a.id} a={a} p={p}/>)}</div></section>
}

export function Timeline(p){
 const {d,assets,edit,url,plan,go,system}=p
 const cut=d.cut,clips=cut.clips
 const audios=assets.filter(a=>a.kind==='audio').map(a=>[a.id,a.name])
 const update=fn=>edit(v=>fn(v.cut))
 const [drag,setDrag]=useState(null)
 const proxy=assets.find(a=>a.kind==='export'&&p.jobs.find(j=>j.id===a.job)?.payload.preset==='代理')
 return <section><div className="line"><h2>时间线 · {seconds(cut).toFixed(2)} s</h2>
 <div className="bar"><button onClick={()=>go('选片')}>添加镜头</button>
 <button disabled={!clips.length||!system.ffmpeg} onClick={()=>plan('export',{preset:'代理'})}>渲染预览</button>
 <button onClick={()=>edit(v=>{v.versions.unshift(structuredClone(v.cut));v.versions.length=Math.min(v.versions.length,20)})}>保存剪辑版本</button></div></div>
 {proxy&&<details open><summary>上一次代理预览 · 修改后请重新渲染</summary><video controls style={{maxHeight:300}} src={url(proxy.id)}/></details>}
 <div className="strip">{clips.map((c,i)=><button key={i} draggable onDragStart={()=>setDrag(i)} onDragEnd={()=>setDrag(null)} onDragOver={e=>e.preventDefault()} onDrop={()=>{if(drag!==null)update(t=>move(t.clips,drag,i))}} style={{flexGrow:c.end-c.start}}>{d.nodes.find(n=>n.id===c.shot)?.code} · {(c.end-c.start).toFixed(1)}s</button>)}</div>
 {clips.map((c,i)=><div className="shotrow" key={i+c.asset}>
 <video src={url(c.asset)} controls muted/><b>{d.nodes.find(n=>n.id===c.shot)?.title}</b>
 <Num label="入点" value={c.start} step={.01} on={x=>update(t=>t.clips[i].start=x)}/>
 <Num label="出点" value={c.end} step={.01} on={x=>update(t=>t.clips[i].end=x)}/>
 <Select label="转场" options={['硬切','叠化']} value={c.fade?'叠化':'硬切'} on={x=>update(t=>t.clips[i].fade=x==='叠化')}/>
 <button onClick={()=>update(t=>move(t.clips,i,i-1))}><ArrowUp/></button><button onClick={()=>update(t=>move(t.clips,i,i+1))}><ArrowDown/></button>
 <button onClick={()=>update(t=>t.clips.splice(i,1))}><Trash2/></button></div>)}
 <h3>声音 · 原视频静音，仅混合下列轨道</h3>
 {['旁白','配乐','音效'].map(k=>{
 const tr=cut.tracks[k],set=(key,x)=>update(t=>t.tracks[k][key]=x)
 return <div className="row" key={k}><Select options={audios} value={tr?.asset} empty={'选择'+k} on={x=>update(t=>{if(x)t.tracks[k]={asset:x,gain:1,offset:0,mute:false,fade:0};else delete t.tracks[k]})}/>
 {tr&&<><Num label="音量" value={tr.gain} max={3} step={.1} on={x=>set('gain',x)}/><Num label="延迟秒" value={tr.offset} step={.1} on={x=>set('offset',x)}/><Num label="淡入淡出秒" value={tr.fade} step={.1} on={x=>set('fade',x)}/><button onClick={()=>set('mute',!tr.mute)}>{tr.mute?'恢复':'静音'}</button></>}</div>
 })}
 <h3>字幕 · SRT</h3>
 <textarea rows={5} value={cut.subtitles} onChange={e=>update(t=>t.subtitles=e.target.value)}/>
 <div className="bar"><label className="button">导入 SRT<input type="file" hidden accept=".srt" onChange={async e=>{const f=e.target.files[0];if(f){const s=await f.text();update(t=>t.subtitles=s)}}}/></label>
 <button onClick={()=>download('captions.srt',cut.subtitles)}>下载字幕</button><button onClick={()=>update(t=>t.burn=!t.burn)}>{cut.burn?'✓ 烧录字幕':'不烧录'}</button></div>
 <h3>已保存剪辑 · 最近 20 版</h3><div className="bar">{d.versions.map((v,i)=><button key={i} onClick={()=>{if(confirm('切换时间线版本？'))edit(f=>f.cut=structuredClone(v))}}>#{d.versions.length-i} · {seconds(v).toFixed(2)}s</button>)}</div>
 </section>
}
export function Delivery({assets,url,plan,d,system,jobs}){
 const [preset,set]=useState('静音')
 return <section><h2>交付中心</h2>
 <p>{d.cut.clips.length} 个片段 · {seconds(d.cut).toFixed(2)} 秒 · {d.fps} fps · H.264</p>
 <div className="bar"><Select value={preset} options={['横屏','竖屏','静音','朗诵','母版','代理']} on={set}/>
 <button className="primary" disabled={!system.ffmpeg||!system.ffprobe||!d.cut.clips.length} onClick={()=>plan('export',{preset})}>导出 MP4</button></div>
 <p>静音版无音轨。朗诵版使用时间线上已导入的音轨。母版按 1080p 输出，代理为 360p。</p>
 <div className="grid">{assets.filter(a=>a.kind==='export').map(a=>{
 const job=jobs.find(j=>j.id===a.job)
 return <article key={a.id} className="panel"><video controls src={url(a.id)}/><h3>{job?.payload.preset} · {a.meta.width} × {a.meta.height}</h3>
 <div className="bar"><a href={url(a.id)} download={a.id+'.mp4'}>MP4</a>
 {['cover.jpg','export-manifest.json',...(job?.payload.cut.subtitles.trim()?['captions.srt']:[])].map(x=><a key={x} href={url(a.id)+'?extra='+x} download={x}>{x}</a>)}</div><small>{a.path}</small></article>})}</div></section>
}
export function Settings({system,refresh}){
 const f=system.flow
 return <section><h2>本地环境</h2><div className="panel">
 <p>素材目录　{system.root}</p><p>FFmpeg　{system.ffmpeg?'可用':'缺失'}　 FFprobe　{system.ffprobe?'可用':'缺失'}</p>
 <p>CLI　{f.version||'未确认'}　{f.profile}　{f.status}　主机 {f.host||'未知'}</p><p>余额　{f.balance??'未知'}　{f.checked&&new Date(f.checked*1000).toLocaleString()}</p>
 <p>命令族　{f.commands?.join(' / ')||'待验证'}</p>
 <p>CLI 帮助发现　{f.modes.map(m=>m.mode).join(' / ')||'无'}</p><p>CLI 报告模型　{f.models.join(' / ')||'未获取'}</p>
 <p>本地能力记录　{{ready:'已匹配',missing:'文件未找到',invalid:'文件无效',mismatch:'版本、Host 或 Profile 不一致',no_matching_combination:'暂无与 CLI 匹配的组合'}[f.registry_state]||'待检测'}</p>
 {(f.capabilities||[]).map(item=><p key={JSON.stringify(item)}>{item.model} · {item.mode} · {item.aspect}
 {item.duration===null?'':' · '+item.duration+'s'} · {item.frames} · {item.unit==='image_quota'?'图片额度':'视频积分'} · {item.evidence_id} · {item.verified_at}</p>)}
 <button onClick={refresh}>重新进行只读检测</button></div>
 <p>真实生成{f.enabled?'已启用':'已关闭'}。修改项目目录的 .env 后重启。未确认的模型和命令保持禁用。若无法使用 CLI，可在 Flow 手动生成后导入视频。</p>
 <p>画布操作　拖动画布平移，滚轮缩放，Shift 框选。拖动节点端口连线，双击连线移除。右键打开节点操作。场景折叠后隐藏下属镜头。</p></section>
}
