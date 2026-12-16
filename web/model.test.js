import {describe,it,expect} from 'vitest'
import {create,make,handoff,merge,move,seconds,arrange,connectionIssue} from './model.js'

describe('影片文档',()=>{
 it('示例有四个唯一镜头，所有边连接到现有节点',()=>{
  const film=create(undefined,undefined,true)
  expect(film.nodes.filter(n=>n.type==='shot').map(n=>n.code)).toEqual(['S001','S002','S003','S004'])
  const ids=new Set(film.nodes.map(n=>n.id))
  expect(film.edges.every(e=>ids.has(e.source)&&ids.has(e.target))).toBe(true)
  expect(make('shot',0,0,film).code).toBe('S005')
 })
 it('交接保留已选 Take 并拒绝越权字段',()=>{
  const film=create()
  const shot=film.nodes.find(n=>n.type==='shot')
  shot.selected='take'
  merge(film,{shot_code:shot.code,camera_move:'缓慢横移',duration_seconds:6})
  expect(shot.selected).toBe('take')
  expect(handoff(film).shots[0].camera_move).toBe('缓慢横移')
  expect(()=>merge(film,{shot_code:shot.code,selected:'other'})).toThrow()
  expect(()=>merge(film,{shot_code:shot.code,duration_seconds:0})).toThrow()
 })
 it('计算裁切和叠化后的时长',()=>{
  const clips=[{start:1,end:5,fade:false},{start:0,end:6,fade:true}]
  expect(seconds({clips})).toBeCloseTo(9.6)
  move(clips,1,0)
  expect(seconds({clips})).toBeCloseTo(10)
 })
 it('布局避免节点位置完全重叠',()=>{
  const film=create(undefined,undefined,true)
  arrange(film)
  expect(new Set(film.nodes.map(n=>n.x+':'+n.y)).size).toBe(film.nodes.length)
 })
})

describe('画布语义',()=>{
 it('按后端规则检查错误类型、反向重复和循环',()=>{
  const rules={uses_character:[['character','shot']],precedes:[['shot','shot']]}
  const reversible=['uses_character']
  const doc={nodes:[{id:'actor',type:'character'},{id:'a',type:'shot'},{id:'b',type:'shot'}],
             edges:[{source:'actor',target:'a',label:'uses_character'},{source:'a',target:'b',label:'precedes'}]}
  expect(connectionIssue(doc,{source:'b',target:'actor',label:'precedes'},rules,reversible)).toBe('这两类节点不支持此连线')
  expect(connectionIssue(doc,{source:'a',target:'actor',label:'uses_character'},rules,reversible)).toBe('已存在相同语义的连线')
  expect(connectionIssue(doc,{source:'b',target:'a',label:'precedes'},rules,reversible)).toBe('这条连线会产生依赖循环')
  expect(connectionIssue(doc,{source:'actor',target:'b',label:'uses_character'},rules,reversible)).toBe('')
 })
})
