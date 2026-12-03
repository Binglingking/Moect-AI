"""AI settings: model endpoints, privacy switches and DPAPI-protected secrets.

Everything lives in ``<app data>/ai/config.json``. Chat content is never part
of this file; it may hold endpoints, model names and an encrypted API key.
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import uuid
from ctypes import wintypes
from pathlib import Path

from . import catalog as vendor_catalog

# Provider presets are generated from ``ai.catalog`` so the picker, the wire
# code and the documented parameter rules can never drift apart.
_EXTRA = {
    "deepseek": {"kind": "openai", "local": False,
                 "hint": "国内直连、价格低，适合日常问答与报告。"},
    "mimo": {"kind": "openai", "local": False,
             "hint": "按量付费用 sk- 密钥，Token Plan 用 tp- 密钥，两者地址不同。"},
    "sensenova": {"kind": "openai", "local": False,
                  "hint": "日日新开放平台与 TokenPlan 是两套地址，输出长度参数名也不同。"},
    "openrouter": {"kind": "openai", "local": False,
                   "hint": "一个密钥聚合多家模型，便于横向对比。"},
    "ollama": {"kind": "ollama", "local": True,
               "hint": "完全离线，作为云端不可用时的备选。"},
    "openai": {"kind": "openai", "local": False,
               "hint": "任意 OpenAI 兼容自建网关。"},
}


def _preset(key: str, spec: dict) -> dict:
    extra = _EXTRA.get(key, {})
    chat = vendor_catalog.chat_models(key)
    return {"label": spec["label"], "kind": extra.get("kind", "openai"),
            "auth": spec["auth"], "token_param": spec["token_param"],
            "local": bool(extra.get("local")),
            "base_url": spec["endpoints"][0]["base_url"],
            "model": chat[0] if chat else "",
            "models": chat, "hint": extra.get("hint", ""),
            "docs": spec["docs"],
            "endpoints": [dict(row) for row in spec["endpoints"]],
            "required": list(spec["required"]),
            "parameters": [dict(row) for row in spec["parameters"]],
            "notes": list(spec["notes"]),
            "cards": [dict(row) for row in spec["models"]]}


VENDORS = {key: _preset(key, spec) for key, spec in vendor_catalog.AI_CATALOG.items()}

DEFAULT_LOCAL = {'name': '本地 Ollama', 'vendor': 'ollama', 'kind': 'ollama',
                 'base_url': VENDORS['ollama']['base_url'],
                 'model': VENDORS['ollama']['model'], 'local': True}

DEFAULT_CLOUD = {'name': 'DeepSeek', 'vendor': 'deepseek', 'kind': 'openai',
                 'base_url': VENDORS['deepseek']['base_url'],
                 'model': VENDORS['deepseek']['model'], 'local': False}

DEFAULT_MODELS = [
    dict(DEFAULT_CLOUD, id='deepseek-default'),
    {'id': 'mimo-default', 'name': '小米 MiMo', 'vendor': 'mimo', 'kind': 'openai',
     'base_url': VENDORS['mimo']['base_url'], 'model': VENDORS['mimo']['model'],
     'local': False},
    {'id': 'openrouter-default', 'name': 'OpenRouter', 'vendor': 'openrouter',
     'kind': 'openai', 'base_url': VENDORS['openrouter']['base_url'],
     'model': VENDORS['openrouter']['model'], 'local': False},
    dict(DEFAULT_LOCAL, id='local-default'),
]

DEFAULTS = {
    'enabled': True,
    'cloud_enabled': False,
    'cloud_consent': False,
    # Empty model means keyword-only retrieval until the user opts in to a
    # local embedding model; indexing then never touches the network.
    'embedding': {'kind': 'ollama', 'base_url': 'http://127.0.0.1:11434',
                  'model': '', 'dimensions': 0},
    'models': [dict(model) for model in DEFAULT_MODELS],
    'active_model': 'deepseek-default',
    # ``max_output_tokens`` is the base answer budget. Reasoning models spend
    # the same budget on their thinking block, so the senders add a reasoning
    # allowance on top and retry with a larger cap when thinking eats it all.
    'chat': {'top_k': 8, 'max_context_chars': 12000, 'temperature': 0.2,
             'timeout': 120, 'max_output_tokens': 4000},
    'index': {'batch_rows': 2000, 'chunk_messages': 12, 'chunk_chars': 1200,
              'embed_batch': 16},
    'analyze': {'window_days': 7, 'max_messages': 4000},
    'report': {'auto_daily': False, 'auto_weekly': False, 'hour': 9},
}


class _Blob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _dpapi(data: bytes, unprotect: bool) -> bytes:
    """CryptProtectData/CryptUnprotectData scoped to the current Windows user."""
    buffer = ctypes.create_string_buffer(data, len(data))
    src = _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    dst = _Blob()
    crypt32 = ctypes.windll.crypt32
    fn = crypt32.CryptUnprotectData if unprotect else crypt32.CryptProtectData
    if not fn(ctypes.byref(src), None, None, None, None, 0, ctypes.byref(dst)):
        raise OSError(ctypes.get_last_error(), '系统凭据加密不可用')
    try:
        return ctypes.string_at(dst.pbData, dst.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(dst.pbData)


def protect(secret: str) -> str:
    if not secret:
        return ''
    try:
        return 'dpapi:' + base64.b64encode(_dpapi(secret.encode('utf-8'), False)).decode()
    except (OSError, AttributeError, ValueError):
        # Never fall back to plaintext: keep it in memory only for this session.
        return 'volatile:' + base64.b64encode(secret.encode('utf-8')).decode()


def unprotect(value: str) -> str:
    if not value:
        return ''
    prefix, _, payload = value.partition(':')
    try:
        raw = base64.b64decode(payload)
    except ValueError:
        return ''
    if prefix == 'dpapi':
        try:
            return _dpapi(raw, True).decode('utf-8')
        except (OSError, AttributeError):
            return ''
    if prefix == 'volatile':
        return raw.decode('utf-8', 'ignore')
    return ''


def public_model(model: dict) -> dict:
    return {key: value for key, value in model.items() if key != 'api_key'}


def _public_vendor(key: str, value: dict) -> dict:
    """Catalogue slice for the settings UI: endpoints, models and rules."""
    return {'id': key, 'label': value['label'], 'kind': value['kind'],
            'auth': value['auth'], 'token_param': value['token_param'],
            'base_url': value['base_url'], 'model': value['model'],
            'models': list(value['models']), 'local': value['local'],
            'hint': value['hint'], 'docs': value['docs'],
            'endpoints': [dict(row) for row in value['endpoints']],
            'required': list(value['required']),
            'parameters': [dict(row) for row in value['parameters']],
            'notes': list(value['notes']),
            'cards': [dict(row) for row in value['cards']]}


class Config:
    def __init__(self, root: Path | str):
        self.root = Path(root)
        self.path = self.root/'config.json'
        self.data = json.loads(json.dumps(DEFAULTS))
        self._load()
        self._normalize()

    def _load(self):
        if not self.path.is_file():
            return
        try:
            saved = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if not isinstance(saved, dict):
            return
        for key, value in saved.items():
            if key in self.data and isinstance(value, type(self.data[key])):
                if isinstance(value, dict):
                    self.data[key].update(value)
                else:
                    self.data[key] = value

    def _normalize(self):
        models = self.data.get('models')
        clean = []
        if isinstance(models, list):
            for model in models:
                if not isinstance(model, dict):
                    continue
                kind = model.get('kind') if model.get('kind') in ('ollama', 'openai') else 'openai'
                base_url = str(model.get('base_url') or '').strip()[:500].rstrip('/')
                vendor = _vendor_of(model.get('vendor'), kind, base_url)
                preset = VENDORS[vendor]
                entry = {'id': model.get('id') if isinstance(model.get('id'), str) and model.get('id') else uuid.uuid4().hex,
                         'name': str(model.get('name') or preset['label'])[:80], 'vendor': vendor,
                         'kind': kind,
                         'base_url': base_url or preset['base_url'],
                         'model': vendor_catalog.upgrade_model(
                             vendor, model.get('model') or preset['model'])[:120],
                         'auth': preset['auth'] if model.get('auth') not in ('bearer', 'api-key', 'none')
                         else str(model.get('auth')),
                         'token_param': vendor_catalog.token_param_for(
                             vendor, base_url or preset['base_url']),
                         'local': kind == 'ollama' or _is_loopback(base_url) if base_url
                         else preset['local'],
                         'api_key': model.get('api_key') if isinstance(model.get('api_key'), str) else ''}
                clean.append(entry)
        self.data['models'] = clean
        if not clean:
            self.data['models'] = [dict(model) for model in DEFAULT_MODELS]
        ids = {model['id'] for model in self.data['models']}
        if self.data.get('active_model') not in ids:
            self.data['active_model'] = self.data['models'][0]['id']
        chat = self.data['chat']
        chat['top_k'] = min(max(int(chat.get('top_k') or 8), 1), 50)
        chat['max_context_chars'] = min(max(int(chat.get('max_context_chars') or 12000), 1000), 200000)
        chat['timeout'] = min(max(int(chat.get('timeout') or 120), 5), 900)
        chat['max_output_tokens'] = min(max(int(chat.get('max_output_tokens') or 4000), 256), 131072)
        index = self.data['index']
        index['batch_rows'] = min(max(int(index.get('batch_rows') or 2000), 100), 20000)
        index['chunk_messages'] = min(max(int(index.get('chunk_messages') or 12), 1), 100)
        index['chunk_chars'] = min(max(int(index.get('chunk_chars') or 1200), 200), 8000)
        index['embed_batch'] = min(max(int(index.get('embed_batch') or 16), 1), 128)

    def save(self):
        self.root.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temp, self.path)

    # -- models -----------------------------------------------------------
    def model(self, model_id: str | None = None) -> dict:
        wanted = model_id or self.data.get('active_model')
        for model in self.data['models']:
            if model['id'] == wanted:
                return dict(model)
        return dict(self.data['models'][0])

    def public_state(self) -> dict:
        return {'enabled': bool(self.data['enabled']),
                'cloud_enabled': bool(self.data['cloud_enabled']),
                'cloud_consent': bool(self.data['cloud_consent']),
                'models': [public_model(model) for model in self.data['models']],
                'active_model': self.data['active_model'],
                'vendors': [_public_vendor(key, value) for key, value in VENDORS.items()],
                'cloud_ready': bool(self.data['cloud_enabled']),
                'embedding': dict(self.data['embedding']),
                'chat': dict(self.data['chat']),
                'analyze': dict(self.data['analyze']),
                'report': dict(self.data['report'])}

    def upsert_model(self, payload: dict) -> dict:
        if not isinstance(payload, dict):
            raise ValueError('模型配置无效')
        kind = payload.get('kind') if payload.get('kind') in ('ollama', 'openai') else 'openai'
        model_id = payload.get('id') if isinstance(payload.get('id'), str) and payload.get('id') else uuid.uuid4().hex
        base_url = str(payload.get('base_url') or '').strip()[:500].rstrip('/')
        vendor = _vendor_of(payload.get('vendor'), kind, base_url)
        preset = VENDORS[vendor]
        name = str(payload.get('name') or preset['label']).strip()[:80] or preset['label']
        if not base_url.startswith(('http://', 'https://')):
            raise ValueError('接口地址需以 http:// 或 https:// 开头')
        if kind == 'openai' and base_url.startswith('http://') and not _is_loopback(base_url):
            raise ValueError('云端模型必须使用 https:// 加密连接')
        model_name = str(payload.get('model') or '').strip()[:120]
        if not model_name:
            raise ValueError('请填写模型名称')
        model_name = vendor_catalog.upgrade_model(vendor, model_name)
        entry = {'id': model_id, 'name': name, 'vendor': vendor, 'kind': kind,
                 'base_url': base_url, 'model': model_name,
                 'auth': preset['auth'],
                 'token_param': vendor_catalog.token_param_for(vendor, base_url),
                 'local': kind == 'ollama' or _is_loopback(base_url)}
        secret = payload.get('api_key')
        previous = next((m for m in self.data['models'] if m['id'] == model_id), None)
        if isinstance(secret, str) and secret.strip():
            entry['api_key'] = protect(secret.strip()[:4000])
        elif previous and payload.get('keep_key', True):
            entry['api_key'] = previous.get('api_key', '')
        else:
            entry['api_key'] = ''
        notice = self._align_endpoint(entry)
        replaced = False
        for position, model in enumerate(self.data['models']):
            if model['id'] == model_id:
                self.data['models'][position] = entry
                replaced = True
                break
        if not replaced:
            self.data['models'].append(entry)
        self.save()
        saved = public_model(entry)
        if notice:
            saved['notice'] = notice
        return saved

    def _align_endpoint(self, entry: dict) -> str:
        """Move a saved model to the host that its key family belongs to.

        MiMo's Token Plan keys and pay-as-you-go keys use different hosts, and
        the wrong pair only answers with a bare 401. Aligning here keeps the
        saved configuration usable instead of silently broken.
        """
        key = unprotect(entry.get('api_key') or '')
        target = vendor_catalog.suggest_endpoint(entry.get('vendor'),
                                                 entry.get('base_url'), key)
        if not target:
            return ''
        entry['base_url'] = target['base_url']
        entry['token_param'] = (target.get('token_param')
                                or vendor_catalog.token_param_for(entry.get('vendor'),
                                                                  target['base_url']))
        return f'接口地址已自动改为 {target["label"]}：{target["base_url"]}，与该密钥匹配。'

    def delete_model(self, model_id: str):
        self.data['models'] = [m for m in self.data['models'] if m['id'] != model_id]
        if not self.data['models']:
            self.data['models'] = [dict(model) for model in DEFAULT_MODELS]
        if self.data['active_model'] == model_id:
            self.data['active_model'] = self.data['models'][0]['id']
        self.save()

    def update(self, payload: dict):
        if not isinstance(payload, dict):
            raise ValueError('设置无效')
        if 'active_model' in payload:
            model_id = str(payload['active_model'])
            if not any(model['id'] == model_id for model in self.data['models']):
                raise ValueError('模型不存在')
            self.data['active_model'] = model_id
        if payload.get('grant_cloud_consent') is True:
            self.data['cloud_consent'] = True
        if payload.get('revoke_cloud_consent') is True:
            self.data['cloud_consent'] = False
            self.data['cloud_enabled'] = False
        if 'cloud_enabled' in payload:
            allowed = bool(payload['cloud_enabled']) and bool(self.data.get('cloud_consent'))
            self.data['cloud_enabled'] = allowed
        if 'enabled' in payload:
            self.data['enabled'] = bool(payload['enabled'])
        for section in ('chat', 'embedding', 'analyze', 'report'):
            values = payload.get(section)
            if isinstance(values, dict):
                self.data[section].update({k: v for k, v in values.items() if k in self.data[section]})
        self._normalize()
        self.save()
        return self.public_state()


def _is_loopback(url: str) -> bool:
    from urllib.parse import urlparse
    host = (urlparse(url).hostname or '').lower()
    return host in ('127.0.0.1', 'localhost', '::1', '0.0.0.0')


def _vendor_of(vendor, kind: str, base_url: str) -> str:
    """Keep unknown/gateway endpoints on the generic OpenAI preset."""
    if isinstance(vendor, str) and vendor in VENDORS:
        return vendor
    text = (base_url or '').lower()
    for key, preset in VENDORS.items():
        if preset['base_url'].split('//')[-1].split('/')[0] in text:
            return key
    return 'ollama' if kind == 'ollama' or _is_loopback(text) else 'openai'
