import {useCallback,useEffect,useState} from 'react'
import {FileText,Save,Sparkles} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {Badge} from '@/components/ui/badge'
import {Input} from '@/components/ui/input'
import {toast} from '@/components/ui/toast'
import {call} from '../native'
import {ScopePicker,emptyScope,formatSize,formatTime,type CatalogRow,type Scope} from './scope'
import {CitationList,Markdown} from './Markdown'

type Props={catalog:CatalogRow[];onLocateMessage?:(anchor:any)=>void}

const kinds=[['day','日报'],['week','周报'],['topic','专题']] as const

export function ReportsPage({catalog,onLocateMessage}:Props){
  const [scope,setScope]=useState<Scope>(emptyScope)
  const [kind,setKind]=useState<'day'|'week'|'topic'>('week')
  const [markdown,setMarkdown]=useState('')
  const [name,setName]=useState(''),[fmt,setFmt]=useState<'md'|'html'>('md')
  const [files,setFiles]=useState<any[]>([])
  const [busy,setBusy]=useState(false),[saving,setSaving]=useState(false)
  const [citations,setCitations]=useState<any[]>([])
  const loadFiles=useCallback(async()=>{
    try{const data=await call('ai_report_list');setFiles(data.reports||[])}catch{/* keep UI usable */}
  },[])
  useEffect(()=>{void loadFiles()},[loadFiles])
  const generate=async()=>{
    setBusy(true)
    try{
      const data=await call('ai_report_generate',{kind,scope})
      setMarkdown(data.markdown||'')
      setCitations(data.citations||[])
      setName(data.spec?.title||'聊天报告')
      if(data.note)toast.info('报告已生成',{description:data.note})
    }catch(error){toast.error('报告生成失败',{description:(error as Error).message})}finally{setBusy(false)}
  }
  const save=async()=>{
    if(!markdown.trim())return
    setSaving(true)
    try{
      const data=await call('ai_report_save',{markdown,name,format:fmt})
      toast.success('报告已保存',{description:data.files?.map((path:string)=>path.split(/[\\/]/).pop()).join('、')})
      await loadFiles()
    }catch(error){toast.error('保存失败',{description:(error as Error).message})}finally{setSaving(false)}
  }
  const openFile=async(file:any)=>{
    try{await call('ai_report_open',{name:file.name})}catch(error){toast.error('无法打开报告',{description:(error as Error).message})}
  }
  return <div className="p-5 space-y-4">
    <div className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3.5 space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex items-center gap-2 text-[13px] font-medium mr-auto"><FileText className="w-4 h-4 text-primary"/>智能报告</div>
        <div className="flex rounded-full bg-black/[0.04] dark:bg-white/[0.06] p-0.5">
          {kinds.map(([id,label])=><button key={id} type="button" onClick={()=>setKind(id)} className={`px-2.5 py-1 rounded-full text-[11.5px] ${kind===id?'bg-primary text-primary-foreground':'text-muted-foreground'}`}>{label}</button>)}
        </div>
        <Button size="sm" className="rounded-full" disabled={busy} onClick={()=>void generate()}><Sparkles className="w-3.5 h-3.5 mr-1.5"/>{busy?'生成中…':'生成报告'}</Button>
      </div>
      <ScopePicker catalog={catalog} scope={scope} onChange={setScope} rangeLabelText="报告时间范围"/>
      <p className="text-[11.5px] text-muted-foreground">未选择会话时覆盖全部记录；未选时间时：日报为今天、周报为本周、专题覆盖全部历史，也可自定义起止时间。</p>
    </div>
    <div className="grid gap-4 lg:grid-cols-[1fr_260px]">
      <div className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3.5 min-h-[300px]">
        {markdown?<Markdown text={markdown} citations={citations} onCite={onLocateMessage}/>:<div className="h-full py-16 text-center text-[12.5px] text-muted-foreground">生成后在此预览报告；可直接编辑后再保存。</div>}
        {!!citations.length&&<CitationList citations={citations} onLocate={onLocateMessage}/>}
        {markdown&&<div className="mt-3 pt-3 border-t border-black/[0.06] dark:border-white/[0.06] space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <Input value={name} onChange={event=>setName(event.target.value)} aria-label="报告名称" className="h-8 w-56 text-[12.5px]"/>
            <div className="flex rounded-full bg-black/[0.04] dark:bg-white/[0.06] p-0.5">
              {(['md','html'] as const).map(value=><button key={value} type="button" onClick={()=>setFmt(value)} className={`px-2.5 py-1 rounded-full text-[11.5px] ${fmt===value?'bg-primary text-primary-foreground':'text-muted-foreground'}`}>{value==='md'?'Markdown':'HTML'}</button>)}
            </div>
            <Button size="sm" variant="outline" className="rounded-full" disabled={saving} onClick={()=>void save()}><Save className="w-3.5 h-3.5 mr-1.5"/>{saving?'保存中':'保存'}</Button>
          </div>
          <details><summary className="cursor-pointer text-[11.5px] text-muted-foreground">编辑 Markdown 源文</summary>
            <textarea value={markdown} onChange={event=>setMarkdown(event.target.value)} className="mt-2 w-full h-48 rounded-lg border border-black/[0.08] dark:border-white/[0.1] bg-transparent p-2 text-[12px] font-mono"/>
          </details>
        </div>}
      </div>
      <div className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3.5">
        <div className="flex items-center justify-between mb-2"><p className="text-[12.5px] font-medium">已生成报告</p><Badge variant="secondary" className="rounded-full">{files.length}</Badge></div>
        <div className="space-y-1 max-h-[420px] overflow-y-auto">
          {files.map(file=><button key={file.name} type="button" onClick={()=>void openFile(file)} className="block w-full text-left rounded-lg px-2 py-1.5 hover:bg-black/[0.04] dark:hover:bg-white/[0.06]">
            <p className="text-[12px] truncate">{file.name}</p>
            <p className="text-[10.5px] text-muted-foreground">{formatTime(file.created_at)} · {formatSize(file.size)}</p>
          </button>)}
          {!files.length&&<p className="py-8 text-center text-[12px] text-muted-foreground">还没有保存的报告</p>}
        </div>
      </div>
    </div>
  </div>
}
