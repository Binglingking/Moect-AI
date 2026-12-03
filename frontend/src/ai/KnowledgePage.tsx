import {useCallback,useEffect,useState} from 'react'
import {Database,DownloadCloud,Pause,Play,RotateCcw,Search,Sparkles} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {Badge} from '@/components/ui/badge'
import {Input} from '@/components/ui/input'
import {Progress} from '@/components/ui/progress'
import {toast} from '@/components/ui/toast'
import {call} from '../native'
import {ScopePicker,emptyScope,formatSize,formatTime,type CatalogRow,type Scope} from './scope'

type Props={catalog:CatalogRow[];aiState:any;onRefresh:()=>void;
  onLocateMessage?:(anchor:any)=>void}

import {anchorOf} from './Markdown'

export function KnowledgePage({catalog,aiState,onRefresh,onLocateMessage}:Props){
  const [status,setStatus]=useState<any>(null)
  const [scope,setScope]=useState<Scope>(emptyScope)
  const [query,setQuery]=useState(''),[mode,setMode]=useState<'hybrid'|'keyword'|'semantic'>('hybrid')
  const [results,setResults]=useState<any[]>([]),[searching,setSearching]=useState(false),[notice,setNotice]=useState('')
  const [busy,setBusy]=useState(false)
  const job=status?.job||aiState?.job||{}
  const index=status?.index||aiState?.index||{}
  const load=useCallback(async()=>{
    try{setStatus(await call('ai_index_status'))}catch(error){setNotice((error as Error).message)}
  },[])
  useEffect(()=>{void load()},[load])
  useEffect(()=>{
    if(!job.running)return
    const timer=setInterval(()=>{void load()},2000)
    return ()=>clearInterval(timer)
  },[job.running,load])

  // A short index can finish between two polls. Refresh once when the phase
  // settles so the counters do not stay at their pre-run values.
  useEffect(()=>{
    if(status&&!job.running&&job.phase==='completed')void load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  },[job.phase])
  const start=async(rebuild:boolean)=>{
    if(rebuild&&!window.confirm('重建会清空现有知识库并重新索引全部所选会话，可能需要较长时间。继续吗？'))return
    setBusy(true)
    try{
      await call(rebuild?'ai_index_rebuild':'ai_index_start',{sessions:scope.sessions})
      toast.success(rebuild?'已开始重建知识库':'已开始增量索引')
      await load();onRefresh()
    }catch(error){toast.error('索引未启动',{description:(error as Error).message})}finally{setBusy(false)}
  }
  const pause=async()=>{try{await call('ai_index_pause');await load()}catch(error){toast.error('暂停失败',{description:(error as Error).message})}}
  const resume=async()=>{try{await call('ai_index_resume',{sessions:scope.sessions});await load()}catch(error){toast.error('继续失败',{description:(error as Error).message})}}
  const search=async()=>{
    const text=query.trim()
    if(!text)return
    setSearching(true);setNotice('')
    try{
      const data=await call('ai_search',{query:text,mode,scope,sessions:scope.sessions,start:scope.start,end:scope.end,limit:40})
      setResults(data.rows||[])
      // A common short word can match hundreds of thousands of chunks; the
      // backend stops counting early and reports a lower bound.
      const count=data.total_partial?`至少 ${data.total||0} 个相关片段`:`共 ${data.total||0} 个相关片段`
      setNotice([data.notice,count].filter(Boolean).join(' · '))
    }catch(error){setNotice((error as Error).message)}finally{setSearching(false)}
  }
  const sessionsTotal=Number(job.total||0),sessionsDone=Number(job.position||0)
  const progress=job.phase==='completed'?100:(sessionsTotal?Math.round(sessionsDone/sessionsTotal*100):8)
  return <div className="p-5 space-y-4">
    <div className="grid gap-3 md:grid-cols-4">
      {[['消息片段',Number(index.chunks||0).toLocaleString()],['覆盖消息',Number(index.messages||0).toLocaleString()],
        ['已索引会话',Number(index.sessions||0).toLocaleString()],['索引体积',formatSize(index.size)]].map(([label,value])=>
        <div key={label as string} className="rounded-xl bg-black/[0.03] dark:bg-white/[0.04] px-3.5 py-2.5">
          <p className="text-[11px] text-muted-foreground">{label}</p>
          <p className="text-[17px] font-semibold mt-0.5">{value}</p>
        </div>)}
    </div>
    <div className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3.5 space-y-3">
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2 text-[13px] font-medium"><Database className="w-4 h-4 text-primary"/>知识库索引</div>
        <Badge variant={job.running?'default':'secondary'} className="rounded-full">{job.running?'进行中':job.phase==='paused'?'已暂停':job.phase==='failed'?'上次失败':'就绪'}</Badge>
      </div>
      <ScopePicker catalog={catalog} scope={scope} onChange={setScope} rangeLabelText="检索时间范围"/>
      {job.running&&<div className="space-y-1.5">
        <Progress value={progress} shimmer/>
        <p className="text-[11.5px] text-muted-foreground">{job.message||'正在建立索引'} · 会话 {sessionsDone}/{sessionsTotal} · 已处理 {Number(job.messages||0).toLocaleString()} 条消息 · 新增 {Number(job.chunks||0).toLocaleString()} 个片段</p>
      </div>}
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" className="rounded-full" disabled={busy||job.running} onClick={()=>void start(false)}><DownloadCloud className="w-3.5 h-3.5 mr-1.5"/>增量索引</Button>
        {job.running?<Button size="sm" variant="outline" className="rounded-full" onClick={()=>void pause()}><Pause className="w-3.5 h-3.5 mr-1.5"/>暂停</Button>
          :job.phase==='paused'&&<Button size="sm" variant="outline" className="rounded-full" onClick={()=>void resume()}><Play className="w-3.5 h-3.5 mr-1.5"/>继续</Button>}
        <Button size="sm" variant="outline" className="rounded-full" disabled={busy||job.running} onClick={()=>void start(true)}><RotateCcw className="w-3.5 h-3.5 mr-1.5"/>重建</Button>
        <span className="text-[11.5px] text-muted-foreground">索引在本机进行，不联网发送聊天内容。</span>
      </div>
      {job.running&&job.session&&<p className="text-[11.5px] text-muted-foreground">当前会话：{job.display||job.session}</p>}
    </div>
    <div className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3.5 space-y-3">
      <div className="flex items-center gap-2 flex-wrap">
        <div className="flex items-center gap-2 text-[13px] font-medium mr-auto"><Search className="w-4 h-4 text-primary"/>检索</div>
        <div className="flex rounded-full bg-black/[0.04] dark:bg-white/[0.06] p-0.5">
          {([['hybrid','混合'],['keyword','关键词'],['semantic','语义']] as const).map(([id,label])=>
            <button key={id} type="button" onClick={()=>setMode(id)} className={`px-2.5 py-1 rounded-full text-[11.5px] ${mode===id?'bg-primary text-primary-foreground':'text-muted-foreground'}`}>{label}</button>)}
        </div>
      </div>
      <div className="flex gap-2">
        <Input value={query} onChange={event=>setQuery(event.target.value)} placeholder="搜索关键词、话题或自然语言问题" className="text-[13px]" onKeyDown={event=>{if(event.key==='Enter')void search()}}/>
        <Button size="sm" className="rounded-full" disabled={searching||!query.trim()} onClick={()=>void search()}>{searching?<Sparkles className="w-3.5 h-3.5 animate-pulse"/>:'搜索'}</Button>
      </div>
      {notice&&<p className="text-[11.5px] text-muted-foreground">{notice}</p>}
      <div className="space-y-2 max-h-[420px] overflow-y-auto">
        {results.map((row:any,index:number)=>{
          const anchor=anchorOf(row)
          const body=<>
            <div className="flex items-center gap-2 text-[11px] text-muted-foreground">
              <span className="text-primary font-medium">{row.name||row.display}</span>
              <span>{row.start_label||formatTime(row.start_time)}</span>
              <span className="truncate">{row.senders}</span>
              <span className="ml-auto shrink-0">{row.msg_count} 条{anchor?' · 点击定位':''}</span>
            </div>
            <p className="text-[12.5px] mt-1 whitespace-pre-wrap line-clamp-4">{row.excerpt}</p>
          </>
          return anchor&&onLocateMessage
            ?<button key={(row.chunk_id||index)+'-'+index} type="button" onClick={()=>onLocateMessage(anchor)}
              className="block w-full text-left rounded-lg bg-black/[0.025] dark:bg-white/[0.04] px-3 py-2 hover:bg-black/[0.05] dark:hover:bg-white/[0.07] transition-colors">{body}</button>
            :<div key={(row.chunk_id||index)+'-'+index} className="rounded-lg bg-black/[0.025] dark:bg-white/[0.04] px-3 py-2">{body}</div>
        })}
        {!results.length&&<p className="py-8 text-center text-[12px] text-muted-foreground">输入内容后搜索；语义检索需要配置嵌入模型。</p>}
      </div>
    </div>
  </div>
}
