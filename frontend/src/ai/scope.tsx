import {useMemo,useState} from 'react'
import {CalendarRange,Search,Users,UserRound,X} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {Input} from '@/components/ui/input'
import {DateRangePicker} from '@/components/ui/date-range-picker'
import {formatBeijing,fromRangeValue,toRangeValue,rangeLabel,fullRangeLabel} from '../../lib/time'

export type Scope={sessions:string[];names:string[];start?:number;end?:number}

export const emptyScope:Scope={sessions:[],names:[]}

export type CatalogRow={session:string;display:string;is_group:boolean;category?:string}

export const formatTime=formatBeijing
export {rangeLabel,fullRangeLabel}

export function formatSize(bytes?:number){
  const value=bytes||0
  if(value<1024)return value+' B'
  if(value<1024*1024)return (value/1024).toFixed(1)+' KB'
  if(value<1024*1024*1024)return (value/1024/1024).toFixed(1)+' MB'
  return (value/1024/1024/1024).toFixed(2)+' GB'
}

export function ScopePicker({catalog,scope,onChange,rangeLabelText='时间范围'}:{
  catalog:CatalogRow[];scope:Scope;onChange:(scope:Scope)=>void;rangeLabelText?:string}){
  const [query,setQuery]=useState(''),[open,setOpen]=useState(false)
  const rows=useMemo(()=>{
    const needle=query.trim().toLowerCase()
    const filtered=needle?catalog.filter(row=>row.display.toLowerCase().includes(needle)||row.session.toLowerCase().includes(needle)):catalog
    return filtered.slice(0,200)
  },[catalog,query])
  const chosen=new Set(scope.sessions)
  const invalid=!!(scope.start&&scope.end&&scope.start>scope.end)
  const toggle=(row:CatalogRow)=>{
    const next=new Set(chosen)
    if(next.has(row.session))next.delete(row.session);else next.add(row.session)
    const names=[...next].map(id=>catalog.find(item=>item.session===id)?.display||id)
    onChange({...scope,sessions:[...next],names})
  }
  const label=scope.names.length?(scope.names.length===1?scope.names[0]:`已选 ${scope.names.length} 个会话`):'全部聊天记录'
  const hasRange=!!(scope.start||scope.end)
  return <div className="space-y-2">
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant={open?'default':'outline'} className="rounded-full max-w-[320px]" onClick={()=>setOpen(!open)} aria-expanded={open}>
        {scope.sessions.length===1&&!catalog.find(row=>row.session===scope.sessions[0])?.is_group?<UserRound className="w-3.5 h-3.5 mr-1.5"/>:<Users className="w-3.5 h-3.5 mr-1.5"/>}
        <span className="truncate">{label}</span>
      </Button>
      {!!scope.sessions.length&&<Button size="sm" variant="ghost" className="rounded-full text-muted-foreground"
        onClick={()=>onChange({...scope,sessions:[],names:[]})}><X className="w-3.5 h-3.5 mr-1"/>清空会话</Button>}
      <span className="text-[11px] text-muted-foreground">{scope.sessions.length?`已选 ${scope.sessions.length}`:'全部'}</span>
      <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground"><CalendarRange className="w-3.5 h-3.5"/>{rangeLabelText}</span>
      <DateRangePicker
        startTime={toRangeValue(scope.start)}
        endTime={toRangeValue(scope.end)}
        onChange={(start,end)=>onChange({...scope,start:fromRangeValue(start,'start'),end:fromRangeValue(end,'end')})}
        emptyLabel="全部时间（不限制）"/>
      {hasRange&&<Button size="sm" variant="ghost" className="rounded-full text-muted-foreground"
        onClick={()=>onChange({...scope,start:undefined,end:undefined})}><X className="w-3.5 h-3.5 mr-1"/>清除时间</Button>}
      {!hasRange&&<span className="text-[11px] text-muted-foreground">未选时间时覆盖全部记录</span>}
      {invalid&&<p className="text-[11.5px] text-red-600 dark:text-red-400">开始时间不能晚于结束时间</p>}
    </div>
    {open&&<div className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] overflow-hidden">
      <div className="flex items-center gap-2 px-3 py-2 border-b border-black/[0.05] dark:border-white/[0.06]">
        <Search className="w-4 h-4 text-muted-foreground"/>
        <Input value={query} onChange={event=>setQuery(event.target.value)} placeholder="搜索联系人或群聊" className="h-7 border-0 shadow-none px-0 focus-visible:ring-0"/>
        <span className="text-[11px] text-muted-foreground shrink-0">{rows.length} 项</span>
        <button type="button" className="text-[11px] text-primary shrink-0"
          onClick={()=>onChange({...scope,sessions:rows.map(row=>row.session),names:rows.map(row=>row.display)})}>全选</button>
      </div>
      <div className="max-h-64 overflow-y-auto p-1.5 space-y-0.5">
        {rows.map(row=><label key={row.session} className="flex items-center gap-2 rounded-lg px-2 py-1.5 hover:bg-black/[0.04] dark:hover:bg-white/[0.06] cursor-pointer text-[12.5px]">
          <input type="checkbox" checked={chosen.has(row.session)} onChange={()=>toggle(row)}/>
          {row.is_group?<Users className="w-3.5 h-3.5 text-muted-foreground shrink-0"/>:<UserRound className="w-3.5 h-3.5 text-muted-foreground shrink-0"/>}
          <span className="truncate">{row.display}</span>
        </label>)}
        {!rows.length&&<p className="px-3 py-5 text-center text-[12px] text-muted-foreground">没有匹配的会话</p>}
      </div>
    </div>}
    {!catalog.length&&<p className="text-[12px] text-muted-foreground">尚未加载会话，请先连接微信或打开备份。</p>}
  </div>
}
