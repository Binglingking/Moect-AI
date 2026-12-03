"use client"

import React, { useState, useEffect, useRef } from "react"
import {LocalMediaPreview} from "@/src/LocalMediaPreview"
import {WeChatText} from "@/src/WeChatText"
import { motion, AnimatePresence } from "framer-motion"
import { Button } from "@/components/ui/button"
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar"
import { Badge } from "@/components/ui/badge"
import { Loader } from "@/components/ui/loader"
import {
  Calendar as CalendarIcon,
  Search,
  Users,
  User,
  RefreshCw,
  Download,
  X,
  ChevronLeft,
  ChevronRight,
} from "lucide-react"
import { cn } from "@/lib/utils"
import { call, nativeFetch as fetch } from "@/src/native"
import { DateRangePicker } from "@/components/ui/date-range-picker"
import { formatBeijing, fromRangeValue, toRangeValue } from "@/lib/time"
import { canLoadNextMessagePage } from "@/lib/message-preview-pagination"

interface MessagePreviewModalProps {
  open: boolean
  onClose: () => void
  chat: {
    type: 'group' | 'friend'
    id: string
    name: string
    peer: { chatType: number, peerUid: string }
  } | null
  onExport?: (peer: any, timeRange?: { startTime?: number, endTime?: number }) => void
  onRefresh?: () => Promise<boolean | void>
  refreshing?: boolean
  revision?: string
  /** Message to reveal and highlight when the modal was opened from a citation. */
  target?: {
    msgSeq?: number
    localId?: number
    shard?: number
    msgTime?: number
    page?: number
    label?: string
  } | null
}

interface Message {
  msgId: string
  msgSeq: number
  msgTime: number
  senderUid: string
  senderUin: string
  senderAvatar?: string
  richContent?: any
  isSystem?: boolean
  elements: any[]
  peerUin: string
  chatType: number
  sendType: number
  subMsgType: number
  sendMemberName?: string
  sendNickName?: string
}

interface MessagePreviewResponse {
  messages: Message[]
  totalCount: number
  currentPage: number
  totalPages: number
  hasNext: boolean
  fetchedAt: string
}

function marketFaceUrls(emojiId: string): { primary: string, fallback: string } | null {
  if (!/^[A-Za-z0-9_-]{2,}$/.test(emojiId)) return null
  const prefix = emojiId.slice(0, 2)
  const base = `https://gxh.vip.qq.com/club/item/parcel/item/${prefix}/${emojiId}/raw300`
  return { primary: `${base}.gif`, fallback: `${base}.png` }
}

function ForwardPreview({record,depth=0}:{record:any,depth?:number}) {
  const [expanded,setExpanded]=useState(false)
  const [visible,setVisible]=useState(50)
  const rows=Array.isArray(record?.messages)?record.messages:[]
  return <details className="mt-2 min-w-0 max-w-full [overflow-wrap:anywhere] rounded-xl border border-black/[0.06] dark:border-white/[0.08] bg-black/[0.02] dark:bg-white/[0.03] p-3" onToggle={e=>setExpanded(e.currentTarget.open)}>
    <summary className="cursor-pointer text-sm font-medium text-foreground select-none">{record.title||'转发的聊天记录'}<span className="ml-2 text-xs font-normal text-muted-foreground">{record.total??rows.length} 条 · 点击展开</span></summary>
    {expanded&&<div className="mt-3 space-y-3 max-h-[55vh] overflow-auto">
      {rows.slice(0,visible).map((message:any,index:number)=>message.kind==='system'||[10000,10002].includes(Number(message.type))?<div key={index} title={message.time_str} className="px-4 py-2 text-center text-xs text-muted-foreground/70 whitespace-pre-wrap [overflow-wrap:anywhere]">{message.text}</div>:<div key={index} className="border-t border-black/[0.04] dark:border-white/[0.06] pt-2">
        <div className="text-xs text-muted-foreground"><span className="font-medium text-foreground/80">{message.sender||'转发消息'}</span><span className="ml-2">{message.time_str}</span></div>
        {message.forward&&depth<6?<ForwardPreview record={message.forward} depth={depth+1}/>:<div className="mt-1 text-sm whitespace-pre-wrap [overflow-wrap:anywhere] text-foreground/80"><WeChatText text={message.text}/></div>}
        {(message.quote||message.extra?.reply)&&<div className="mt-1 pl-2 border-l-2 border-primary/30 text-xs text-muted-foreground">{(message.quote||message.extra.reply).sender}：<WeChatText text={(message.quote||message.extra.reply).text}/></div>}
      </div>)}
      {visible<rows.length&&<Button size="sm" variant="ghost" onClick={()=>setVisible(n=>n+50)}>再显示 50 条</Button>}
      {record.notice&&<p className="text-xs text-muted-foreground">{record.notice}</p>}
    </div>}
  </details>
}

export function MessagePreviewModal({ open, onClose, chat, onExport, onRefresh, refreshing=false, revision, target }: MessagePreviewModalProps) {
  const fetchGeneration=useRef(0),previousRevision=useRef(revision)
  const [messages, setMessages] = useState<Message[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [currentPage, setCurrentPage] = useState(1)
  const [totalPages, setTotalPages] = useState(1)
  const [totalCount, setTotalCount] = useState(0)
  const [hasNext, setHasNext] = useState(false)
  const [searchQuery, setSearchQuery] = useState("")
  const [startStamp, setStartStamp] = useState<number|undefined>(undefined)
  const [endStamp, setEndStamp] = useState<number|undefined>(undefined)
  const [timeRangeError, setTimeRangeError] = useState<string | null>(null)
  const [useStreamMode, setUseStreamMode] = useState(false)
  const [searchProgress, setSearchProgress] = useState("")
  const currentFilter = useRef<any>(null)
  // Citation jumps: scroll to the target message and flash it briefly so the
  // user can see exactly which line the AI quoted.
  const [highlightId, setHighlightId] = useState("")
  const listRef = useRef<HTMLDivElement>(null)
  const pendingJump = useRef<any>(null)
  
  const MESSAGES_PER_PAGE = 50
  
  const streamSearch = { searching: false, cancelSearch: () => {} };

  const validateTimeRange = (start: number|undefined, end: number|undefined): boolean => {
    if (start && end && end < start) {
      setTimeRangeError('结束时间不能早于开始时间')
      return false
    }
    setTimeRangeError(null)
    return true
  }

  const fetchMessages = async (page: number, filter?: any) => {
    if (!chat) return
    const generation=++fetchGeneration.current
    setLoading(true)
    setError(null)

    try {
      const finalFilter = { startTime:0, query:'', ...currentFilter.current, ...filter }
      currentFilter.current = finalFilter

      // Normal browsing stays clamped to "now", which keeps future-dated junk
      // out of the default view. A citation jump must not clamp: the page that
      // contains the quoted message was counted over the whole table.
      const outgoing=pendingJump.current ? finalFilter
        : {...finalFilter, endTime:finalFilter.endTime ?? Date.now()}
      const response = await fetch('/api/messages/fetch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ peer: chat.peer, page, limit: MESSAGES_PER_PAGE, filter: outgoing })
      })

      if (!response.ok) throw new Error(`HTTP error! status: ${response.status}`)
      const result = await response.json()
      if (!result.success) throw new Error(result.error?.message || '获取消息失败')

      const data: MessagePreviewResponse = result.data
      if(generation!==fetchGeneration.current)return
      setMessages(data.messages || [])
      setTotalCount(data.totalCount || 0)
      setTotalPages(data.totalPages || 1)
      setHasNext(data.hasNext || false)
    } catch (err) {
      if(generation!==fetchGeneration.current)return
      setError(err instanceof Error ? err.message : '获取消息失败')
    } finally {
      if(generation===fetchGeneration.current)setLoading(false)
    }
  }

  /**
   * Jump to the message a reply points at. A reply card stores only the quoted
   * message's server id, so the backend resolves it to a page first; without
   * this, clicking a quote did nothing at all.
   */
  const jumpToQuote=async(reply:any)=>{
    const serverId=String(reply?.server_id||reply?.serverId||'').trim()
    if(!serverId||!chat)return
    try{
      const target=await call('ai_locate_quote',{session:chat.peer.peerUid,server_id:serverId,
        time:Number(reply.create_time||reply.createTime||0)})
      setMessages([])
      setError(null)
      pendingJump.current={localId:target.local_id,msgSeq:target.local_id,shard:target.shard,
        msgTime:target.time||Number(reply.create_time||0)}
      setCurrentPage(target.page||1)
      await fetchMessages(target.page||1)
    }catch(error){
      setError((error as Error).message||'无法定位被引用的消息')
    }
  }

  const reloadCurrentMessages=()=>{
    setCurrentPage(1)
    void fetchMessages(1)
  }
  const refreshArchive=async()=>{
    const pending=await onRefresh?.()
    if(!pending)reloadCurrentMessages()
  }
  useEffect(()=>{
    if(previousRevision.current===revision)return
    previousRevision.current=revision
    if(open&&chat)reloadCurrentMessages()
  },[revision])

  const handleSearch = () => {
    if (!validateTimeRange(startStamp,endStamp)) return;
    setUseStreamMode(false);setCurrentPage(1);
    fetchMessages(1,{startTime:startStamp?startStamp*1000:0,endTime:endStamp?endStamp*1000:undefined,query:searchQuery.trim()});
  }

  const handleTimeRangeChange = () => {
    if (!validateTimeRange(startStamp, endStamp) || (!startStamp && !endStamp)) return
    const filter = {
      startTime: startStamp ? startStamp*1000 : 0,
      endTime: endStamp ? endStamp*1000 : undefined
    }
    setCurrentPage(1)
    setUseStreamMode(false)
    fetchMessages(1, filter)
  }
  
  const handleExportWithTimeRange = () => {
    if (!validateTimeRange(startStamp, endStamp)) return
    if (onExport && chat) {
      onExport(chat.peer, {
        startTime: startStamp || undefined,
        endTime: endStamp || undefined
      })
      onClose()
    }
  }

  const formatMessageElements = (elements: any[]): React.ReactNode[] => {
    if (!elements?.length) return [<span key="empty" className="text-muted-foreground/50 italic">无文本内容</span>]
    const nodes: React.ReactNode[] = []
    let hasContent = false
    for (let i = 0; i < elements.length; i++) {
      const el = elements[i]
      if (el.replyElement) {
        const replyText = el.replyElement.sourceMsgTextElems
          ?.map((e: any) => e.textElemContent || '').join('').trim()
          || el.replyElement.sourceMsgText || ''
        nodes.push(
          <span key={`reply-${i}`} className="inline-flex items-center gap-1 text-xs text-muted-foreground/60 bg-black/[0.04] dark:bg-white/[0.06] rounded px-1.5 py-0.5 mr-1 align-middle">
            <svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="shrink-0"><polyline points="9 17 4 12 9 7"/><path d="M20 18v-2a4 4 0 0 0-4-4H4"/></svg>
            {replyText ? <span className="truncate max-w-[120px]"><WeChatText text={replyText} links={false}/></span> : '回复'}
          </span>
        )
        hasContent = true
      } else if (el.textElement?.content) {
        const text = el.textElement.content as string
        nodes.push(<span key={`text-${i}`} className="whitespace-pre-wrap [overflow-wrap:anywhere]"><WeChatText text={text}/></span>)
        hasContent = true
      } else if (el.picElement) {
        const picUrl = el.picElement.originImageUrl || el.picElement.sourcePath || el.picElement.thumbPath || ''
        const w = el.picElement.picWidth || 200
        const h = el.picElement.picHeight || 200
        const displayW = Math.min(w, 200)
        const displayH = Math.round(displayW * (h / w))
        nodes.push(
          <span key={`pic-${i}`} className="inline-block align-middle my-0.5">
            <img
              src={picUrl}
              alt="图片"
              width={displayW}
              height={displayH}
              className="rounded-lg object-cover max-w-[200px] max-h-[150px] bg-muted"
              loading="lazy"
              onError={(e) => { (e.target as HTMLImageElement).style.display = 'none'; (e.target as HTMLImageElement).insertAdjacentHTML('afterend', '<span class="inline-flex items-center gap-1 text-xs text-muted-foreground/70">[\u56fe\u7247]</span>') }}
            />
          </span>
        )
        hasContent = true
      } else if (el.marketFaceElement) {
        const faceName = el.marketFaceElement.faceName || '表情'
        const emojiId = el.marketFaceElement.emojiId || ''
        const stickerUrls = marketFaceUrls(emojiId)
        if (stickerUrls) {
          nodes.push(
            <span key={`mface-${i}`} className="inline-block align-middle my-0.5">
              <img
                src={stickerUrls.primary}
                alt={faceName}
                className="w-16 h-16 object-contain"
                loading="lazy"
                onError={(e) => {
                  const image = e.currentTarget
                  if (image.dataset.fallbackTried !== 'true') {
                    image.dataset.fallbackTried = 'true'
                    image.src = stickerUrls.fallback
                    return
                  }
                  image.style.display = 'none'
                  const fallback = document.createElement('span')
                  fallback.className = 'text-muted-foreground/70 text-sm'
                  fallback.textContent = faceName
                  image.insertAdjacentElement('afterend', fallback)
                }}
              />
            </span>
          )
        } else {
          nodes.push(
            <span key={`mface-${i}`} className="text-muted-foreground/70 text-sm">{faceName}</span>
          )
        }
        hasContent = true
      } else if (el.faceElement) {
        const faceId = el.faceElement.faceIndex ?? el.faceElement.faceType ?? ''
        const qqFaceUrl = faceId ? `https://res.qlogo.cn/qqface/${faceId}/100` : ''
        if (qqFaceUrl && faceId) {
          nodes.push(
            <img key={`face-${i}`} src={qqFaceUrl} alt={`表情#${faceId}`} className="inline-block w-5 h-5 align-middle" loading="lazy" onError={(e) => { (e.target as HTMLImageElement).outerHTML = `<span class="text-muted-foreground/70">[\u8868\u60c5 #${faceId}]</span>` }} />
          )
        } else {
          nodes.push(
            <span key={`face-${i}`} className="text-muted-foreground/70">[表情{faceId ? ` #${faceId}` : ''}]</span>
          )
        }
        hasContent = true
      } else if (el.pttElement) {
        const duration = el.pttElement.duration ? `${el.pttElement.duration}"` : ''
        nodes.push(
          <span key={`ptt-${i}`} className="inline-flex items-center gap-1 text-xs text-muted-foreground/70 align-middle">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="shrink-0"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" x2="12" y1="19" y2="22"/></svg>
            语音{duration ? ` ${duration}` : ''}
          </span>
        )
        hasContent = true
      } else if (el.videoElement) {
        nodes.push(
          <span key={`video-${i}`} className="inline-flex items-center gap-1 text-xs text-muted-foreground/70 align-middle">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="shrink-0"><path d="m16 13 5.223 3.482a.5.5 0 0 0 .777-.416V7.87a.5.5 0 0 0-.752-.432L16 10.5"/><rect width="14" height="12" x="2" y="6" rx="2"/></svg>
            视频
          </span>
        )
        hasContent = true
      } else if (el.fileElement) {
        const fileName = el.fileElement.fileName || '文件'
        nodes.push(
          <span key={`file-${i}`} className="inline-flex items-center gap-1 text-xs text-muted-foreground/70 align-middle">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" className="shrink-0"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/></svg>
            {fileName}
          </span>
        )
        hasContent = true
      } else if (el.arkElement) {
        nodes.push(<span key={`ark-${i}`} className="text-muted-foreground/70">[卡片消息]</span>)
        hasContent = true
      } else if (el.grayTipElement) {
        const tip = el.grayTipElement.xmlElement?.content || el.grayTipElement.jsonGrayTipElement?.jsonStr || ''
        nodes.push(<span key={`tip-${i}`} className="text-muted-foreground/50 italic text-xs">{tip || '[系统提示]'}</span>)
        hasContent = true
      } else if (el.multiForwardMsgElement) {
        nodes.push(<span key={`fwd-${i}`} className="text-muted-foreground/70">[合并转发]</span>)
        hasContent = true
      } else if (el.faceBubbleElement) {
        const text = el.faceBubbleElement?.richNameElement?.textElement?.content || '表情气泡'
        nodes.push(<span key={`fb-${i}`} className="text-muted-foreground/70">[{text}]</span>)
        hasContent = true
      }
    }
    if (!hasContent) return [<span key="empty" className="text-muted-foreground/50 italic">无文本内容</span>]
    return nodes
  }

  useEffect(() => {
    if (open && chat) {
      setMessages([])
      setTotalPages(1)
      setTotalCount(0)
      setSearchQuery("")
      setStartStamp(undefined)
      setEndStamp(undefined)
      setTimeRangeError(null)
      setError(null)
      setHighlightId("")
      currentFilter.current=null
      const page=Math.max(1,Number(target?.page||1))
      setCurrentPage(page)
      pendingJump.current=target||null
      fetchMessages(page)
    }
    return ()=>{fetchGeneration.current++}
  }, [open, chat, target])

  // After a page arrives, locate the cited message. Matching by time first
  // avoids picking a row with the same local id from a different shard.
  useEffect(() => {
    const jump=pendingJump.current
    if(!jump||!messages.length)return
    const idOf=(msg:Message)=>String(msg.msgId)
    const sameTime=(msg:Message)=>jump.msgTime?Math.abs(msg.msgTime-jump.msgTime)<=1:true
    const found=messages.find(msg=>sameTime(msg)&&Number(msg.msgSeq)===Number(jump.localId))
      ||messages.find(msg=>Number(msg.msgSeq)===Number(jump.localId))
      ||messages.find(sameTime)
    if(!found)return
    pendingJump.current=null
    const token=idOf(found)
    setHighlightId(token)
    requestAnimationFrame(()=>{
      const node=listRef.current?.querySelector(`[data-msg-key="${CSS.escape(token)}"]`)
      node?.scrollIntoView({block:'center'})
      window.setTimeout(()=>setHighlightId(current=>current===token?'':current),2600)
    })
  }, [messages])

  /**
   * Issue #300: 这个预览弹窗本身是 framer-motion 自定义模态，z-index 在更外层 Radix
   * Dialog 之上，但 Radix 在它自己的 `<body>` 上挂了 `pointer-events: none` 来禁用底
   * 层交互。结果就是任务向导里的 Dialog 还开着时打开预览，预览本身和它 fixed 子树
   * 也被一起禁掉了点击。
   *
   * 这里在弹窗显示期间强制把 body 的 pointer-events 改回 auto。关闭时只在当前 body
   * 仍是我们写入的 `auto` 时才回写之前的值；如果其它来源（比如 Radix 关闭 wizard 时
   * 同步清掉了它自己的 lock）已经动过，我们就不再覆盖，避免把陈旧的 'none' 写回去
   * 把整页锁死（Codex review on PR #400）。
   */
  useEffect(() => {
    if (!open) return
    if (typeof document === 'undefined') return
    const body = document.body
    const previous = body.style.pointerEvents
    body.style.pointerEvents = 'auto'
    return () => {
      if (body.style.pointerEvents === 'auto') {
        body.style.pointerEvents = previous
      }
    }
  }, [open])

  // Intercept Escape key so it only closes the preview modal, not the
  // underlying Radix Dialog (TaskWizard). We capture in the capture phase
  // to beat Radix's own keydown listener.
  useEffect(() => {
    if (!open) return
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (document.querySelector('dialog[open]')) return
        e.stopPropagation()
        e.preventDefault()
        onClose()
      }
    }
    document.addEventListener('keydown', handler, true)
    return () => document.removeEventListener('keydown', handler, true)
  }, [open, onClose])

  if (!chat) return null

  return (
    <AnimatePresence>
      {open && (
      <>
      {/* Backdrop */}
      <motion.div
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        transition={{ duration: 0.15 }}
        className="fixed inset-0 bg-background/80 z-[110]"
        onClick={onClose}
      />

      {/* Fullscreen modal */}
      <motion.div
        initial={{ opacity: 0, scale: 0.97, y: 8 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.97, y: 8 }}
        transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
        className="fixed inset-x-4 top-14 bottom-4 z-[111] flex flex-col bg-card rounded-2xl shadow-[0_24px_80px_rgba(0,0,0,0.12)] dark:shadow-[0_24px_80px_rgba(0,0,0,0.4)] overflow-hidden"
      >
        {/* Header */}
        <div className="px-6 py-4 flex items-center justify-between flex-shrink-0">
          <div className="flex items-center gap-3">
            <Avatar className="w-10 h-10 rounded-full">
              <AvatarFallback className="bg-muted text-muted-foreground rounded-full">
                {chat.type === 'group' ? <Users className="w-4 h-4" /> : <User className="w-4 h-4" />}
              </AvatarFallback>
            </Avatar>
            <div>
              <h2 className="text-base font-semibold text-foreground leading-tight">{chat.name}</h2>
              <p className="text-xs text-muted-foreground">
                {chat.type === 'group' ? '群聊' : '好友'}
                <span aria-hidden className="mx-1 inline-block h-3 w-px translate-y-[2px] bg-current opacity-25" />
                {totalCount.toLocaleString()} 条消息
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="w-8 h-8 flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-black/[0.04] dark:hover:bg-white/[0.06] rounded-full transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Filters - single compact row */}
        <div className="px-6 py-3 flex items-center gap-3 flex-shrink-0 flex-wrap">
          {/* Time range: one calendar+clock control instead of two date boxes */}
          <div className="flex items-center gap-2 flex-wrap">
            <CalendarIcon className="w-3.5 h-3.5 text-muted-foreground" />
            <DateRangePicker
              startTime={startStamp?toRangeValue(startStamp):''}
              endTime={endStamp?toRangeValue(endStamp):''}
              onChange={(start,end)=>{
                setStartStamp(start?fromRangeValue(start,'start'):undefined)
                setEndStamp(end?fromRangeValue(end,'end'):undefined)
                setTimeRangeError(null)
              }}
              emptyLabel="全部时间（不限制）"
            />
            <Button
              variant="outline"
              size="sm"
              onClick={handleTimeRangeChange}
              disabled={(!startStamp&&!endStamp) || !!timeRangeError}
              className="rounded-full h-7 text-xs px-3"
            >
              筛选
            </Button>
            {(startStamp||endStamp) && (
              <button
                onClick={() => {
                  setStartStamp(undefined);setEndStamp(undefined);setTimeRangeError(null)
                  currentFilter.current={...currentFilter.current,startTime:0,endTime:undefined}
                  setCurrentPage(1);fetchMessages(1)
                }}
                className="text-xs text-muted-foreground hover:text-foreground transition-colors"
              >
                清除
              </button>
            )}
            {timeRangeError && <span className="text-xs text-red-500">{timeRangeError}</span>}
          </div>

          {/* Divider */}
          <div className="w-px h-5 bg-black/[0.06] dark:bg-white/[0.06]" />

          {/* Search */}
          <div className="flex items-center gap-2 flex-1 min-w-[200px]">
            <div className="flex-1 flex items-center gap-2 px-3 py-1.5 rounded-full">
              <Search className="w-3.5 h-3.5 text-muted-foreground/60" />
              <input
                type="text"
                placeholder="搜索消息内容..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleSearch()}
                className="flex-1 text-xs bg-transparent outline-none text-foreground placeholder:text-muted-foreground/60"
              />
              {searchQuery && (
                <button onClick={() => { setSearchQuery(""); setUseStreamMode(false); setSearchProgress(""); setCurrentPage(1); fetchMessages(1,{query:""}) }}>
                  <X className="w-3.5 h-3.5 text-muted-foreground hover:text-foreground" />
                </button>
              )}
            </div>
            <Button size="sm" onClick={handleSearch} disabled={loading || !searchQuery.trim()} className="rounded-full h-7 text-xs px-3">
              {streamSearch.searching ? <Loader size={14} /> : '搜索'}
            </Button>
            {streamSearch.searching && (
              <Button size="sm" variant="ghost" onClick={() => streamSearch.cancelSearch()} className="rounded-full h-7 text-xs px-3">取消</Button>
            )}
            {searchProgress && <Badge variant="secondary" className="text-xs rounded-full">{searchProgress}</Badge>}
          </div>
        </div>

        {/* Messages */}
        <div ref={listRef} className="flex-1 min-h-0 overflow-y-auto">
          <div className="max-w-4xl mx-auto px-6 py-4">
            {loading && (
              <div className="flex flex-col items-center justify-center py-20">
                <Loader size={20} className="text-muted-foreground/40 mb-3" />
                <p className="text-sm text-muted-foreground">加载中...</p>
              </div>
            )}

            {error && (
              <div className="flex flex-col items-center justify-center py-20">
                <p className="text-sm text-red-500 dark:text-red-400 mb-3">{error}</p>
                <Button variant="outline" size="sm" onClick={() => fetchMessages(1)} className="rounded-full">重试</Button>
              </div>
            )}

            {!loading && !error && messages.length === 0 && (
              <div className="flex flex-col items-center justify-center py-20">
                <p className="text-sm text-muted-foreground">{searchQuery ? '没有找到匹配的消息' : '暂无消息'}</p>
              </div>
            )}

            {!loading && !error && messages.length > 0 && (
              <div className="space-y-1">
                {messages.map((msg, idx) => {
                  if(msg.isSystem)return <div key={`${msg.msgId}-${idx}`} data-msg-key={String(msg.msgId)} title={formatBeijing(msg.msgTime,{seconds:true})} className={cn("px-6 py-2 text-center text-xs text-muted-foreground/70 whitespace-pre-wrap [overflow-wrap:anywhere]",highlightId===String(msg.msgId)&&"bg-amber-500/15 rounded-lg ring-1 ring-amber-500/40")}>{formatMessageElements(msg.elements)}</div>
                  const isFromSelf = msg.sendType === 1
                  const title = typeof msg.richContent?.title === 'string' ? msg.richContent.title.trim() : ''
                  const bodyText = msg.elements.map(element => element.textElement?.content || '').join('').trim()
                  return (
                    <div
                      key={`${msg.msgId}-${idx}`}
                      data-msg-key={String(msg.msgId)}
                      className={cn(
                        "flex gap-3 px-4 py-3 rounded-xl transition-colors hover:bg-black/[0.02] dark:hover:bg-white/[0.02]",
                        isFromSelf && "bg-black/[0.02] dark:bg-white/[0.02]",
                        highlightId===String(msg.msgId) && "bg-amber-500/15 ring-1 ring-amber-500/40"
                      )}
                    >
                      <Avatar className="w-8 h-8 flex-shrink-0 rounded-full">
                        {msg.senderAvatar&&<AvatarImage src={msg.senderAvatar}/>}
                        <AvatarFallback className="text-xs bg-muted text-muted-foreground rounded-full">
                          {(msg.sendMemberName || msg.sendNickName || '?')[0]}
                        </AvatarFallback>
                      </Avatar>
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center gap-2 mb-0.5">
                          <span className="text-sm font-medium text-foreground truncate">
                            {msg.sendMemberName || msg.sendNickName || `用户${msg.senderUin}`}
                          </span>
                          <span className="text-xs text-muted-foreground/50">
                            {formatBeijing(msg.msgTime).slice(5)}
                          </span>
                        </div>
                        {msg.richContent?.forward?<ForwardPreview record={msg.richContent.forward}/>:<div className="text-sm text-foreground/80 [overflow-wrap:anywhere] leading-relaxed">
                          {msg.richContent?.media&&<LocalMediaPreview key={msg.msgId+':'+revision} hint={msg.richContent.media} onRefresh={onRefresh} refreshing={refreshing}/>}
                          {(!msg.richContent?.media||!/^\[(?:图片|动画表情|语音.*)\]$/.test(msg.elements[0]?.textElement?.content||''))&&formatMessageElements(msg.elements)}
                          {title&&title!==bodyText&&<span className="block mt-1 font-medium">{title}</span>}
                          {msg.richContent?.reply&&<button type="button"
                            onClick={()=>void jumpToQuote(msg.richContent.reply)}
                            title="定位到被引用的原始消息"
                            className="block w-full text-left mt-2 pl-3 border-l-2 border-primary/30 text-xs text-muted-foreground whitespace-pre-wrap [overflow-wrap:anywhere] hover:border-primary/60 hover:text-foreground transition-colors">
                            {msg.richContent.reply.sender}：<WeChatText text={msg.richContent.reply.text}/></button>}
                          {msg.richContent?.miniprogram&&<span className="block text-xs text-muted-foreground">小程序 · {msg.richContent.source_name} · {msg.richContent.miniprogram.page_path}</span>}
                        </div>}
                      </div>
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        </div>

        {/* Footer */}
        <div className="px-6 py-3 border-t border-black/[0.06] dark:border-white/[0.06] flex items-center justify-between flex-shrink-0">
          {/* Pagination */}
          {!useStreamMode && totalPages > 1 ? (
            <div className="flex items-center gap-1.5">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => { setCurrentPage(p => p - 1); fetchMessages(currentPage - 1) }}
                disabled={currentPage <= 1 || loading}
                className="rounded-full h-8 w-8 p-0"
              >
                <ChevronLeft className="w-4 h-4" />
              </Button>
              <span className="text-xs text-muted-foreground px-2">
                {currentPage} / {totalPages}
              </span>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => { setCurrentPage(p => p + 1); fetchMessages(currentPage + 1) }}
                disabled={!canLoadNextMessagePage(currentPage, totalPages, hasNext) || loading}
                className="rounded-full h-8 w-8 p-0"
              >
                <ChevronRight className="w-4 h-4" />
              </Button>
            </div>
          ) : (
            <div />
          )}

          {/* Actions */}
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => void refreshArchive()}
              disabled={loading||refreshing}
              title="重新连接并整理微信"
              className="rounded-full h-8 text-xs px-4"
            >
              {loading||refreshing ? <Loader size={14} className="mr-1.5" /> : <RefreshCw className="w-3.5 h-3.5 mr-1.5" />}
              {refreshing?'正在整理':'刷新'}
            </Button>
            {onExport && (
              <Button size="sm" onClick={handleExportWithTimeRange} className="rounded-full h-8 text-xs px-4">
                <Download className="w-3.5 h-3.5 mr-1.5" />
                导出
              </Button>
            )}
          </div>
        </div>
      </motion.div>
      </>
      )}
    </AnimatePresence>
  )
}
