import {useCallback,useEffect,useState} from 'react'
import {Activity,AlertTriangle,BarChart3,CalendarClock,ChevronDown,MessageCircle,
  ClipboardList,Flame,History,Lightbulb,Quote,RotateCcw,Sparkles,TrendingUp,Users,X} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {Dialog,DialogContent,DialogTitle} from '@/components/ui/dialog'
import {Badge} from '@/components/ui/badge'
import {Loader} from '@/components/ui/loader'
import {Input} from '@/components/ui/input'
import {toast} from '@/components/ui/toast'
import {call} from '../native'
import {ScopePicker,emptyScope,formatTime,fullRangeLabel,type CatalogRow,type Scope} from './scope'
import {CitationList,Markdown,anchorOf} from './Markdown'

type Props={catalog:CatalogRow[];indexedMessages?:number;activeModel?:any;
  onLocateMessage?:(anchor:any)=>void}

const focuses=['综合概览','需求与待办','风险与分歧','合作机会']

const shell='rounded-xl border border-black/[0.06] dark:border-white/[0.08]'
const card=`${shell} p-3.5`
const muted='text-[11.5px] text-muted-foreground'

function Skeleton(){
  return <div className="space-y-3" aria-busy="true" aria-label="正在分析">
    <div className="grid gap-3 md:grid-cols-4">
      {[0,1,2,3].map(key=><div key={key} className={`${shell} h-[68px] animate-pulse bg-black/[0.03] dark:bg-white/[0.05]`}/>)}
    </div>
    <div className={`${shell} h-40 animate-pulse bg-black/[0.03] dark:bg-white/[0.05]`}/>
    <div className="grid gap-3 md:grid-cols-2">
      {[0,1].map(key=><div key={key} className={`${shell} h-36 animate-pulse bg-black/[0.03] dark:bg-white/[0.05]`}/>)}
    </div>
  </div>
}

function Section({title,icon,children,count,defaultOpen=true}:{
  title:string;icon:React.ReactNode;children:React.ReactNode;count?:number;defaultOpen?:boolean}){
  return <details open={defaultOpen} className={`${card} group`}>
    <summary className="flex items-center gap-2 text-[13px] font-medium cursor-pointer select-none list-none">
      {icon}<span>{title}</span>
      {typeof count==='number'&&<Badge variant="secondary" className="rounded-full">{count}</Badge>}
      <ChevronDown className="w-3.5 h-3.5 ml-auto text-muted-foreground transition-transform group-open:rotate-180"/>
    </summary>
    <div className="mt-2.5">{children}</div>
  </details>
}

function Empty({title,detail,action}:{title:string;detail:string;action?:React.ReactNode}){
  return <div className="py-10 text-center space-y-1.5">
    <p className="text-[13px] font-medium">{title}</p>
    <p className="text-[12px] text-muted-foreground max-w-md mx-auto leading-relaxed">{detail}</p>
    {action}
  </div>
}

/**
 * One quoted line (event, todo or stance) that opens its source message.
 * Every one of these already carries the session and message id from the
 * backend; before, they were plain text with no way back to the chat.
 */
function SourceRow({item,onLocate,extra}:{item:any;onLocate?:(anchor:any)=>void;extra?:React.ReactNode}){
  const anchor=anchorOf(item)
  const content=<>
    <span className="text-muted-foreground shrink-0 tabular-nums">{(item.time_str||'').slice(5,16)}</span>
    <span className="text-primary shrink-0 max-w-[72px] truncate" title={item.display||item.sender}>{item.sender}</span>
    <span className="min-w-0">{item.text}</span>
    {extra}
  </>
  if(!anchor||!onLocate)return <div className="text-[12.5px] flex gap-2">{content}</div>
  return <button type="button" onClick={()=>onLocate(anchor)}
    title={`在「${anchor.display||anchor.session}」中定位这条消息`}
    className="w-full text-left text-[12.5px] flex gap-2 rounded-lg px-1.5 py-1 -mx-1.5 hover:bg-black/[0.04] dark:hover:bg-white/[0.06] transition-colors">
    {content}
  </button>
}

export function AnalysisPage({catalog,indexedMessages=0,activeModel,onLocateMessage}:Props){
  const [scope,setScope]=useState<Scope>(emptyScope)
  const [focus,setFocus]=useState(focuses[0])
  const [result,setResult]=useState<any>(null)
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [stale,setStale]=useState(false)
  const [historyRows,setHistoryRows]=useState<any[]>([])
  const [confirmDelete,setConfirmDelete]=useState<any>(null)
  const loadHistory=useCallback(async()=>{
    try{const data=await call('ai_analysis_history');setHistoryRows(data.analyses||[])}
    catch{/* history is optional; keep analysing usable */}
  },[])
  useEffect(()=>{void loadHistory()},[loadHistory])

  const updateScope=(next:Scope)=>{
    setScope(next)
    if(result)setStale(true)
  }

  const rangeInvalid=!!(scope.start&&scope.end&&scope.start>scope.end)
  const rangeText=fullRangeLabel(scope.start,scope.end)
  const scopeLabel=scope.names.length===0?'全部聊天记录'
    :scope.names.length===1?scope.names[0]:`${scope.names.length} 个会话`

  const run=async()=>{
    if(busy)return
    if(rangeInvalid){setError('开始时间不能晚于结束时间');return}
    setBusy(true);setError('')
    try{
      // No period argument: an absent range now means every message, not a
      // default week that silently hid older conversations.
      const data=await call('ai_analyze',{scope,focus})
      setResult(data);setStale(false)
      await loadHistory()
      if(data.notice)toast.info('分析已生成',{description:data.notice})
    }catch(err){setError((err as Error).message)}finally{setBusy(false)}
  }

  const openSaved=async(id:string)=>{
    if(busy)return
    setError('')
    try{
      const record=await call('ai_analysis_detail',{id})
      const payload=record.payload||{}
      setResult({...payload,analysis_id:record.id})
      setStale(false)
      // Restore the saved inputs so re-running reproduces the same analysis.
      const saved=record.scope||{}
      setScope({sessions:saved.sessions||[],names:saved.names||[],
        start:payload.period?.start||saved.start,end:payload.period?.end||saved.end})
      if(record.focus)setFocus(record.focus)
    }catch(err){setError((err as Error).message)}
  }

  const removeSaved=async()=>{
    if(!confirmDelete)return
    try{
      await call('ai_analysis_delete',{id:confirmDelete.id})
      if(confirmDelete.id===result?.analysis_id)setResult(null)
      setConfirmDelete(null)
      await loadHistory()
    }catch(err){toast.error('删除失败',{description:(err as Error).message})}
  }

  const rerun=async()=>{
    if(busy||rangeInvalid)return
    setBusy(true);setError('')
    try{
      // Passing the id replaces the saved entry instead of adding a duplicate.
      const data=await call('ai_analyze',{scope,focus,analysis_id:result?.analysis_id})
      setResult(data);setStale(false)
      await loadHistory()
      if(data.notice)toast.info('分析已生成',{description:data.notice})
    }catch(err){setError((err as Error).message)}finally{setBusy(false)}
  }

  const stats=result?.stats,participants=result?.participants||[],topics=result?.topics||[]
  const coverage=result?.coverage
  const maxDay=Math.max(1,...(stats?.by_day||[]).map((row:any)=>row.count))
  const estimated=coverage?.matched??coverage?.messages??0
  const noIndex=Number(indexedMessages||0)===0

  return <div className="h-full flex min-h-0">
    <aside className="w-[210px] shrink-0 border-r border-black/[0.06] dark:border-white/[0.06] flex flex-col min-h-0">
      <div className="px-2.5 py-2.5 flex items-center gap-1.5">
        <History className="w-3.5 h-3.5 text-muted-foreground shrink-0"/>
        <span className="text-[12px] font-medium">历史分析</span>
        <Badge variant="secondary" className="rounded-full ml-auto">{historyRows.length}</Badge>
      </div>
      <div className="flex-1 overflow-y-auto px-2 pb-2 space-y-0.5">
        {historyRows.map(row=><div key={row.id}
          className={`group flex items-start gap-1 rounded-lg px-2 py-1.5 cursor-pointer ${row.id===result?.analysis_id?'bg-primary/10 text-primary':'hover:bg-black/[0.04] dark:hover:bg-white/[0.05]'}`}
          onClick={()=>void openSaved(row.id)}>
          <span className="flex-1 min-w-0">
            <span className="block text-[12.5px] truncate" title={row.title}>{row.title}</span>
            <span className="block text-[10.5px] text-muted-foreground truncate">{formatTime(row.updated_at)} · {row.summary}</span>
          </span>
          <button type="button" aria-label={'删除分析 '+row.title}
            className="opacity-0 group-hover:opacity-70 hover:opacity-100 text-muted-foreground shrink-0 mt-0.5"
            onClick={event=>{event.stopPropagation();setConfirmDelete(row)}}><X className="w-3.5 h-3.5"/></button>
        </div>)}
        {!historyRows.length&&<p className="px-2 py-6 text-center text-[12px] text-muted-foreground">还没有分析记录，分析完成后会自动保存在这里</p>}
      </div>
    </aside>
    <section className="flex-1 min-w-0 overflow-y-auto p-4 md:p-5 space-y-4">
    <div className={`${shell} p-3.5 space-y-3`}>
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-2 text-[13px] font-medium mr-auto">
          <BarChart3 className="w-4 h-4 text-primary"/>聊天分析
        </div>
        {!!result?.analysis_id&&<Button size="sm" variant="outline" className="rounded-full"
          disabled={busy||rangeInvalid} onClick={()=>void rerun()}>
          <RotateCcw className="w-3.5 h-3.5"/>重新分析
        </Button>}
        <Button size="sm" className="rounded-full" disabled={busy||rangeInvalid} onClick={()=>void run()}>
          {busy?<><Loader size={14}/>分析中…</>:<><Sparkles className="w-3.5 h-3.5"/>开始分析</>}
        </Button>
      </div>
      <ScopePicker catalog={catalog} scope={scope} onChange={updateScope} rangeLabelText="分析时间范围"/>
      <div className="flex flex-wrap items-center gap-2">
        <label className="text-[11.5px] text-muted-foreground shrink-0">分析目标</label>
        <div className="flex flex-wrap gap-1">
          {focuses.map(item=><button key={item} type="button" aria-pressed={focus===item}
            onClick={()=>{setFocus(item);if(result)setStale(true)}}
            className={`px-2.5 py-1 rounded-full text-[11.5px] border transition-colors ${focus===item?'border-primary/40 bg-primary/[0.08] text-primary':'border-transparent bg-black/[0.03] dark:bg-white/[0.05] text-muted-foreground'}`}>{item}</button>)}
        </div>
        <Input value={focuses.includes(focus)?'':focus} onChange={event=>{setFocus(event.target.value);if(result)setStale(true)}}
          placeholder="自定义目标，例如「谁负责上线」" aria-label="自定义分析目标"
          className="h-7 flex-1 min-w-[200px] text-[12px] rounded-full"/>
      </div>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="text-[11px] text-muted-foreground">当前范围</span>
        <Badge variant="secondary" className="rounded-full max-w-[260px] truncate">{scopeLabel}</Badge>
        <Badge variant="outline" className="rounded-full">{rangeText}</Badge>
        {!!estimated&&<Badge variant="outline" className="rounded-full">{estimated.toLocaleString()} 条消息</Badge>}
      </div>
      {!!scope.sessions.length&&<div className="flex flex-wrap gap-1">
        {scope.names.slice(0,8).map((name,index)=><span key={scope.sessions[index]}
          className="inline-flex items-center gap-1 rounded-full bg-black/[0.04] dark:bg-white/[0.07] px-2 py-0.5 text-[11px]">
          {scope.sessions[index]?.includes('@chatroom')?<Users className="w-3 h-3"/>:<MessageCircle className="w-3 h-3"/>}{name}
        </span>)}
        {scope.names.length>8&&<span className={muted}>等 {scope.names.length} 个</span>}
      </div>}
      <p className={muted}>统计在本机完成；模型只读选取的片段，不改变数字。未选会话时分析全部聊天；未选时间时覆盖全部时间。</p>
    </div>

    {stale&&!!result&&<div className="flex items-center gap-2 rounded-lg bg-amber-500/10 px-3 py-2 text-[12px] text-amber-700 dark:text-amber-400">
      <AlertTriangle className="w-3.5 h-3.5"/>范围或目标已修改，下面结果仍是上一次分析，请重新分析。
    </div>}
    {!!error&&<div className="flex items-start gap-2 rounded-lg bg-red-500/10 px-3 py-2.5 text-[12px] text-red-700 dark:text-red-400">
      <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0"/>
      <div className="space-y-1"><p>{error}</p>
        <div className="flex gap-2">
          <Button size="sm" variant="outline" className="h-6 rounded-full text-[11px]" onClick={()=>void run()} disabled={busy}><RotateCcw className="w-3 h-3"/>重试</Button>
          {noIndex&&<span className="text-[11px] leading-6">知识库为空，请先到「知识库」建立索引。</span>}
        </div>
      </div>
    </div>}
    {busy&&!result&&<Skeleton/>}
    {!result&&!busy&&!error&&<Empty title="开始分析全部聊天"
      detail={noIndex?'还没有索引记录，但分析直接读取原始聊天，建立索引可让问答更快。':'默认分析全部会话、全部时间；可先限定会话或选择起止时间，再分析活跃度、成员参与、话题、事件与待办。'}/>}
    {result&&stats&&<div className={`space-y-3 transition-opacity ${busy?'opacity-50':''}`}>
      {coverage&&<div className="text-[11px] text-muted-foreground">
        实际读取 {Number(coverage.matched||coverage.messages||0).toLocaleString()} 条文本消息
        {coverage.sampled?`，抽取 ${coverage.sample} 条用于叙述`:'，全部纳入计算'}
        {coverage.truncated?'（已达单次上限，建议缩小时间范围）':''}
        ｜实际时间 {formatTime(coverage.start)} — {formatTime(coverage.end)}
        {coverage.window?.label?`（所选：${coverage.window.label}）`:''}
      </div>}
      <div className="grid gap-3 md:grid-cols-4">
        {[['消息数',Number(stats.messages||0).toLocaleString()],['活跃天数',stats.days],
          ['日均消息',stats.per_day],['高峰时段',`${stats.peak_hour}:00`]].map(([label,value])=>
          <div key={label as string} className="rounded-xl bg-black/[0.03] dark:bg-white/[0.04] px-3.5 py-2.5">
            <p className="text-[11px] text-muted-foreground">{label}</p>
            <p className="text-[17px] font-semibold mt-0.5">{String(value)}</p>
          </div>)}
      </div>

      <Section title="消息活跃度" icon={<Activity className="w-4 h-4 text-primary"/>}>
        <div className="flex items-end gap-1 h-24 max-w-full" role="img" aria-label="每日消息量柱状图">
          {(stats.by_day||[]).slice(-40).map((row:any)=><div key={row.day} className="flex-1 min-w-[3px]"
            style={{maxWidth:36}} title={`${row.day} · ${row.count} 条`}>
            <div className="w-full rounded-t bg-primary/60 hover:bg-primary transition-colors"
              style={{height:`${Math.max(4,row.count/maxDay*96)}px`}}/>
          </div>)}
        </div>
        <p className={`${muted} mt-1.5`}>{stats.first_time} 至 {stats.last_time}｜含链接消息 {stats.links} 条</p>
      </Section>

      <div className="grid gap-3 md:grid-cols-2">
        <Section title="成员参与" icon={<Flame className="w-4 h-4 text-primary"/>} count={participants.length}>
          <div className="space-y-1.5 max-h-64 overflow-y-auto pr-1">
            {participants.slice(0,15).map((row:any)=><div key={row.name} className="flex items-center gap-2 text-[12px]">
              <span className="w-24 truncate" title={row.name}>{row.name}</span>
              <div className="flex-1 h-2 rounded-full bg-black/[0.05] dark:bg-white/[0.08] overflow-hidden">
                <div className="h-full bg-primary/70" style={{width:`${Math.max(3,row.share*100)}%`}}/>
              </div>
              <span className="w-20 text-right text-muted-foreground tabular-nums">{row.count} · {(row.share*100).toFixed(0)}%</span>
            </div>)}
            {!participants.length&&<p className={muted}>暂无参与数据</p>}
          </div>
        </Section>
        <Section title="热门话题词" icon={<Lightbulb className="w-4 h-4 text-primary"/>} count={topics.length}>
          <div className="flex flex-wrap gap-1.5 max-h-64 overflow-y-auto">
            {topics.map((row:any)=><Badge key={row.term} variant="secondary" className="rounded-full">{row.term}
              <span className="text-muted-foreground ml-1">{row.count}</span></Badge>)}
            {!topics.length&&<p className={muted}>样本不足以提取话题</p>}
          </div>
        </Section>
      </div>

      {!!result.shifts?.length&&<Section title="话题变化" icon={<TrendingUp className="w-4 h-4 text-primary"/>} defaultOpen={false}>
        <p className={`${muted} mb-1.5`}>对比 {result.shifts[0].periods?.[0]} 与 {result.shifts[0].periods?.[1]} 的高频词</p>
        <div className="flex flex-wrap gap-1.5 max-h-52 overflow-y-auto">
          {result.shifts.map((row:any)=><Badge key={row.term} variant="secondary" className="rounded-full">{row.term}
            <span className={`ml-1 ${row.direction==='up'?'text-emerald-600':'text-rose-500'}`}>{row.direction==='up'?'↑':'↓'}{Math.abs(row.delta)}</span></Badge>)}
        </div>
      </Section>}

      <div className="grid gap-3 lg:grid-cols-2">
        <Section title="重要事件" icon={<CalendarClock className="w-4 h-4 text-primary"/>} count={result.events?.length||0}>
          <div className="space-y-1.5 max-h-64 overflow-y-auto pr-1">
            {(result.events||[]).map((item:any,index:number)=><SourceRow key={index} item={item} onLocate={onLocateMessage}/>)}
            {!result.events?.length&&<p className={muted}>没有明确事件线索</p>}
          </div>
        </Section>
        <Section title="待办线索" icon={<ClipboardList className="w-4 h-4 text-primary"/>} count={result.todos?.length||0}>
          <div className="space-y-1.5 max-h-64 overflow-y-auto pr-1">
            {(result.todos||[]).map((item:any,index:number)=><SourceRow key={index} item={item} onLocate={onLocateMessage}/>)}
            {!result.todos?.length&&<p className={muted}>没有明确的待办表达</p>}
          </div>
        </Section>
      </div>

      {!!result.stances?.length&&<Section title="观点与分歧" icon={<Quote className="w-4 h-4 text-primary"/>} count={result.stances.length} defaultOpen={false}>
        <div className="space-y-1.5 max-h-56 overflow-y-auto">
          {result.stances.slice(0,12).map((item:any,index:number)=><SourceRow key={index} item={item} onLocate={onLocateMessage}
            extra={<Badge variant="outline" className="rounded-full mr-1.5 shrink-0">{item.stance==='support'?'认同':'保留'}</Badge>}/>)}
        </div>
      </Section>}

      {result.narrative&&<Section title="模型归纳" icon={<Sparkles className="w-4 h-4 text-primary"/>}>
        <Markdown text={result.narrative} citations={result.citations} onCite={onLocateMessage}/>
      </Section>}
      {!!result.notice&&<p className="text-[12px] text-amber-600 dark:text-amber-400">{result.notice}</p>}
      <CitationList citations={result.citations||[]} onLocate={onLocateMessage}
        defaultOpen compact/>
      {!result.citations?.length&&<p className={muted}>本次没有可引用的消息。</p>}
      <p className={muted}>模型：{activeModel?.name||result.model?.name||'未配置'}{activeModel?.local?'（本地）':'（云端）'}</p>
    </div>}
    </section>
    <Dialog open={!!confirmDelete} onOpenChange={open=>{if(!open)setConfirmDelete(null)}}>
      <DialogContent className="max-w-sm p-6 space-y-3">
        <DialogTitle>删除这条分析？</DialogTitle>
        <p className="text-[13px] text-muted-foreground">将删除「{confirmDelete?.title}」这条历史记录。聊天记录与知识库索引不受影响。</p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" className="rounded-full" onClick={()=>setConfirmDelete(null)}>取消</Button>
          <Button className="rounded-full" onClick={()=>void removeSaved()}>删除</Button>
        </div>
      </DialogContent>
    </Dialog>
  </div>
}
