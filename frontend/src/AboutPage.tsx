import {ExternalLink} from 'lucide-react'
import {Button} from '@/components/ui/button'

export function AboutPage({version,onSource}:{version:string;onSource:(name:string)=>void}){
  return <div className="about-page">
    <div className="page-shell about-content">
      <header className="page-heading"><h2>关于 Moect AI</h2><span className="text-xs text-muted-foreground">版本 {version}</span></header>
      <div className="about-grid">
        <section className="settings-card space-y-4">
          <h3 className="text-base font-semibold">Moect AI升级版</h3>
          <p>在 Windows 上归档微信会话和媒体，以本地知识库检索消息，并使用 AI 分析聊天或生成报告。</p>
          <p>支持 HTML / JSON / TXT / CSV / JSONL / Markdown / Excel，可选 ZIP 压缩与 AES 加密。头像和本地附件随导出保存；链接、小程序保留卡片信息。未下载或无法解密的附件会显示状态说明。</p>
          <p>面向 Windows 微信 4.x。微信更新可能影响兼容性，媒体可用性取决于本地缓存与读取凭据。</p>
        </section>
        <section className="settings-card space-y-4">
          <h3 className="text-base font-semibold">项目与链接</h3>
          <div className="about-links">
            <Button variant="outline" className="rounded-xl justify-between gap-2" onClick={()=>onSource('project')}>GitHub 仓库<ExternalLink aria-hidden="true" className="size-3.5 shrink-0"/></Button>
            <Button variant="outline" className="rounded-xl justify-between gap-2" onClick={()=>onSource('issues')}>反馈问题<ExternalLink aria-hidden="true" className="size-3.5 shrink-0"/></Button>
          </div>
        </section>
        <section className="settings-card space-y-4">
          <h3 className="text-base font-semibold">数据与隐私</h3>
          <p>聊天数据在本机归档，媒体和头像按需从来源下载。使用云端对话模型或远程嵌入接口时，相关内容会发送到你配置的服务商。</p>
        </section>
        <section className="settings-card space-y-4">
          <h3 className="text-base font-semibold">字体与许可</h3>
          <p>本软件按 GPL-3.0 分发，不附带担保。你可以按许可证条款复制、修改和分发。</p>
          <div className="about-links">
            <Button variant="outline" className="rounded-xl justify-between gap-2" onClick={()=>onSource('license')}>开源许可证<ExternalLink aria-hidden="true" className="size-3.5 shrink-0"/></Button>
            <Button variant="outline" className="rounded-xl justify-between gap-2" onClick={()=>onSource('notices')}>第三方声明<ExternalLink aria-hidden="true" className="size-3.5 shrink-0"/></Button>
          </div>
          <p>界面使用 HarmonyOS Sans SC（鸿蒙字体）。Copyright 2021 Huawei Device Co., Ltd.，字体按 HarmonyOS Sans Fonts License Agreement 随附。</p>
        </section>
      </div>
    </div>
  </div>
}
