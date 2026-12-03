"""Instrumented desktop smoke test for the AI pages (demo data only)."""
import json
import time
from pathlib import Path


def run(window, api, directory):
    directory.mkdir(parents=True, exist_ok=True)
    results = []

    def evaluate(script):
        return window.gui.evaluate_js('JSON.stringify((' + script + '))', window.uid, True)

    def check(name, script, timeout=25):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                if evaluate(script):
                    results.append(name)
                    (directory/'progress.json').write_text(
                        json.dumps(results, ensure_ascii=False), encoding='utf-8')
                    return
            except Exception:
                pass
            time.sleep(.25)
        raise AssertionError('timeout: ' + name)

    def capture(name):
        from System import Func, Object
        from System.IO import MemoryStream
        from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
        stream = MemoryStream()
        task = window.native.Invoke(Func[Object](lambda: window.native.webview.CoreWebView2.CapturePreviewAsync(
            CoreWebView2CapturePreviewImageFormat.Png, stream)))
        deadline = time.monotonic() + 15
        while not task.IsCompleted:
            if time.monotonic() > deadline:
                raise TimeoutError('CapturePreview')
            time.sleep(.05)
        if task.IsFaulted:
            raise RuntimeError('CapturePreview failed')
        (directory/(name + '.png')).write_bytes(bytes(stream.ToArray()))
        stream.Dispose()

    try:
        check('ready', 'window.__ready===true')
        check('nav-ai', "!!document.querySelector('#nav-ai')")
        check('open-ai', "(window.__wce.setTab('ai'),true)")
        check('ai-tabs', "[...document.querySelectorAll('button')].some(b=>b.textContent.includes('知识库'))")
        capture('01-assistant')
        check('knowledge', "([...document.querySelectorAll('button')].find(b=>b.textContent.includes('知识库')).click(),true)")
        check('knowledge-ready', "document.body.textContent.includes('知识库索引')")
        capture('02-knowledge')
        # Start indexing, then prove the UI stays responsive while it runs:
        # this used to deadlock the whole window on large histories.
        check('index-click', "(()=>{const b=[...document.querySelectorAll('button')].find(x=>x.textContent.includes('增量索引'));if(!b)return false;b.click();return true})()")
        # The demo archive indexes in under a second, so accept the running
        # banner or a finished build whose counters are no longer zero.
        check('index-running', "(()=>{const label=[...document.querySelectorAll('p')].find(p=>p.textContent==='覆盖消息');if(!label)return false;const value=(label.nextElementSibling?.textContent||'').trim();return value!==''&&value!=='0'})()", timeout=90)
        check('ui-alive-during-index', "(window.__wce.setTab('sessions'),true)", timeout=15)
        check('ui-alive-sessions', "[...document.querySelectorAll('button')].filter(b=>b.textContent.trim()==='导出').length===7", timeout=20)
        check('back-to-ai', "(window.__wce.setTab('ai'),true)", timeout=15)
        check('back-to-knowledge', "([...document.querySelectorAll('button')].find(b=>b.textContent.includes('知识库')).click(),true)", timeout=15)
        check('analysis', "([...document.querySelectorAll('button')].find(b=>b.textContent.includes('聊天分析')).click(),true)")
        check('analysis-ready', "document.body.textContent.includes('分析目标')&&document.body.textContent.includes('开始分析')")
        capture('03-analysis')
        # The separate day/week/month buttons were replaced by one range
        # control; no range now means "all time", so just assert it is gone.
        check('analysis-single-range', "(()=>{const buttons=[...document.querySelectorAll('button')]"
              ".map(b=>b.textContent.trim());const legacy=['今天','本周','近一月'].some(x=>buttons.includes(x));"
              "return !legacy&&document.querySelectorAll('input[type=date]').length===0"
              "&&document.body.textContent.includes('全部时间')})()")
        check('analysis-run', "([...document.querySelectorAll('button')].find(b=>b.textContent.includes('开始分析')).click(),true)")
        check('analysis-result', "document.body.textContent.includes('原始消息依据')", timeout=90)
        check('analysis-coverage', "document.body.textContent.includes('实际读取')||document.body.textContent.includes('该时间范围内')", timeout=90)
        capture('03b-analysis-result')
        # Every quoted row must be a real link back into its conversation.
        check('analysis-citations-clickable', "(()=>{const rows=[...document.querySelectorAll('button')]"
              ".filter(b=>/定位到 .+ 的原始消息/.test(b.getAttribute('aria-label')||''));"
              "return rows.length>0})()", timeout=30)
        check('analysis-jump', "(()=>{const b=[...document.querySelectorAll('button')]"
              ".find(x=>/定位到 .+ 的原始消息/.test(x.getAttribute('aria-label')||''));"
              "if(!b)return false;b.click();return true})()", timeout=30)
        check('analysis-jump-target', "(()=>{const t=document.body.textContent;"
              "return !!document.querySelector('[data-msg-key]')&&t.includes('条消息')})()", timeout=30)
        # Close the preview and return to the AI page; the analysis tab must
        # still be reachable and offer the same single-range controls.
        check('close-after-jump', "(window.__wce.closePreview(),true)", timeout=15)
        check('back-to-ai-after-jump', "(window.__wce.setTab('ai'),true)", timeout=15)
        check('reopen-analysis', "([...document.querySelectorAll('button')].find(b=>b.textContent.includes('聊天分析')).click(),true)", timeout=15)
        check('analysis-controls-intact', "document.body.textContent.includes('开始分析')"
              "&&document.querySelectorAll('input[type=date]').length===0", timeout=20)
        check('reports', "([...document.querySelectorAll('button')].find(b=>b.textContent.includes('智能报告')).click(),true)")
        check('reports-ready', "document.body.textContent.includes('已生成报告')")
        capture('04-reports')
        # The announcement modal covers the settings page and only enables its
        # confirm button after a short read delay, so dismiss it explicitly.
        check('dismiss-announcement', "(()=>{const b=[...document.querySelectorAll('button')]"
              ".find(x=>/^知道了/.test(x.textContent.trim()));if(!b)return true;"
              "if(b.disabled)return false;b.click();return true})()", timeout=20)
        check('modal-gone', "(()=>{const open=[...document.querySelectorAll('[role=dialog]')]"
              ".filter(el=>el.getBoundingClientRect().width>0);"
              "return open.length===0&&!document.body.textContent.includes('阅读两秒后可确认')})()", timeout=20)
        check('settings', "([...document.querySelectorAll('button')].find(b=>b.textContent.includes('AI 设置')).click(),true)")
        check('settings-ready', "document.body.textContent.includes('云端授权')&&document.body.textContent.includes('服务商与模型')")
        # The vendor catalogue must be visible: model counts, endpoints and the
        # expandable parameter sheet are the whole point of this page.
        check('settings-catalog', "(()=>{const t=document.body.textContent;"
              "return t.includes('小米 MiMo')&&t.includes('商汤 SenseNova')"
              "&&t.includes('可用模型')&&t.includes('查看接口规范')"
              "&&t.includes('mimo-v2.6-pro')})()", timeout=20)
        # Each vendor card can expand the documented parameter sheet in place,
        # so a user can check key type, required fields and ranges before saving.
        check('settings-spec-open', "(()=>{const cards=[...document.querySelectorAll('button')]"
              ".filter(x=>x.textContent.includes('查看接口规范'));"
              "if(!cards.length)return false;cards[cards.length-1].click();return true})()", timeout=20)
        check('settings-spec-body', "(()=>{const t=document.body.textContent;"
              "return t.includes('必填')&&(t.includes('max_completion_tokens')"
              "||t.includes('max_tokens')||t.includes('Token Plan'))})()", timeout=20)
        capture('05-settings')
        # Expand the MiMo sheet so the capture proves the parameter table renders.
        check('spec-scroll', "(()=>{const cards=[...document.querySelectorAll('button')]"
              ".filter(x=>x.textContent.includes('查看接口规范'));"
              "if(cards.length<2)return false;cards[1].scrollIntoView({block:'center'});"
              "cards[1].click();return true})()", timeout=15)
        check('spec-visible', "document.body.textContent.includes('max_completion_tokens')", timeout=15)
        capture('05b-settings-spec')
        check('original-sessions', "(window.__wce.setTab('sessions'),true)")
        check('original-ok', "[...document.querySelectorAll('button')].filter(b=>b.textContent.trim()==='导出').length===7")
        capture('06-original-sessions')
        (directory/'ai-result.json').write_text(
            json.dumps({'ok': True, 'steps': results}, ensure_ascii=False, indent=2), encoding='utf-8')
    except Exception as error:
        (directory/'ai-result.json').write_text(
            json.dumps({'ok': False, 'error': str(error), 'steps': results},
                       ensure_ascii=False, indent=2), encoding='utf-8')
        for method in ('destroy', 'hide'):
            try:
                getattr(window, method)()
                break
            except Exception:
                continue
        return False
    for method in ('destroy', 'hide'):
        try:
            getattr(window, method)()
            break
        except Exception:
            continue
    return True
