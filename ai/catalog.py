"""Vendor catalogue: endpoints, model cards and parameter rules.

Everything here mirrors the vendors' published API documentation. The UI
renders this catalogue so a user can see, before typing anything, which model
IDs exist, which Base URL matches which key type, and which parameters are
accepted. Wire-level code reads the same table, so documentation and behaviour
cannot drift apart.

Only rules live here, never credentials.
"""
from __future__ import annotations


def _model(identifier: str, label: str, *, endpoints: tuple[str, ...],
           chat: bool = True, context: int | None = None, output: int | None = None,
           inputs: str = 'text', thinking: bool = False, note: str = '') -> dict:
    return {'id': identifier, 'label': label, 'chat': chat,
            'context': context, 'output': output, 'inputs': inputs,
            'thinking': thinking, 'note': note, 'endpoints': list(endpoints)}


MIMO_MODELS = [
    _model('mimo-v2.6-pro', 'MiMo V2.6 Pro', endpoints=('payg', 'token-plan'),
           context=1_000_000, output=131_072, inputs='文本 / 图像 / 视频 / 音频',
           thinking=True, note='复杂项目与长程任务，默认开启深度思考。'),
    _model('mimo-v2.6-flash', 'MiMo V2.6 Flash', endpoints=('payg', 'token-plan'),
           context=1_000_000, output=131_072, inputs='文本 / 图像 / 视频 / 音频',
           thinking=True, note='高频调用与规模化任务，成本更低。'),
    _model('mimo-v2.6-pro-ultraspeed', 'MiMo V2.6 Pro UltraSpeed',
           endpoints=('payg',), context=1_000_000, output=131_072,
           inputs='文本 / 图像 / 视频 / 音频', thinking=True,
           note='强实时场景，开通方式需联系官方，普通账号通常不可用。'),
    _model('mimo-v2.5-asr', 'MiMo V2.5 ASR', endpoints=('payg',), chat=False,
           context=8_192, output=2_048, inputs='音频', note='语音识别，不是对话模型。'),
    _model('mimo-v2.5-tts', 'MiMo V2.5 TTS', endpoints=('payg',), chat=False,
           context=8_192, output=8_192, note='语音合成，不是对话模型。'),
    _model('mimo-v2.5-tts-voiceclone', 'MiMo V2.5 TTS 音色克隆',
           endpoints=('payg',), chat=False, note='音色克隆，不是对话模型。'),
    _model('mimo-v2.5-tts-voicedesign', 'MiMo V2.5 TTS 音色设计',
           endpoints=('payg',), chat=False, note='音色设计，不是对话模型。'),
]


SENSENOVA_MODELS = [
    _model('sensenova-6.8-flash-lite', '日日新 6.8 Flash Lite',
           endpoints=('open', 'tokenplan'), context=262_144, output=65_536,
           inputs='文本 / 图像', thinking=True,
           note='轻量多模态，默认开启思考，6.8 仍为预览版。'),
    _model('sensenova-6.8-flash', '日日新 6.8 Flash', endpoints=('tokenplan',),
           context=1_000_000, output=131_072, inputs='文本 / 图像',
           thinking=True, note='思考始终开启，适合复杂任务。'),
    _model('sensenova-6.7-flash-lite', '日日新 6.7 Flash Lite',
           endpoints=('open',), output=65_536, inputs='文本 / 图像', thinking=True,
           note='未开通 6.8 权限时的回退型号。'),
    _model('deepseek-v4.1-flash', 'DeepSeek V4.1 Flash（商汤渠道）',
           endpoints=('tokenplan',), context=1_000_000, output=65_536,
           note='商汤 TokenPlan 转售，按商汤额度计费。'),
    _model('glm-5.3', 'GLM-5.3（商汤渠道）', endpoints=('tokenplan',),
           context=1_000_000, output=131_072, note='商汤 TokenPlan 转售。'),
    _model('qwen3.8-27b', 'Qwen3.8-27B（商汤渠道）', endpoints=('tokenplan',),
           context=1_000_000, note='商汤 TokenPlan 转售。'),
    _model('qwen3.7-text-embedding', 'Qwen3.7 文本向量', endpoints=('tokenplan',),
           chat=False, note='仅向量接口，不能用于对话。'),
    _model('qwen3.7-text-rerank', 'Qwen3.7 重排序', endpoints=('tokenplan',),
           chat=False, note='仅重排序接口。'),
    _model('sensenova-u1-pro', '日日新 U1 Pro', endpoints=('tokenplan',),
           chat=False, note='文生图模型，仅图片生成接口。'),
    _model('sensenova-u1.5-lite', '日日新 U1.5 Lite', endpoints=('tokenplan',),
           chat=False, note='文生图模型，仅图片生成接口。'),
    _model('seed-tts-2.0', '豆包语音合成 2.0', endpoints=('tokenplan',),
           chat=False, note='语音接口专用。'),
    _model('seed-asr-2.0', '豆包语音识别 2.0', endpoints=('tokenplan',),
           chat=False, note='语音接口专用。'),
    _model('SenseChat-5', 'SenseChat 5', endpoints=('compat',), context=131_072,
           note='大装置兼容模式（旧平台）。'),
    _model('SenseChat-Turbo', 'SenseChat Turbo', endpoints=('compat',),
           context=32_768, note='大装置兼容模式（旧平台）。'),
    _model('SenseChat', 'SenseChat 4.0', endpoints=('compat',), context=4_096,
           note='大装置兼容模式（旧平台）。'),
    _model('SenseChat-5-Cantonese', 'SenseChat 5 粤语', endpoints=('compat',),
           context=32_768, note='大装置兼容模式（旧平台）。'),
    _model('SenseNova-V6.5-Pro', 'SenseNova V6.5 Pro', endpoints=('compat',),
           context=131_072, inputs='文本 / 图像 / 视频', thinking=True,
           note='大装置兼容模式（旧平台）。'),
    _model('SenseNova-V6.5-Turbo', 'SenseNova V6.5 Turbo', endpoints=('compat',),
           context=131_072, inputs='文本 / 图像 / 视频', thinking=True,
           note='大装置兼容模式（旧平台）。'),
    _model('SenseNova-V6-Pro', 'SenseNova V6 Pro', endpoints=('compat',),
           context=131_072, inputs='文本 / 图像 / 视频', thinking=True,
           note='大装置兼容模式（旧平台）。'),
    _model('SenseNova-V6-Reasoner', 'SenseNova V6 Reasoner', endpoints=('compat',),
           context=131_072, inputs='文本 / 图像', thinking=True,
           note='大装置兼容模式（旧平台）。'),
    _model('SenseChat-Vision', 'SenseChat Vision', endpoints=('compat',),
           context=4_096, inputs='文本 / 图像', note='大装置兼容模式（旧平台）。'),
    _model('SenseChat-Character-Pro', 'SenseChat Character Pro',
           endpoints=('compat',), context=32_768, note='拟人对话模型。'),
    _model('SenseChat-Character', 'SenseChat Character', endpoints=('compat',),
           context=8_192, note='拟人对话模型。'),
]


# Model IDs the vendors have retired. Saved configurations that still point at
# one of these would fail with 404/400 forever, so they are upgraded on load.
RETIRED = {
    'mimo-v2-flash': ('mimo', 'mimo-v2.6-flash'),
    'mimo-v2': ('mimo', 'mimo-v2.6-flash'),
    'mimo-v2-pro': ('mimo', 'mimo-v2.6-pro'),
    'mimo-v2.5': ('mimo', 'mimo-v2.6-flash'),
    'mimo-v2.5-pro': ('mimo', 'mimo-v2.6-pro'),
    'mimo-v2.5-pro-ultraspeed': ('mimo', 'mimo-v2.6-pro-ultraspeed'),
    'sensenova-6.7-flash': ('sensenova', 'sensenova-6.8-flash-lite'),
}


def upgrade_model(vendor: str | None, model_id: str | None) -> str:
    """Replacement ID for a retired model, otherwise the input unchanged."""
    name = str(model_id or '')
    row = RETIRED.get(name.strip().lower())
    if row and row[0] == str(vendor or ''):
        return row[1]
    return name


AI_CATALOG = {
    'deepseek': {
        'label': 'DeepSeek', 'docs': 'https://api-docs.deepseek.com/',
        'auth': 'bearer', 'token_param': 'max_tokens',
        'endpoints': [{'id': 'default', 'label': '官方按量付费',
                       'base_url': 'https://api.deepseek.com/v1',
                       'key_prefix': ['sk-']}],
        'required': ['model', 'messages', 'api_key'],
        'parameters': [
            {'name': 'max_tokens', 'range': '[1, 8192]', 'default': '4096',
             'note': '输出上限，不含思考内容。'},
            {'name': 'temperature', 'range': '[0, 2]', 'default': '1.0',
             'note': 'deepseek-reasoner 会忽略该参数。'},
            {'name': 'top_p', 'range': '[0, 1]', 'default': '1.0'},
            {'name': 'stream', 'range': 'true / false', 'default': 'false'},
        ],
        'notes': ['deepseek-reasoner 先输出 reasoning_content 再输出 content。',
                  '推理模型的输出上限需要留足空间，否则正文为空。'],
        'models': [
            _model('deepseek-chat', 'DeepSeek Chat', endpoints=('default',),
                   context=131_072, output=8_192),
            _model('deepseek-reasoner', 'DeepSeek Reasoner', endpoints=('default',),
                   context=131_072, output=8_192, thinking=True),
        ],
    },
    'mimo': {
        'label': '小米 MiMo',
        'docs': 'https://mimo.mi.com/docs/zh-CN/api/chat/openai-api-post',
        'auth': 'api-key', 'token_param': 'max_completion_tokens',
        'endpoints': [
            {'id': 'payg', 'label': '按量付费（sk- 密钥）',
             'base_url': 'https://api.xiaomimimo.com/v1', 'key_prefix': ['sk-']},
            {'id': 'token-plan', 'label': 'Token Plan 中国集群（tp- 密钥）',
             'base_url': 'https://token-plan-cn.xiaomimimo.com/v1',
             'key_prefix': ['tp-', 'ttp-']},
            {'id': 'token-plan-sgp', 'label': 'Token Plan 新加坡集群（tp- 密钥）',
             'base_url': 'https://token-plan-sgp.xiaomimimo.com/v1',
             'key_prefix': ['tp-', 'ttp-']},
            {'id': 'token-plan-ams', 'label': 'Token Plan 欧洲集群（tp- 密钥）',
             'base_url': 'https://token-plan-ams.xiaomimimo.com/v1',
             'key_prefix': ['tp-', 'ttp-']},
        ],
        'required': ['model', 'messages', 'api_key'],
        'parameters': [
            {'name': 'max_completion_tokens', 'range': '[1, 131072]',
             'default': '131072', 'note': '思考内容与正文共用该额度。'},
            {'name': 'temperature', 'range': '[0, 1.5]', 'default': '1.0',
             'note': '思考模式下强制为 1.0，传了也不生效。'},
            {'name': 'top_p', 'range': '[0.01, 1.0]', 'default': '0.95',
             'note': '思考模式下强制为 0.95。'},
            {'name': 'thinking', 'range': '{"type": "enabled" 或 "disabled"}',
             'default': 'enabled', 'note': '非 OpenAI 标准参数，需直接放进请求体。'},
            {'name': 'frequency_penalty', 'range': '[-2, 2]', 'default': '0'},
            {'name': 'presence_penalty', 'range': '[-2, 2]', 'default': '0'},
            {'name': 'stop', 'range': '最多 4 个序列', 'default': 'null'},
            {'name': 'stream', 'range': 'true / false', 'default': 'false'},
        ],
        'notes': [
            '认证头可用 api-key，也可用 Authorization: Bearer，两种都支持。',
            'Token Plan 密钥（tp-/ttp-）与按量付费密钥（sk-）不可混用，Base URL 也不同。',
            '思考模式下 temperature 与 top_p 不生效，本程序会自动省略这两个参数。',
            '多轮工具调用若回传 tool_calls，必须同时回传 reasoning_content，否则 400。',
            'mimo-v2.5 系列已于 2026-10-21 下线，请使用 v2.6。',
        ],
        'models': MIMO_MODELS,
    },
    'sensenova': {
        'label': '商汤 SenseNova',
        'docs': 'https://github.com/OpenSenseNova/SenseNova6.8/blob/main/API_CN.md',
        'auth': 'bearer', 'token_param': 'max_tokens',
        'endpoints': [
            {'id': 'open', 'label': '日日新开放平台 token.sensenova.cn',
             'base_url': 'https://token.sensenova.cn/v1', 'token_param': 'max_tokens'},
            {'id': 'tokenplan', 'label': '商汤 TokenPlan token.sensetime.com',
             'base_url': 'https://token.sensetime.com/api/v1',
             'token_param': 'max_tokens'},
            {'id': 'compat', 'label': '大装置兼容模式（旧平台）',
             'base_url': 'https://api.sensenova.cn/compatible-mode/v2',
             'token_param': 'max_completion_tokens'},
        ],
        'required': ['model', 'messages', 'api_key'],
        'parameters': [
            {'name': 'max_tokens', 'range': '按模型上限，Lite 为 65536',
             'default': '模型默认', 'note': '思考内容与正文共用该额度。'},
            {'name': 'temperature', 'range': '[0, 2]', 'default': '1.0',
             'note': '思考模式推荐 1.0，非思考模式推荐 0.7。'},
            {'name': 'top_p', 'range': '[0, 1]', 'default': '0.95',
             'note': '思考模式推荐 0.95。'},
            {'name': 'thinking', 'range': '{"type": "enabled" 或 "disabled"}',
             'default': 'enabled', 'note': '6.8 Lite 可用 disabled 关闭思考。'},
            {'name': 'reasoning_effort', 'range': 'low / medium / high / max / none',
             'default': 'high', 'note': 'none 等价于关闭思考。'},
            {'name': 'stream', 'range': 'true / false', 'default': 'false'},
        ],
        'notes': [
            '思考内容在 message.reasoning 字段，与 MiMo 的 reasoning_content 不同。',
            '大装置兼容模式用 max_completion_tokens，另两套端点用 max_tokens，混用会 400。',
            '旧平台 api.sensenova.cn/compatible-mode/v1 已停止服务，本程序使用 v2。',
            '6.8 Flash Lite 目前是预览版，模型表现与权限可能变化。',
        ],
        'models': SENSENOVA_MODELS,
    },
    'openrouter': {
        'label': 'OpenRouter', 'docs': 'https://openrouter.ai/docs',
        'auth': 'bearer', 'token_param': 'max_tokens',
        'endpoints': [{'id': 'default', 'label': '官方网关',
                       'base_url': 'https://openrouter.ai/api/v1',
                       'key_prefix': ['sk-or-']}],
        'required': ['model', 'messages', 'api_key'],
        'parameters': [
            {'name': 'max_tokens', 'range': '按模型上限', 'default': '模型默认'},
            {'name': 'temperature', 'range': '[0, 2]', 'default': '1.0'},
            {'name': 'stream', 'range': 'true / false', 'default': 'false'},
        ],
        'notes': ['模型 ID 形如 vendor/model，可用 /models 接口列出当前可用模型。'],
        'models': [
            _model('deepseek/deepseek-chat', 'DeepSeek Chat', endpoints=('default',)),
            _model('anthropic/claude-sonnet-4.5', 'Claude Sonnet 4.5',
                   endpoints=('default',), thinking=True),
            _model('google/gemini-2.5-flash', 'Gemini 2.5 Flash', endpoints=('default',)),
            _model('qwen/qwen3-235b-a22b', 'Qwen3 235B', endpoints=('default',)),
        ],
    },
    'ollama': {
        'label': '本地 Ollama',
        'docs': 'https://github.com/ollama/ollama/blob/main/docs/api.md',
        'auth': 'none', 'token_param': 'num_predict',
        'endpoints': [{'id': 'default', 'label': '本机服务',
                       'base_url': 'http://127.0.0.1:11434'}],
        'required': ['model', 'messages'],
        'parameters': [
            {'name': 'num_predict', 'range': '整数', 'default': '模型默认',
             'note': 'Ollama options 内的输出上限。'},
            {'name': 'temperature', 'range': '[0, 2]', 'default': '0.8'},
        ],
        'notes': ['接口路径为 /api/chat 与 /api/embeddings，不是 OpenAI 的 /v1。'],
        'models': [
            _model('qwen2.5:7b', 'Qwen2.5 7B', endpoints=('default',), context=32_768),
            _model('qwen2.5:14b', 'Qwen2.5 14B', endpoints=('default',), context=32_768),
            _model('llama3.1:8b', 'Llama 3.1 8B', endpoints=('default',),
                   context=131_072),
            _model('nomic-embed-text', 'Nomic Embed Text', endpoints=('default',),
                   chat=False, note='仅用于语义检索的嵌入模型。'),
        ],
    },
    'openai': {
        'label': 'OpenAI 兼容',
        'docs': 'https://platform.openai.com/docs/api-reference',
        'auth': 'bearer', 'token_param': 'max_tokens',
        'endpoints': [{'id': 'default', 'label': '官方或自建网关',
                       'base_url': 'https://api.openai.com/v1'}],
        'required': ['model', 'messages', 'api_key'],
        'parameters': [
            {'name': 'max_tokens 或 max_completion_tokens', 'range': '按模型上限',
             'default': '模型默认',
             'note': '新版推理模型只接受 max_completion_tokens。'},
            {'name': 'temperature', 'range': '[0, 2]', 'default': '1.0'},
        ],
        'notes': ['任何 OpenAI 兼容网关都可填在这里，模型名以网关返回为准。'],
        'models': [
            _model('gpt-4o-mini', 'GPT-4o mini', endpoints=('default',), context=128_000),
            _model('gpt-4.1-mini', 'GPT-4.1 mini', endpoints=('default',),
                   context=1_000_000),
        ],
    },
}


def vendor_spec(vendor: str | None) -> dict:
    return AI_CATALOG.get(str(vendor or '')) or {}


def endpoints(vendor: str | None) -> list[dict]:
    return list(vendor_spec(vendor).get('endpoints') or [])


def endpoint_for(vendor: str | None, base_url: str | None) -> dict:
    """Match a saved Base URL to a documented endpoint (trailing slash free)."""
    wanted = str(base_url or '').strip().rstrip('/').lower()
    for row in endpoints(vendor):
        if str(row.get('base_url') or '').rstrip('/').lower() == wanted:
            return row
    return {}


def token_param_for(vendor: str | None, base_url: str | None) -> str:
    """Completion-length field for this exact endpoint.

    SenseNova needs ``max_tokens`` on its open platform but
    ``max_completion_tokens`` on the older SenseCore compatible mode; using the
    wrong one is rejected with 400.
    """
    row = endpoint_for(vendor, base_url)
    if row.get('token_param'):
        return str(row['token_param'])
    return str(vendor_spec(vendor).get('token_param') or 'max_tokens')


def _host(url: str | None) -> str:
    from urllib.parse import urlparse
    return (urlparse(str(url or "")).hostname or "").lower()


def key_mismatch(vendor: str | None, base_url: str | None, key: str) -> str:
    """Explain a key/Base-URL mismatch before a request is sent.

    MiMo ships two incompatible credential families: Token Plan keys
    (``tp-``/``ttp-``) only work on token-plan hosts, while pay-as-you-go keys
    (``sk-``) only work on ``api.xiaomimimo.com``. Mixing them returns a bare
    401, which reads to a user as "the model stopped working".

    Rules only apply to the vendor's own documented hosts. A self-hosted proxy
    or LAN gateway is left alone, because only its owner knows what key it
    expects.
    """
    secret = str(key or "").strip()
    spec = vendor_spec(vendor)
    if not secret or not spec:
        return ""
    rows = endpoints(vendor)
    host = _host(base_url)
    documented_hosts = {_host(row.get("base_url")) for row in rows} - {""}
    if not host or host not in documented_hosts:
        return ""
    current = endpoint_for(vendor, base_url) or next(
        (row for row in rows if _host(row.get("base_url")) == host), None)
    if not current:
        return ""
    allowed = list(current.get("key_prefix") or [])
    if not allowed or any(secret.startswith(prefix) for prefix in allowed):
        return ""
    target = next((row for row in rows
                   if any(secret.startswith(prefix)
                          for prefix in row.get("key_prefix") or [])), None)
    if target:
        return (f"密钥与接口地址不匹配：{current['label']} 需要 "
                f"{'/'.join(allowed)} 开头的密钥；当前密钥应改用 "
                f"{target['base_url']}（{target['label']}）。")
    return f"密钥格式与 {spec['label']} 不符，请确认复制的是该平台的 API Key。"


def suggest_endpoint(vendor: str | None, base_url: str | None, key: str) -> dict:
    """Return another documented endpoint that matches this key family.

    Used to repair a saved configuration instead of failing later with a bare
    401: a MiMo ``tp-`` key pasted next to the pay-as-you-go URL is moved to
    the Token Plan host it actually belongs to.
    """
    secret = str(key or "").strip()
    if not secret or not vendor_spec(vendor):
        return {}
    rows = endpoints(vendor)
    host = _host(base_url)
    if host not in {_host(row.get("base_url")) for row in rows}:
        return {}
    current = endpoint_for(vendor, base_url)
    prefixes = list(current.get("key_prefix") or [])
    if not prefixes or any(secret.startswith(prefix) for prefix in prefixes):
        return {}
    return next((row for row in rows
                 if any(secret.startswith(prefix)
                        for prefix in row.get("key_prefix") or [])), {})


def model_card(vendor: str | None, model_id: str | None) -> dict:
    wanted = str(model_id or '').strip().lower()
    for row in vendor_spec(vendor).get('models') or []:
        if str(row['id']).lower() == wanted:
            return row
    return {}


def chat_models(vendor: str | None) -> list[str]:
    return [row['id'] for row in vendor_spec(vendor).get('models') or []
            if row.get('chat')]


def output_limit(vendor: str | None, model_id: str | None) -> int:
    return int(model_card(vendor, model_id).get('output') or 0)


def supports_thinking(vendor: str | None) -> bool:
    return any(row.get('thinking') for row in vendor_spec(vendor).get('models') or [])