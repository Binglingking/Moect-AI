<p align="center">
  <img src="ui/icon.svg" width="80" height="80" alt="Moect 图标">
</p>

<h1 align="center">Moect AI升级版</h1>

<p align="center"><strong>在 Windows 上归档微信聊天，用 AI 查找消息、梳理讨论和生成报告。</strong></p>

<p align="center">Windows 10 / 11 x64 · 微信 4.x · v2.0.5 · GPL-3.0</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="docs/ai.md">AI 使用指南</a> ·
  <a href="docs/usage.md">归档与导出</a> ·
  <a href="CHANGELOG.md">更新记录</a> ·
  <a href="https://github.com/Binglingking/Moect-AI/issues">问题反馈</a>
</p>

![Moect AI 聊天分析界面，使用虚构的演示会话](docs/images/ai-analysis.png)

## 你可以用它做什么

| 场景 | 功能 |
| --- | --- |
| 找回一条消息或当时的决定 | 按会话和时间范围提问。回答带消息引用，点击可跳回原文。 |
| 从讨论里整理重点 | 查看活跃度、主要话题、重要事件和待办线索。分析结果可从历史中重新打开。 |
| 把聊天变成可分享的报告 | 生成日报、周报或专题报告，预览并编辑后导出为 Markdown 或 HTML。 |
| 为本地聊天建立知识库 | 增量索引支持暂停和续跑。默认支持关键词检索，配置嵌入模型后可使用语义检索。 |
| 归档和离线阅读 | 预览、批量导出单聊与群聊，保存本机已缓存的朋友圈、表情包和微信收藏。聊天可导出为 HTML、JSON、JSONL、TXT、CSV、Markdown 或 Excel。 |

## 快速开始

当前公开的是 **2.0.5 源码**。在 Windows 10 1809 或更新版本、Windows 11 x64 上准备 **Git、Python 3.11 x64 和 Microsoft Edge WebView2 Runtime**。首次体验可用仓库自带的前端，演示模式使用虚构数据，无需登录微信或提供 API 密钥。

```powershell
git clone https://github.com/Binglingking/Moect-AI.git
cd Moect-AI
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe edge_app.py --demo --data-dir "$env:TEMP\Moect-AI-Demo"
```

1. **体验 AI 功能。** 关闭首次使用教程，打开「AI 分析 → 知识库」，点「增量索引」。完成后可搜索演示消息，或到「聊天分析」试跑一次。
2. **使用自己的记录。** 关闭演示程序，运行下面的命令。登录电脑微信后点「连接微信」，也可以在设置中打开已有的解密备份。
3. **配置模型。** 在「AI 分析 → AI 设置」添加模型，检测连接并设为默认。可使用本机 Ollama、DeepSeek、小米 MiMo、商汤 SenseNova、OpenRouter 或其他 OpenAI 兼容接口。具体配置见 [AI 使用指南](docs/ai.md)。

```powershell
.\.venv\Scripts\python.exe edge_app.py --data-dir "$env:LOCALAPPDATA\Moect-AI"
```

需要重新编译前端或生成 Windows 安装包时，按 [构建指南](docs/build.md) 准备 Node.js、Inno Setup 和打包依赖。

## 聊天内容与隐私

- 知识库索引、问答历史与报告保存在本机，并按归档区分。关键词检索和基础聊天统计可在本机运行。
- 云端对话模型默认关闭。授权后，使用云端模型生成回答、分析或报告时，相关消息片段会发送到你配置的服务商。
- 语义检索的嵌入接口单独配置。若填写远程地址，建索引时会发送消息片段，搜索时会发送查询文本。希望在本机处理时，请将两类模型都配置为本机 Ollama，或只使用关键词检索和本地统计。
- 仅处理你有权访问和使用的记录。提交公开 Issue 或 PR 时，请用虚构数据和脱敏后的截图。

## 参与与致谢

欢迎通过 [Issues](https://github.com/Binglingking/Moect-AI/issues) 反馈问题或提出建议。提交代码前请阅读 [贡献指南](CONTRIBUTING.md)。

升级版基于 [mofan6/Moect v1.3.0](https://github.com/mofan6/Moect/tree/v1.3.0)，新增聊天知识库、AI 助手、聊天分析和智能报告，并继续按 [GPL-3.0](LICENSE) 发布。原始著作权、依赖与素材来源见 [第三方声明](THIRD_PARTY_NOTICES.md)。Moect 是独立的社区项目，与微信及腾讯无官方隶属关系。
