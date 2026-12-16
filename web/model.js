export const id=()=>crypto.randomUUID()
export const types={project:'项目',script:'剧本',bible:'视觉规范',scene:'场景',shot:'镜头',character:'人物',location:'空间',prop:'道具',keyframe:'关键帧',generation:'生成',take:'选片',audio:'声音',timeline:'剪辑',export:'交付'}
export const labels=['contains','derived_from','uses_character','uses_location','uses_prop','uses_visual_bible','uses_reference','generates','selected_take','placed_on_timeline','precedes']
export const fields={
 script:['正文'], bible:['时代与地域','人物与服装','空间','色彩与材质','摄影','全局禁用'],
 scene:['叙事','时间','天气','环境'],shot:['叙事','类型','景别','焦段','主体','动作','运镜','环境','光线','构图','提示词','避免','连续性','模型'],
 character:['身份','面部与体态','服装','连续性'],location:['地点','光线'],prop:['细节']
}
export const templates=['诗词 MV','古风叙事短片','品牌宣传片','产品广告','空白项目']
export function make(type,x,y,doc){
 const existing=new Set(doc.nodes.map(n=>n.code))
 let i=1,code=''
 if(type==='scene'||type==='shot'){
   do {code=(type==='scene'?'C':'S')+String(i++).padStart(3,'0')}while(existing.has(code))
 }
 return {id:id(),code,x,y,type,title:types[type]+(code?' '+code:''),fields:Object.fromEntries((fields[type]||['备注']).map(k=>[k,''])),duration:8,scene:type==='shot'?doc.nodes.find(n=>n.type==='scene')?.id:null}
}
export function edge(source,target,label){return {id:id(),source,target,label}}
export function create(title='临江仙 · 晏几道',template=templates[0],demo=false){
 const d={title,template,goal:32,aspect:'16:9',fps:24,resolution:1080,remote:'',budget:0,cap:0,nodes:[],edges:[],viewport:{},cut:{clips:[],tracks:{},subtitles:'',burn:false},versions:[],reviews:{},approvals:[]}
 const add=(t,x,y,name)=>{const n=make(t,x,y,d);n.title=name;d.nodes.push(n);return n}
 const p=add('project',0,0,title),s=add('script',0,184,demo?'梦后楼台高锁':'剧本'),b=add('bible',0,384,demo?'宋韵 · 夜青':'视觉规范')
 const c=add('scene',302,203,demo?'临水庭院':'场景 01')
 d.edges.push(edge(p.id,s.id,'contains'),edge(p.id,b.id,'contains'),edge(s.id,c.id,'derived_from'))
 if(demo){
  s.fields.正文='梦后楼台高锁，酒醒帘幕低垂。去年春恨却来时。落花人独立，微雨燕双飞。'
  b.fields={'时代与地域':'北宋 · 江南','人物与服装':'青灰长衫，素色发带',空间:'临水楼台、回廊与庭院',色彩与材质:'月白、暗青、微暖烛光，湿润木纹',摄影:'写实，自然景深，克制运镜',全局禁用:'现代物品、文字、水印、塑料肤质'}
  c.fields={叙事:'以静景引入回忆',时间:'子夜',天气:'薄雾转微雨',环境:'江南临水楼台，庭院梅树'}
 }else if(template!=='空白项目'){
  s.fields.正文=['原词与意象','人物处境与转折','品牌、场景与承诺','用户痛点与产品演示'][templates.indexOf(template)]
 }
 const shots=demo?[['月夜楼台','临水楼台','薄雾缓缓掠过水面','缓慢前推','远景'],['帘幕低垂','素色帘幕','帘角随风微动','固定','近景'],['落花独立','青衫人背影','花瓣落在肩上','缓慢横移','中景'],['微雨双燕','檐下双燕','并肩掠过水面','跟随','全景']]:[['镜头 01','','','固定','中景']]
 shots.forEach(([name,subject,action,camera,framing],i)=>{
  const n=add('shot',610+(i%2)*294,Math.floor(i/2)*266+30,name)
  Object.assign(n.fields,{主体:subject,动作:action,运镜:camera,景别:framing,光线:demo?'冷月光与暖色灯火':'',构图:demo?'近枝、中景楼台、远处江面':''})
  d.edges.push(edge(c.id,n.id,'contains'))
 })
 return d
}
export function seconds(cut){return cut.clips.reduce((sum,c,i)=>sum+c.end-c.start-(i&&c.fade?0.4:0),0)}
export function move(list,i,j){if(i>=0&&i<list.length&&j>=0&&j<list.length)list.splice(j,0,...list.splice(i,1))}
export function arrange(d){
 const rank={project:0,script:0,bible:0,scene:1,character:1,location:1,prop:1,shot:2,keyframe:3,generation:4,take:5,audio:5,timeline:6,export:7},rows={}
 for(const n of d.nodes){
  const col=rank[n.type]
  n.x=col*296;n.y=(rows[col]||0)*264;rows[col]=(rows[col]||0)+1
 }
}
export const mapping={narrative_beat:'叙事',subject:'主体',action:'动作',framing:'景别',camera_move:'运镜',lighting:'光线',composition:'构图',prompt:'提示词',negative_prompt:'避免',continuity_notes:'连续性'}
export function handoff(d){
 const shots=d.nodes.filter(n=>n.type==='shot').map(n=>({shot_code:n.code,duration_seconds:n.duration,aspect_ratio:n.aspect||d.aspect,...Object.fromEntries(Object.entries(mapping).map(([k,v])=>[k,n.fields[v]]))}))
 return {title:d.title,visual_bible:d.nodes.find(n=>n.type==='bible').fields,shots}
}
export function merge(d,data){
 const list=data.shots||[data],seen=new Set()
 if(!Array.isArray(list)||!list.length)throw Error('未找到镜头列表')
 for(const item of list){
  const n=d.nodes.find(v=>v.type==='shot'&&v.code===item.shot_code)
  if(!n||seen.has(n.id))throw Error('镜头编号未知或重复')
  seen.add(n.id)
  for(const [k,v] of Object.entries(item)){
   if(k==='shot_code')continue
   if(k==='duration_seconds'&&Number.isInteger(v)&&v>=1&&v<=30)n.duration=v
   else if(k==='aspect_ratio'&&['16:9','9:16'].includes(v))n.aspect=v
   else if(Object.hasOwn(mapping,k)&&typeof v==='string'&&v.length<=4000)n.fields[mapping[k]]=v
   else throw Error('无效字段 '+k)
  }
 }
}
export function download(name,text){
 const link=document.createElement('a')
 link.href=URL.createObjectURL(new Blob([text],{type:'text/plain;charset=utf-8'}))
 link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(link.href),10000)
}
export async function api(path,body,method=body===undefined?'GET':'POST'){
 const file=body instanceof FormData
 const r=await fetch('/api/'+path,{method,body:file?body:JSON.stringify(body),headers:{'X-Studio':'1',...(!file&&body!==undefined?{'Content-Type':'application/json'}:{})}})
 const data=await r.json().catch(()=>({detail:'本地服务错误 '+r.status}))
 if(!r.ok)throw Error(Array.isArray(data.detail)?data.detail[0].loc.join('.')+' '+data.detail[0].msg:data.detail)
 return data
}

export function connectionIssue(doc, link, rules, reversible){
 const nodes=new Map(doc.nodes.map(n=>[n.id,n]))
 function normalize(e){
  const source=nodes.get(e.source),target=nodes.get(e.target)
  if(!source||!target||source.id===target.id)return null
  const allowed=rules[e.label]||[]
  if(allowed.some(([left,right])=>left===source.type&&right===target.type))return [source.id,target.id,e.label]
  if(reversible.includes(e.label)&&allowed.some(([left,right])=>left===target.type&&right===source.type))
   return [target.id,source.id,e.label]
  return null
 }
 const candidate=normalize(link)
 if(!candidate)return '这两类节点不支持此连线'
 const [source,target,label]=candidate
 if(label==='contains'&&nodes.get(target).type==='shot'&&nodes.get(target).scene!==source)
  return '请先在镜头属性中修改所属场景'
 const links=doc.edges.map(normalize).filter(Boolean)
 if(links.some(e=>e[0]===source&&e[1]===target&&e[2]===label))return '已存在相同语义的连线'
 const outgoing=new Map()
 for(const [from,to] of links){
  if(!outgoing.has(from))outgoing.set(from,[])
  outgoing.get(from).push(to)
 }
 const pending=[target],visited=new Set()
 while(pending.length){
  const next=pending.pop()
  if(next===source)return '这条连线会产生依赖循环'
  if(visited.has(next))continue
  visited.add(next)
  pending.push(...(outgoing.get(next)||[]))
 }
 return ''
}
