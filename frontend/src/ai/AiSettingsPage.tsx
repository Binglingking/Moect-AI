import {useMemo,useState} from 'react'
import {AlertTriangle,BookOpen,Cloud,Cpu,Gauge,Loader2,Plus,Server,ShieldCheck,Trash2,Wifi} from 'lucide-react'
import {Button} from '@/components/ui/button'
import {Badge} from '@/components/ui/badge'
import {Input} from '@/components/ui/input'
import {Switch} from '@/components/ui/switch'
import {Dialog,DialogContent,DialogTitle} from '@/components/ui/dialog'
import {toast} from '@/components/ui/toast'
import {call} from '../native'

type Props={aiState:any;onChanged:()=>void}

const custom={name:'自定义接口',vendor:'openai',kind:'openai',
  base_url:'https://api.openai.com/v1',model:'gpt-4o-mini',api_key:''}

const tokens=(value?:number|null)=>{
  if(!value)return ''
  if(value>=1000000)return `${Math.round(value/1000000)}M`
  if(value>=1000)return `${Math.round(value/1000)}K`
  return String(value)
}

function EndpointPicker({vendor,value,onChange}:{vendor:any;value:string;onChange:(url:string)=>void}){
  const rows:any[]=vendor?.endpoints||[]
  if(rows.length<2)return null
  return <label className="block text-[12px]">接口地址（{rows.length} 个可选）
    <select value={rows.some(row=>row.base_url===value)?value:''}
      onChange={event=>{const row=rows.find(item=>item.base_url===event.target.value);if(row)onChange(row.base_url)}}
      className="mt-1 w-full h-9 rounded-md border border-input bg-transparent px-2 text-[12.5px]">
      <option value="">（自定义地址）</option>
      {rows.map(row=><option key={row.base_url} value={row.base_url}>{row.label} · {row.base_url}</option>)}
    </select>
    <span className="block mt-1 text-[10.5px] text-muted-foreground">
      {rows.map(row=>`${row.label}：${(row.key_prefix||[]).join('/')||'任意'} 密钥`).join('；')}
    </span>
  </label>
}

function VendorSpec({vendor}:{vendor:any}){
  const [open,setOpen]=useState(false)
  const parameters:any[]=vendor?.parameters||[]
  const notes:string[]=vendor?.notes||[]
  const required:string[]=vendor?.required||[]
  return <div className="rounded-lg bg-black/[0.03] dark:bg-white/[0.04] p-2 space-y-1">
    <button type="button" className="flex w-full items-center gap-1.5 text-[11.5px] text-muted-foreground"
      onClick={()=>setOpen(!open)}>
      <BookOpen className="w-3 h-3"/>{open?'收起接口规范':'查看接口规范'}
      <span className="ml-auto">{open?'−':'+'}</span>
    </button>
    {open&&<div className="space-y-1.5 pt-1">
      {!!required.length&&<p className="text-[11px] text-muted-foreground">
        必填：{required.map((name:string)=>name==='api_key'?'API 密钥':name).join('、')}</p>}
      {!!parameters.length&&<div className="space-y-0.5">
        {parameters.map((row:any)=><p key={row.name} className="text-[11px] text-muted-foreground">
          <span className="text-foreground/80">{row.name}</span>
          {row.range?` · ${row.range}`:''}{row.default!==undefined?` · 默认 ${row.default}`:''}
          {row.note?` — ${row.note}`:''}
        </p>)}
      </div>}
      {!!notes.length&&<ul className="space-y-0.5">
        {notes.map((note:string)=><li key={note} className="text-[11px] text-amber-600 dark:text-amber-400 leading-snug">• {note}</li>)}
      </ul>}
      {vendor?.docs&&<a className="block text-[11px] text-primary break-all" href={vendor.docs}
        target="_blank" rel="noreferrer">官方文档：{vendor.docs}</a>}
    </div>}
  </div>
}

export function AiSettingsPage({aiState,onChanged}:Props){
  const config=aiState?.model_config||{}
  const vendors:any[]=config.vendors||[]
  const models:any[]=config.models||[]
  const activeId=config.active_model||''
  const [editing,setEditing]=useState<any>(null)
  const [testing,setTesting]=useState('')
  const [tested,setTested]=useState<Record<string,any>>({})
  const [busy,setBusy]=useState(false)
  const [switching,setSwitching]=useState('')
  const [confirmKey,setConfirmKey]=useState<any>(null)

  const cloudOn=!!config.cloud_enabled
  const active=useMemo(()=>models.find(row=>row.id===activeId)||null,[models,activeId])
  const cloudModel=active&&!active.local
  const editingVendor=useMemo(()=>vendors.find(row=>row.id===editing?.vendor)||null,[vendors,editing?.vendor])
  const editingCard=useMemo(()=>{
    const cards:any[]=editingVendor?.cards||[]
    return cards.find(row=>row.id===editing?.model)||null
  },[editingVendor,editing?.model])

  const save=async()=>{
    if(busy)return
    setBusy(true)
    try{
      const data=await call('ai_model_save',{model:editing})
      setEditing(null)
      if(data?.model?.notice)toast.success('已保存',{description:data.model.notice})
      else toast.success('模型配置已保存')
      onChanged()
    }catch(error){toast.error('保存失败',{description:(error as Error).message})}finally{setBusy(false)}
  }
  const test=async(id:string)=>{
    if(testing)return
    setTesting(id);setTested(previous=>{const next={...previous};delete next[id];return next})
    try{
      const data=await call('ai_model_test',{id})
      setTested(previous=>({...previous,[id]:{ok:true,...data}}))
      toast.success('连接正常',{description:data.notice||`${data.model} · ${data.latency_ms} ms`})
    }catch(error){
      setTested(previous=>({...previous,[id]:{ok:false,error:(error as Error).message}}))
      toast.error('连接失败',{description:(error as Error).message})
    }finally{setTesting('')}
  }
  const activate=async(id:string)=>{
    if(switching)return
    setSwitching(id)
    try{await call('ai_settings',{values:{active_model:id}});toast.success('已切换默认模型');onChanged()}
    catch(error){toast.error('切换失败',{description:(error as Error).message})}finally{setSwitching('')}
  }
  const remove=async(id:string)=>{
    try{await call('ai_model_delete',{id});setConfirmKey(null);onChanged();toast.success('模型已删除')}
    catch(error){toast.error('删除失败',{description:(error as Error).message})}
  }
  const toggleCloud=async(enabled:boolean)=>{
    try{
      const values=enabled?{grant_cloud_consent:true,cloud_enabled:true}
        :{cloud_enabled:false,revoke_cloud_consent:true}
      await call('ai_settings',{values});onChanged()
      toast.success(enabled?'已授权云端模型':'已关闭云端模型')
    }catch(error){toast.error('操作失败',{description:(error as Error).message})}
  }
  const updateChat=async(patch:any)=>{
    try{await call('ai_settings',{values:{chat:patch}});onChanged()}
    catch(error){toast.error('保存失败',{description:(error as Error).message})}
  }
  const updateEmbedding=async(patch:any)=>{
    try{await call('ai_settings',{values:{embedding:patch}});onChanged()}
    catch(error){toast.error('保存失败',{description:(error as Error).message})}
  }
  const addPreset=(vendor:any)=>{
    const existing=models.find(row=>row.vendor===vendor.id)
    if(existing){toast.info(`${vendor.label} 已存在`,{description:'可直接改为默认模型。'});return}
    setEditing({name:vendor.label,vendor:vendor.id,kind:vendor.kind,
      base_url:vendor.base_url,model:vendor.model,api_key:''})
  }
  const openEdit=(row:any)=>setEditing({...row,api_key:''})

  const describe=(row:any)=>{
    const vendor=vendors.find(item=>item.id===row.vendor)
    const card=(vendor?.cards||[]).find((item:any)=>item.id===row.model)
    return card
  }

  return <div className="p-4 md:p-5 space-y-4 max-w-3xl">
    <section className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3.5 space-y-3">
      <div className="flex items-center gap-2">
        <ShieldCheck className="w-4 h-4 text-primary"/>
        <h3 className="text-[13px] font-medium">云端授权</h3>
        <Badge variant={cloudOn?'default':'secondary'} className="rounded-full ml-1">{cloudOn?'已开启':'默认关闭'}</Badge>
        <Switch className="ml-auto" checked={cloudOn} onCheckedChange={value=>void toggleCloud(value)} aria-label="开启云端模型"/>
      </div>
      <p className="text-[11.5px] text-muted-foreground leading-relaxed">
        仅在你开启后，提问与分析才会把检索到的聊天片段发送到所选云端接口；关闭时数据不离开本机，可随时切回本地 Ollama。
      </p>
      {cloudOn&&cloudModel&&<p className="text-[11.5px] text-amber-600 dark:text-amber-400">
        当前默认模型「{active?.name}」为云端模型，提问内容会发送到 {active?.base_url}。
      </p>}
      {!cloudOn&&cloudModel&&<p className="flex items-center gap-1.5 text-[11.5px] text-amber-600 dark:text-amber-400">
        <AlertTriangle className="w-3.5 h-3.5"/>默认模型是云端模型但云端未授权，提问会被阻止，可开启授权或切换本地模型。
      </p>}
    </section>

    <section className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3.5 space-y-3">
      <div className="flex items-center gap-2">
        <Cloud className="w-4 h-4 text-primary"/>
        <h3 className="text-[13px] font-medium">服务商与模型</h3>
        <Button size="sm" variant="outline" className="rounded-full ml-auto" onClick={()=>setEditing({...custom})}>
          <Plus className="w-3.5 h-3.5"/>自定义接口
        </Button>
      </div>
      <div className="grid gap-2 sm:grid-cols-2">
        {vendors.map(vendor=>{
          const saved=models.find(row=>row.vendor===vendor.id)
          const chatModels:string[]=(vendor.models||[]).filter(Boolean)
          return <div key={vendor.id} className="rounded-lg bg-black/[0.03] dark:bg-white/[0.04] p-2.5 space-y-1.5">
            <div className="flex items-center gap-1.5">
              <span className="text-[12.5px] font-medium">{vendor.label}</span>
              {vendor.local?<Badge variant="secondary" className="rounded-full text-[10px]">本地备选</Badge>
                :<Badge variant="outline" className="rounded-full text-[10px]">云端</Badge>}
              {saved?.id===activeId&&<Badge className="rounded-full text-[10px]">默认</Badge>}
            </div>
            <p className="text-[11px] text-muted-foreground leading-snug">{vendor.hint}</p>
            <p className="text-[10.5px] text-muted-foreground break-all">{vendor.base_url}</p>
            <p className="text-[10.5px] text-muted-foreground leading-snug line-clamp-2 break-words">
              可用模型 {chatModels.length} 个{chatModels.length?`：${chatModels.slice(0,3).join('、')}${chatModels.length>3?' 等':''}`:''}
            </p>
            <div className="flex items-center gap-1">
              <Button size="sm" variant="ghost" className="h-6 rounded-full text-[11px] px-2"
                onClick={()=>saved?void test(saved.id):addPreset(vendor)}>
                {saved?(testing===saved.id?<><Loader2 className="w-3 h-3 animate-spin"/>检测中</>:<><Wifi className="w-3 h-3"/>检测</>)
                  :<><Plus className="w-3 h-3"/>添加</>}
              </Button>
              {saved&&saved.id!==activeId&&<Button size="sm" variant="ghost" className="h-6 rounded-full text-[11px] px-2"
                disabled={!!switching} onClick={()=>void activate(saved.id)}>
                {switching===saved.id?'切换中':'设为默认'}</Button>}
            </div>
            {saved&&tested[saved.id]&&<p className={`text-[11px] ${tested[saved.id].ok?'text-emerald-600':'text-red-600'}`}>
              {tested[saved.id].ok
                ?`连接正常 · ${tested[saved.id].latency_ms} ms · 模型${tested[saved.id].model_present===false?'未在列表中找到':'可用'}`
                :tested[saved.id].error}
            </p>}
            <VendorSpec vendor={vendor}/>
          </div>})}
      </div>
    </section>

    <section className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3.5 space-y-2">
      <div className="flex items-center gap-2">
        <Cpu className="w-4 h-4 text-primary"/><h3 className="text-[13px] font-medium">已配置模型</h3>
        <Badge variant="secondary" className="rounded-full">{models.length}</Badge>
      </div>
      <div className="space-y-1.5">
        {models.map(row=>{
          const state=tested[row.id]
          const card=describe(row)
          return <div key={row.id} className={`rounded-lg px-3 py-2 border ${row.id===activeId?'border-primary/40 bg-primary/[0.06]':'border-transparent bg-black/[0.03] dark:bg-white/[0.04]'}`}>
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-[13px] font-medium">{row.name}</span>
              <Badge variant="secondary" className="rounded-full text-[10px]">{row.local?'本地':'云端'}</Badge>
              <span className="text-[11.5px] text-muted-foreground">{row.model}</span>
              {row.id===activeId&&<Badge className="rounded-full text-[10px]">默认</Badge>}
              <div className="ml-auto flex items-center gap-1">
                <Button size="sm" variant="ghost" className="rounded-full h-7 text-[11.5px]" disabled={!!testing}
                  onClick={()=>void test(row.id)}>
                  {testing===row.id?<><Loader2 className="w-3 h-3 animate-spin"/>检测中</>:<><Wifi className="w-3 h-3"/>检测</>}
                </Button>
                {row.id!==activeId&&<Button size="sm" variant="ghost" className="rounded-full h-7 text-[11.5px]"
                  disabled={!!switching} onClick={()=>void activate(row.id)}>
                  {switching===row.id?'切换中':'设为默认'}</Button>}
                <Button size="sm" variant="ghost" className="rounded-full h-7 text-[11.5px]" onClick={()=>openEdit(row)}>编辑</Button>
                <Button size="sm" variant="ghost" className="rounded-full h-7 text-[11.5px] text-muted-foreground"
                  aria-label={`删除 ${row.name}`} onClick={()=>setConfirmKey(row)}><Trash2 className="w-3 h-3"/></Button>
              </div>
            </div>
            <p className="text-[11px] text-muted-foreground mt-0.5 break-all">{row.base_url}</p>
            {card&&<p className="text-[10.5px] text-muted-foreground mt-0.5">
              {card.label}{card.context?` · 上下文 ${tokens(card.context)}`:''}
              {card.output?` · 输出上限 ${tokens(card.output)}`:''}
              {card.thinking?' · 深度思考':''}{card.inputs&&card.inputs!=='text'?` · 输入 ${card.inputs}`:''}
            </p>}
            {state&&<p className={`text-[11.5px] mt-1 ${state.ok?'text-emerald-600':'text-red-600'}`}>
              {state.ok
                ?`连接正常 · ${state.latency_ms} ms · 可用模型 ${state.models?.length??0} 个${state.token_param?` · 参数 ${state.token_param}`:''}`
                :state.error}
            </p>}
          </div>})}
        {!models.length&&<p className="text-[12px] text-muted-foreground">尚未配置模型，可先添加一个云端预设或本地 Ollama。</p>}
      </div>
    </section>

    <section className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3.5 space-y-2.5">
      <div className="flex items-center gap-2"><Gauge className="w-4 h-4 text-primary"/><h3 className="text-[13px] font-medium">回答长度</h3></div>
      <p className="text-[11px] text-muted-foreground">推理模型会先输出思考内容，与正文共用同一份输出额度。数值过小会出现“思考占满额度、没有正文”，此时程序会自动加倍重试一次；仍失败可在此调高。</p>
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor="ai-max-output" className="text-[12px] text-muted-foreground">单次输出上限</label>
        <Input id="ai-max-output" type="number" min={256} max={131072} step={256}
          aria-label="单次输出上限"
          defaultValue={String(config.chat?.max_output_tokens||4000)}
          className="h-8 w-[130px] text-[12px]"
          onBlur={event=>{
            const value=Number(event.target.value)
            if(!Number.isFinite(value)||value<=0){event.target.value=String(config.chat?.max_output_tokens||4000);return}
            void updateChat({max_output_tokens:Math.round(value)})
          }}/>
        <span className="text-[11px] text-muted-foreground">tokens · 默认 4000，检索问答与分析的正文额度</span>
      </div>
    </section>

    <section className="rounded-xl border border-black/[0.06] dark:border-white/[0.08] p-3.5 space-y-2.5">
      <div className="flex items-center gap-2"><Server className="w-4 h-4 text-primary"/><h3 className="text-[13px] font-medium">语义检索嵌入模型</h3></div>
      <p className="text-[11px] text-muted-foreground">可选。配置后关键词检索升级为语义检索；更换模型后建议重建索引。</p>
      <div className="grid gap-2 sm:grid-cols-3">
        <Input aria-label="嵌入接口" defaultValue={config.embedding?.base_url||''} placeholder="http://127.0.0.1:11434"
          className="text-[12px]" onBlur={event=>void updateEmbedding({base_url:event.target.value.trim()})}/>
        <Input aria-label="嵌入模型" defaultValue={config.embedding?.model||''} placeholder="nomic-embed-text"
          className="text-[12px]" onBlur={event=>void updateEmbedding({model:event.target.value.trim()})}/>
        <select aria-label="嵌入类型" defaultValue={config.embedding?.kind||'ollama'}
          className="h-9 rounded-md border border-input bg-transparent px-2 text-[12px]"
          onChange={event=>void updateEmbedding({kind:event.target.value})}>
          <option value="ollama">Ollama</option><option value="openai">OpenAI 兼容</option>
        </select>
      </div>
    </section>

    <Dialog open={!!editing} onOpenChange={open=>{if(!open&&!busy)setEditing(null)}}>
      <DialogContent className="max-w-lg p-6 space-y-3 max-h-[85vh] overflow-y-auto">
        <DialogTitle>{editing?.id?'编辑模型':'添加模型'}</DialogTitle>
        {editing&&<div className="space-y-2.5">
          <label className="block text-[12px]">厂商
            <select value={editing.vendor||'openai'}
              onChange={event=>{
                const vendor=vendors.find(row=>row.id===event.target.value)
                setEditing({...editing,vendor:event.target.value,
                  kind:vendor?.kind||'openai',
                  base_url:vendor?.base_url||editing.base_url,
                  model:vendor?.model||editing.model,
                  name:editing.name||vendor?.label||''})
              }}
              className="mt-1 w-full h-9 rounded-md border border-input bg-transparent px-2 text-[12.5px]">
              {vendors.map(vendor=><option key={vendor.id} value={vendor.id}>{vendor.label}</option>)}
            </select>
          </label>
          <label className="block text-[12px]">显示名称
            <Input value={editing.name||''} onChange={event=>setEditing({...editing,name:event.target.value})}
              className="mt-1" placeholder="例如 DeepSeek 主力"/></label>
          <EndpointPicker vendor={editingVendor} value={editing.base_url||''}
            onChange={base_url=>setEditing({...editing,base_url})}/>
          <label className="block text-[12px]">接口地址
            <Input value={editing.base_url||''} onChange={event=>setEditing({...editing,base_url:event.target.value})}
              className="mt-1" placeholder="https://api.deepseek.com/v1"/></label>
          <label className="block text-[12px]">模型名称
            <Input value={editing.model||''} onChange={event=>setEditing({...editing,model:event.target.value})}
              className="mt-1" placeholder="deepseek-chat" list="ai-model-options"/>
            <datalist id="ai-model-options">
              {(editingVendor?.models||[]).map((name:string)=><option key={name} value={name}/>)}
            </datalist>
            {(editingVendor?.models||[]).length?<div className="mt-1 flex flex-wrap gap-1">
              {(editingVendor?.cards||[]).filter((card:any)=>card.chat).map((card:any)=>
                <button key={card.id} type="button"
                  onClick={()=>setEditing({...editing,model:card.id})}
                  className={`rounded-full px-2 py-0.5 text-[10.5px] border ${editing.model===card.id?'border-primary/50 bg-primary/10 text-primary':'border-black/[0.08] dark:border-white/[0.12] text-muted-foreground'}`}>
                  {card.id}
                </button>)}
            </div>:null}
          </label>
          {editingCard&&<div className="rounded-lg bg-black/[0.03] dark:bg-white/[0.04] px-2 py-1.5 space-y-0.5">
            <p className="text-[11px] text-foreground/80">{editingCard.label}
              {editingCard.context?` · 上下文 ${tokens(editingCard.context)}`:''}
              {editingCard.output?` · 输出上限 ${tokens(editingCard.output)}`:''}
              {editingCard.thinking?' · 支持深度思考':''}</p>
            {editingCard.inputs&&<p className="text-[10.5px] text-muted-foreground">输入：{editingCard.inputs}</p>}
            {editingCard.note&&<p className="text-[10.5px] text-muted-foreground">{editingCard.note}</p>}
          </div>}
          <label className="block text-[12px]">API 密钥
            <Input type="password" value={editing.api_key||''}
              onChange={event=>setEditing({...editing,api_key:event.target.value})}
              className="mt-1" placeholder={editing.id?'留空表示保持原密钥':'填写服务商控制台的密钥'}/></label>
          {editingVendor&&<VendorSpec vendor={editingVendor}/>}
          <p className="text-[11px] text-muted-foreground">云端接口必须使用 https://；密钥用 Windows 当前用户凭据加密后保存在本机，不会写入日志。</p>
        </div>}
        <div className="flex justify-end gap-2">
          <Button variant="ghost" className="rounded-full" disabled={busy} onClick={()=>setEditing(null)}>取消</Button>
          <Button className="rounded-full" disabled={busy} onClick={()=>void save()}>{busy?'保存中…':'保存'}</Button>
        </div>
      </DialogContent>
    </Dialog>
    <Dialog open={!!confirmKey} onOpenChange={open=>{if(!open)setConfirmKey(null)}}>
      <DialogContent className="max-w-sm p-6 space-y-3">
        <DialogTitle>删除模型配置？</DialogTitle>
        <p className="text-[13px] text-muted-foreground">将删除「{confirmKey?.name}」。已生成的对话、报告与知识库不受影响。</p>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" className="rounded-full" onClick={()=>setConfirmKey(null)}>取消</Button>
          <Button className="rounded-full" variant="destructive" onClick={()=>void remove(confirmKey.id)}>删除</Button>
        </div>
      </DialogContent>
    </Dialog>
  </div>
}