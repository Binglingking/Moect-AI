import type {ReactNode} from 'react'
import {ExternalLink} from 'lucide-react'
import {formatBeijing} from '../../lib/time'

type Cite=(index:number)=>void

/**
 * Render one line of model output. "片段 N" references become buttons when the
 * citation exists, so a claim in the answer leads straight to the message that
 * supports it instead of forcing the user to scroll the evidence list.
 */
function inline(text:string,keyPrefix:string,cite?:Cite,known?:Set<number>):ReactNode{
  const parts=text.split(/(\*\*[^*]+\*\*|`[^`]+`|片段\s*\d+)/g).filter(Boolean)
  return <>{parts.map((part,index)=>{
    const key=keyPrefix+index
    const match=/^片段\s*(\d+)$/.exec(part)
    if(match&&cite&&(!known||known.has(Number(match[1])))){
      const number=Number(match[1])
      return <button key={key} type="button" onClick={()=>cite(number)}
        title={`定位到片段 ${number} 的原始消息`}
        className="text-primary underline decoration-primary/30 underline-offset-2 hover:decoration-primary rounded">{part}</button>
    }
    if(part.startsWith('**')&&part.endsWith('**'))return <strong key={key}>{part.slice(2,-2)}</strong>
    if(part.startsWith('`')&&part.endsWith('`'))return <code key={key} className="px-1 py-0.5 rounded bg-black/[0.06] dark:bg-white/[0.1] text-[12.5px]">{part.slice(1,-1)}</code>
    return <span key={key}>{part}</span>
  })}</>
}

/**
 * Minimal Markdown renderer for model output; never injects raw HTML.
 * `onCite` receives the anchor for a "片段 N" reference so the prose itself
 * can jump to the quoted message; numbered citations that do not exist stay
 * plain text instead of becoming dead links.
 */
export function Markdown({text,citations,onCite}:{text:string;citations?:any[];
  onCite?:(anchor:any)=>void}){
  const byIndex=new Map<number,any>()
  for(const row of citations||[]){
    const index=Number(row.index)
    const anchor=anchorOf(row)
    if(Number.isFinite(index)&&anchor)byIndex.set(index,anchor)
  }
  const cite=(index:number)=>{const anchor=byIndex.get(index);if(anchor)onCite?.(anchor)}
  const known=new Set(byIndex.keys())
  const lines=(text||'').split('\n'),out:ReactNode[]=[],list:ReactNode[]=[]
  const flush=()=>{if(list.length){out.push(<ul key={'ul'+out.length} className="list-disc pl-5 space-y-1">{list.splice(0)}</ul>)}}
  lines.forEach((line,index)=>{
    const trimmed=line.trim()
    if(/^#{1,6}\s/.test(trimmed)){
      flush()
      const level=(trimmed.match(/^#+/)||['#'])[0].length
      const label=trimmed.replace(/^#+\s*/,'')
      const size=level<=1?'text-[17px] font-semibold':level===2?'text-[15px] font-semibold mt-3':level===3?'text-[14px] font-semibold mt-2':'text-[13.5px] font-medium'
      out.push(<p key={index} className={size+' text-foreground'}>{inline(label,'h'+index,cite,known)}</p>)
    }else if(/^[-*]\s/.test(trimmed)){
      list.push(<li key={index}>{inline(trimmed.replace(/^[-*]\s/,''),'l'+index,cite,known)}</li>)
    }else if(trimmed.startsWith('>')){
      flush()
      out.push(<blockquote key={index} className="border-l-2 border-primary/40 pl-3 text-muted-foreground">{inline(trimmed.replace(/^>\s?/,''),'q'+index,cite,known)}</blockquote>)
    }else if(trimmed==='---'){
      flush();out.push(<hr key={index} className="border-black/[0.06] dark:border-white/[0.08]"/>)
    }else if(trimmed.startsWith('|')){
      flush()
      const cells=trimmed.replace(/^\||\|$/g,'').split('|').map(cell=>cell.trim())
      if(!cells.every(cell=>/^:?-+:?$/.test(cell)))
        out.push(<div key={index} className="flex gap-2 text-[12.5px] border-b border-black/[0.05] dark:border-white/[0.06] py-1">{cells.map((cell,cellIndex)=><span key={cellIndex} className="flex-1 min-w-0 truncate">{inline(cell,'t'+index+'_'+cellIndex,cite,known)}</span>)}</div>)
    }else if(trimmed){
      flush()
      out.push(<p key={index}>{inline(trimmed,'p'+index,cite,known)}</p>)
    }else{
      flush()
    }
  })
  flush()
  return <div className="text-[13.5px] leading-[1.75] space-y-1.5">{out}</div>
}

export type Anchorable={session?:string;display?:string;name?:string;local_id?:number;
  shard?:number;time?:number;msgTime?:number;anchor?:any;anchors?:any[]}

/** The anchor to jump to for one row: its first quoted message. */
export function anchorOf(row:any):any|null{
  if(!row)return null
  const direct=row.anchor||row
  if(direct?.session&&direct?.local_id)return direct
  const first=(row.anchors||[])[0]
  if(first?.session&&first?.local_id)return first
  const msg=(row.msg_ids||[])[0]
  if(row.session&&msg?.local_id)return {...msg,session:row.session,display:row.display||row.name}
  return null
}

/**
 * Cited messages, each one a button that opens the conversation at that line.
 * Rows without a resolvable message stay visible but are not clickable, so a
 * chunk from an older index never looks like a dead link.
 */
export function CitationList({citations,onOpen,onLocate,defaultOpen=false,compact=false}:{
  citations:any[];onOpen?:(row:any)=>void;onLocate?:(anchor:any)=>void;
  defaultOpen?:boolean;compact?:boolean}){
  if(!citations?.length)return null
  return <details open={defaultOpen} className={compact?'rounded-xl bg-black/[0.03] dark:bg-white/[0.04] px-3 py-2'
    :'mt-2 rounded-xl bg-black/[0.03] dark:bg-white/[0.04] px-3 py-2'}>
    <summary className="cursor-pointer text-[12px] text-muted-foreground select-none">原始消息依据 · {citations.length} 条</summary>
    <div className="mt-2 space-y-1.5">
      {citations.map((row,index)=>{
        const anchor=anchorOf(row)
        const label=row.index?String(row.index):''
        const title=[row.name||row.display,row.start_label||formatBeijing(row.start_time),row.senders].filter(Boolean).join(' · ')
        return <button key={(row.chunk_id||row.index||index)+'-'+index} type="button"
          disabled={!anchor&&!onOpen}
          aria-label={anchor?`定位到 ${row.name||row.display} 的原始消息`:undefined}
          onClick={()=>{if(anchor)onLocate?.(anchor);else onOpen?.(row)}}
          className="block w-full text-left rounded-lg px-2 py-1.5 hover:bg-black/[0.04] dark:hover:bg-white/[0.06] disabled:cursor-default disabled:hover:bg-transparent group">
          <span className="text-[11px] text-primary inline-flex items-center gap-1">
            {label?`片段 ${label}`:'来源'} · {row.name||row.display}
            {!!anchor&&<ExternalLink className="w-3 h-3 opacity-40 group-hover:opacity-100"/>}
          </span>
          <span className="text-[11px] text-muted-foreground ml-1.5">{row.senders}</span>
          {!!(row.start_label||row.start_time)&&<span className="text-[11px] text-muted-foreground ml-1.5">{row.start_label||formatBeijing(row.start_time)}</span>}
          <p className="text-[12px] text-muted-foreground line-clamp-2 mt-0.5" title={title}>{row.excerpt}</p>
        </button>
      })}
    </div>
  </details>
}
