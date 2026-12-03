import {useCallback,useEffect,useState} from 'react'
import {Bot,Database,FileText,LineChart,Settings2} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {Loader} from '@/components/ui/loader'
import {call} from './native'
import {AssistantPage} from './ai/AssistantPage'
import {KnowledgePage} from './ai/KnowledgePage'
import {AnalysisPage} from './ai/AnalysisPage'
import {ReportsPage} from './ai/ReportsPage'
import {AiSettingsPage} from './ai/AiSettingsPage'
import type {CatalogRow} from './ai/scope'

const tabs=[['assistant','AI 助手',Bot],['knowledge','知识库',Database],['analysis','聊天分析',LineChart],['reports','智能报告',FileText],['settings','AI 设置',Settings2]] as const

export function AiPage({aiSummary,onRefreshState,onLocateMessage}:{
  aiSummary:any;onRefreshState:()=>void;onLocateMessage?:(anchor:any)=>void}){
  const [tab,setTab]=useState<'assistant'|'knowledge'|'analysis'|'reports'|'settings'>('assistant')
  // Once a page has been opened it stays mounted and is only hidden. Switching
  // tabs used to unmount it, discarding the analysis result, the report draft
  // and the knowledge-base search the user had just produced.
  const [visited,setVisited]=useState<Set<string>>(()=>new Set(['assistant']))
  const show=(id:any)=>{
    setTab(id)
    setVisited(previous=>previous.has(id)?previous:new Set(previous).add(id))
  }
  const [state,setState]=useState<any>(null),[catalog,setCatalog]=useState<CatalogRow[]>([])
  const [loading,setLoading]=useState(true),[error,setError]=useState('')
  const [catalogLoading,setCatalogLoading]=useState(true)
  const load=useCallback(async()=>{
    setError('')
    try{
      const data=await call('ai_state')
      setState(data)
    }catch(err){setError((err as Error).message)}finally{setLoading(false)}
  },[])
  // The conversation list can be slow on large accounts; fetching it in
  // parallel means the page paints immediately instead of waiting on it.
  const loadCatalog=useCallback(async()=>{
    try{
      const data=await call('ai_catalog')
      setCatalog(data.catalog||[])
    }catch{/* keep the page usable with an empty picker */}
    finally{setCatalogLoading(false)}
  },[])
  useEffect(()=>{void load()},[load])
  useEffect(()=>{void loadCatalog()},[loadCatalog])
  const refresh=useCallback(()=>{void load();onRefreshState()},[load,onRefreshState])
  if(loading)return <div className="h-full grid place-items-center"><Loader size={22}/></div>
  if(error)return <div className="h-full grid place-items-center text-center px-6">
    <div className="space-y-2"><p className="text-[13px] font-medium">AI 功能暂不可用</p><p className="text-[12px] text-muted-foreground max-w-md leading-relaxed">{error}</p>
      <p className="text-[11.5px] text-muted-foreground">原版会话、导出和任务功能不受影响。</p>
      <Button size="sm" variant="outline" className="rounded-full" onClick={()=>void load()}>重试</Button></div>
  </div>
  // Normalise into one shape: ``model`` is the active model, ``local_only`` a
  // boolean, so pages never have to know the raw config layout.
  const config=state?.model||aiSummary?.model||{}
  const active=(config.models||[]).find((row:any)=>row.id===config.active_model)||aiSummary?.model||null
  const summary={...aiSummary,...(state||{}),
    model:active,
    model_config:config,
    index:state?.index||{chunks:aiSummary?.chunks||0,messages:aiSummary?.messages||0},
    privacy:state?.privacy||{local_only:true,cloud_enabled:false},
    local_only:state?.privacy?.local_only??aiSummary?.local_only??true,
    messages:state?.index?.messages??aiSummary?.messages??0,
    chunks:state?.index?.chunks??aiSummary?.chunks??0}
  return <div className="h-full flex flex-col min-h-0">
    <div className="flex items-center gap-1 px-5 pt-3 pb-0 border-b border-black/[0.06] dark:border-white/[0.06] shrink-0">
      {tabs.map(([id,label,Icon])=><button key={id} type="button" onClick={()=>show(id)} className={`px-3 py-2 text-[12.5px] rounded-t-lg border-b-2 -mb-px transition-colors ${tab===id?'border-primary text-primary font-medium':'border-transparent text-muted-foreground hover:text-foreground'}`}>
        <Icon className="w-3.5 h-3.5 inline mr-1.5"/>{label}
      </button>)}
      <span className="ml-auto text-[11px] text-muted-foreground pb-1.5">
        {catalogLoading?'正在读取会话列表…':'全部处理在本机完成'}
      </span>
    </div>
    <div className="flex-1 overflow-auto min-h-0">
      {visited.has('assistant')&&<div className={tab==='assistant'?'h-full min-h-0':'hidden'}>
        <AssistantPage catalog={catalog} aiState={summary} onOpenSettings={()=>show('settings')} onLocateMessage={onLocateMessage}/>
      </div>}
      {visited.has('knowledge')&&<div className={tab==='knowledge'?'':'hidden'}>
        <KnowledgePage catalog={catalog} aiState={summary} onRefresh={refresh} onLocateMessage={onLocateMessage}/>
      </div>}
      {visited.has('analysis')&&<div className={tab==='analysis'?'':'hidden'}>
        <AnalysisPage catalog={catalog} indexedMessages={summary.messages} activeModel={active} onLocateMessage={onLocateMessage}/>
      </div>}
      {visited.has('reports')&&<div className={tab==='reports'?'':'hidden'}>
        <ReportsPage catalog={catalog} onLocateMessage={onLocateMessage}/>
      </div>}
      {visited.has('settings')&&<div className={tab==='settings'?'':'hidden'}>
        <AiSettingsPage aiState={summary} onChanged={refresh}/>
      </div>}
    </div>
  </div>
}
