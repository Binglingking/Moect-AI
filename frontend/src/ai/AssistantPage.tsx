import {useCallback,useEffect,useRef,useState} from 'react'
import {Bot,MessageSquarePlus,Plus,Send,Trash2,UserRound,Wrench} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {Badge} from '@/components/ui/badge'
import {Textarea} from '@/components/ui/textarea'
import {Dialog,DialogContent,DialogTitle} from '@/components/ui/dialog'
import {toast} from '@/components/ui/toast'
import {call} from '../native'
import {ScopePicker,emptyScope,formatTime,type CatalogRow,type Scope} from './scope'
import {CitationList,Markdown} from './Markdown'

type Props={catalog:CatalogRow[];aiState:any;onOpenSettings:()=>void;
  onLocateMessage?:(anchor:any)=>void}

export function AssistantPage({catalog,aiState,onOpenSettings,onLocateMessage}:Props){
  const [scope,setScope]=useState<Scope>(emptyScope)
  const [conversations,setConversations]=useState<any[]>([])
  const [conversationId,setConversationId]=useState('')
  const [turns,setTurns]=useState<any[]>([])
  const [question,setQuestion]=useState('')
  const [busy,setBusy]=useState(false),[notice,setNotice]=useState('')
  const [confirmDelete,setConfirmDelete]=useState<any>(null)
  const endRef=useRef<HTMLDivElement|null>(null)
  const model=aiState?.model
  const indexed=Number(aiState?.messages||0)>0

  const loadConversations=useCallback(async()=>{
    try{const data=await call('ai_conversations');setConversations(data.conversations||[])}catch(error){setNotice((error as Error).message)}
  },[])

  useEffect(()=>{void loadConversations()},[loadConversations])
  useEffect(()=>{endRef.current?.scrollIntoView({block:'end'})},[turns,busy])

  const openConversation=async(id:string)=>{
    setConversationId(id);setNotice('')
    try{
      const data=await call('ai_conversation',{id})
      setTurns(data.turns||[])
      // Prefer the scope saved with the conversation: the list entry may have
      // been refreshed away, and an empty history is a valid state.
      const saved=data.scope||conversations.find(row=>row.id===id)?.scope
      if(saved?.sessions)setScope({sessions:saved.sessions||[],names:saved.names||[],start:saved.start,end:saved.end})
      if(!(data.turns||[]).length)setNotice('这条对话还没有消息，可以直接在下方提问。')
    }catch(error){
      setConversationId('');setTurns([])
      toast.error('对话读取失败',{description:(error as Error).message})
    }
  }

  const startNew=async()=>{
    try{
      const created=await call('ai_conversation_new',{title:'新对话',scope})
      setConversationId(created.id);setTurns([]);setNotice('')
      await loadConversations()
    }catch(error){toast.error('无法新建对话',{description:(error as Error).message})}
  }

  const send=async()=>{
    const text=question.trim()
    if(!text||busy)return
    if(!model){setNotice('请先在 AI 设置中配置并启用模型。');return}
    setBusy(true);setNotice('')
    setTurns(previous=>[...previous,{role:'user',content:text,created_at:Math.floor(Date.now()/1000)}])
    setQuestion('')
    try{
      const result=await call('ai_ask',{question:text,conversation_id:conversationId,scope})
      setConversationId(result.conversation_id)
      setTurns(previous=>[...previous,{role:'assistant',content:result.answer,citations:result.citations,
        created_at:Math.floor(Date.now()/1000),model:result.model?.name}])
      if(result.notice)setNotice(result.notice)
      await loadConversations()
    }catch(error){
      setNotice((error as Error).message)
      setTurns(previous=>previous.slice(0,-1))
      setQuestion(text)
    }finally{setBusy(false)}
  }

  const remove=async()=>{
    if(!confirmDelete)return
    try{
      await call('ai_conversation_delete',{id:confirmDelete.id})
      if(confirmDelete.id===conversationId){setConversationId('');setTurns([])}
      setConfirmDelete(null);await loadConversations()
    }catch(error){toast.error('删除失败',{description:(error as Error).message})}
  }

  return <div className="h-full flex min-h-0">
    <aside className="w-[228px] shrink-0 border-r border-black/[0.06] dark:border-white/[0.06] flex flex-col">
      <div className="p-2.5"><Button size="sm" variant="outline" className="w-full rounded-full" onClick={()=>void startNew()}><Plus className="w-3.5 h-3.5 mr-1.5"/>新建对话</Button></div>
      <div className="flex-1 overflow-y-auto px-2 pb-2 space-y-0.5">
        {conversations.map(row=><div key={row.id} className={`group flex items-center gap-1 rounded-lg px-2 py-1.5 cursor-pointer ${row.id===conversationId?'bg-primary/10 text-primary':'hover:bg-black/[0.04] dark:hover:bg-white/[0.05]'}`} onClick={()=>void openConversation(row.id)}>
          <MessageSquarePlus className="w-3.5 h-3.5 shrink-0 opacity-60"/>
          <span className="flex-1 min-w-0 truncate text-[12.5px]">{row.title}</span>
          <button type="button" aria-label={'删除对话 '+row.title} className="opacity-0 group-hover:opacity-70 hover:opacity-100 text-muted-foreground" onClick={event=>{event.stopPropagation();setConfirmDelete(row)}}><Trash2 className="w-3.5 h-3.5"/></button>
        </div>)}
        {!conversations.length&&<p className="px-2 py-6 text-center text-[12px] text-muted-foreground">还没有对话记录</p>}
      </div>
    </aside>
    <section className="flex-1 min-w-0 flex flex-col">
      <div className="px-4 py-2.5 border-b border-black/[0.06] dark:border-white/[0.06] space-y-2">
        <ScopePicker catalog={catalog} scope={scope} onChange={setScope}/>
        <div className="flex items-center gap-2 text-[11.5px] text-muted-foreground flex-wrap">
          <Badge variant="secondary" className="rounded-full">{model?`${model.name} · ${model.model}`:'未配置模型'}</Badge>
          <span>{aiState?.local_only?'仅本地处理':'云端已授权'}</span>
          <span>· 已索引 {Number(aiState?.messages||0).toLocaleString()} 条消息</span>
          {!indexed&&<button type="button" className="text-primary inline-flex items-center gap-1" onClick={onOpenSettings}><Wrench className="w-3 h-3"/>先建立知识库索引</button>}
        </div>
      </div>
      <div className="flex-1 overflow-y-auto px-4 py-4 space-y-4">
        {!turns.length&&<div className="h-full flex flex-col items-center justify-center text-center gap-2">
          <Bot className="w-9 h-9 text-muted-foreground/25"/>
          <p className="text-[13px] font-medium text-foreground">向聊天记录提问</p>
          <p className="text-[12px] text-muted-foreground max-w-md leading-relaxed">回答只依据本地检索到的真实消息，并给出来源片段。可先在上方选择联系人、单个或多个群聊与起止时间；不选时间时检索全部历史。</p>
          <div className="flex flex-wrap justify-center gap-1.5 mt-1 max-w-lg">
            {['这周群里讨论了哪些重点？','有哪些待办没有落实？','谁提到了合作或报价？'].map(item=><button key={item} type="button" className="text-[11.5px] px-2.5 py-1 rounded-full border border-black/[0.08] dark:border-white/[0.12] hover:bg-black/[0.04] dark:hover:bg-white/[0.06]" onClick={()=>setQuestion(item)}>{item}</button>)}
          </div>
        </div>}
        {turns.map((turn,index)=>turn.role==='user'
          ?<div key={index} className="flex gap-2 justify-end"><div className="max-w-[75%] rounded-2xl rounded-br-md bg-primary text-primary-foreground px-3.5 py-2 text-[13.5px] whitespace-pre-wrap">{turn.content}</div><UserRound className="w-6 h-6 shrink-0 text-muted-foreground/50 mt-1"/></div>
          :<div key={index} className="flex gap-2"><Bot className="w-6 h-6 shrink-0 text-primary/70 mt-1"/><div className="max-w-[85%] min-w-0 rounded-2xl rounded-bl-md bg-black/[0.035] dark:bg-white/[0.05] px-3.5 py-2">
            <Markdown text={turn.content} citations={turn.citations} onCite={onLocateMessage}/>
            <CitationList citations={turn.citations||[]} onLocate={onLocateMessage}/>
            <div className="mt-1 text-[10.5px] text-muted-foreground/70">{turn.model?turn.model+' · ':''}{formatTime(turn.created_at)}</div>
          </div></div>)}
        {busy&&<div className="flex items-center gap-2 text-[12px] text-muted-foreground"><Bot className="w-4 h-4 animate-pulse"/>正在检索聊天记录并生成回答…</div>}
        {notice&&<p className="text-[12px] text-amber-600 dark:text-amber-400">{notice}</p>}
        <div ref={endRef}/>
      </div>
      <div className="p-3 border-t border-black/[0.06] dark:border-white/[0.06]">
        <div className="flex items-end gap-2">
          <Textarea value={question} onChange={event=>setQuestion(event.target.value)} placeholder="针对所选聊天记录提问，Enter 发送，Shift+Enter 换行"
            className="min-h-[42px] max-h-32 resize-none text-[13.5px]" onKeyDown={event=>{
              if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();void send()}
            }}/>
          <Button className="rounded-full h-[42px] px-4" disabled={busy||!question.trim()} onClick={()=>void send()}>{busy?'生成中':'发送'}<Send className="w-3.5 h-3.5 ml-1.5"/></Button>
        </div>
      </div>
    </section>
    <Dialog open={!!confirmDelete} onOpenChange={open=>{if(!open)setConfirmDelete(null)}}>
      <DialogContent className="max-w-sm p-6 space-y-3">
        <DialogTitle>删除这条对话？</DialogTitle>
        <p className="text-[13px] text-muted-foreground">将删除「{confirmDelete?.title}」的全部轮次。知识库索引和聊天记录不受影响。</p>
        <div className="flex justify-end gap-2"><Button variant="ghost" className="rounded-full" onClick={()=>setConfirmDelete(null)}>取消</Button><Button className="rounded-full" onClick={()=>void remove()}>删除</Button></div>
      </DialogContent>
    </Dialog>
  </div>
}
