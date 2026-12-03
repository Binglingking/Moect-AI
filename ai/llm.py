"""OpenAI-compatible, SenseNova and Ollama chat clients built on the stdlib.

No third-party HTTP dependency, no telemetry, and loopback endpoints bypass
system proxies so a local model never leaks through a VPN proxy.

Vendor quirks are read from ``ai.catalog`` instead of being hard-coded here:

* the completion-length field differs per endpoint (``max_tokens`` vs
  ``max_completion_tokens`` vs ``num_predict``);
* MiMo and SenseNova return the thinking block in different keys
  (``reasoning_content`` vs ``reasoning``);
* MiMo fixes ``temperature``/``top_p`` to 1.0/0.95 whenever deep thinking is
  on, so sending them is pointless when thinking stays enabled.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

from . import catalog
from .config import unprotect

# Vendors whose thinking mode silently overrides the sampling parameters.
FIXED_SAMPLING_WHEN_THINKING = {'mimo'}


class ModelError(Exception):
    """A user-facing model failure; messages never contain chat content."""

    def __init__(self, message: str, *, status: int = 0, code: str = '',
                 param: str = ''):
        super().__init__(message)
        self.status = status
        self.code = code
        self.param = param


def _opener(url: str) -> urllib.request.OpenerDirector:
    host = (urlparse(url).hostname or '').lower()
    loopback = host in ('127.0.0.1', 'localhost', '::1', '0.0.0.0')
    handlers = [urllib.request.ProxyHandler({})] if loopback else []
    return urllib.request.build_opener(*handlers)


def _error_fields(detail: str) -> tuple[str, str, str]:
    """Pull message/code/param out of an upstream error body."""
    try:
        data = json.loads(detail)
    except ValueError:
        return '', '', ''
    if not isinstance(data, dict):
        return '', '', ''
    error = data.get('error') if isinstance(data.get('error'), dict) else data
    if not isinstance(error, dict):
        return _short(detail), '', ''
    return (str(error.get('message') or data.get('message') or ''),
            str(error.get('code') or data.get('code') or ''),
            str(error.get('param') or data.get('param') or ''))


def request_json(url: str, payload: dict | None = None, headers: dict | None = None,
                 timeout: float = 60, method: str | None = None):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
    request = urllib.request.Request(url, data=data, method=method or ('POST' if data else 'GET'))
    request.add_header('Content-Type', 'application/json')
    request.add_header('User-Agent', 'MoectAI/1.0')
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with _opener(url).open(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        detail = ''
        try:
            detail = error.read(1200).decode('utf-8', 'ignore')
        except Exception:
            pass
        message, code, param = _error_fields(detail)
        tail = f'（{_short(message, 160)}）' if message else (f'：{_short(detail)}' if detail else '')
        if error.code in (401, 403):
            raise ModelError(f'鉴权失败：API 密钥无效、已过期或没有该模型权限{tail}',
                             status=error.code, code=code, param=param) from error
        if error.code == 404:
            raise ModelError(f'接口或模型不存在（404）{tail or "：" + str(error.reason)}',
                             status=404, code=code, param=param) from error
        if error.code == 429:
            raise ModelError(f'请求过于频繁或额度不足（429）{tail}，请稍后重试',
                             status=429, code=code, param=param) from error
        if error.code in (400, 422):
            raised = '、'.join(part for part in (
                f'字段 {param}' if param else '', f'代码 {code}' if code else '') if part)
            raise ModelError(f'请求参数被拒绝（{error.code}）{tail}'
                             + (f'，问题字段：{raised}' if raised else ''),
                             status=error.code, code=code, param=param) from error
        raise ModelError(f'模型服务返回 {error.code}{tail or "：" + str(error.reason)}',
                         status=error.code, code=code, param=param) from error
    except urllib.error.URLError as error:
        raise ModelError(f'无法连接模型服务：{_short(str(error.reason))}') from error
    except TimeoutError as error:
        raise ModelError('模型响应超时，可在设置中调大超时时间') from error
    except OSError as error:
        raise ModelError(f'模型连接失败：{_short(str(error))}') from error
    if not body:
        return {}
    try:
        return json.loads(body.decode('utf-8'))
    except ValueError as error:
        raise ModelError('模型服务返回了无法解析的内容') from error


def _short(text: str | None, limit: int = 180) -> str:
    return ' '.join(str(text or '').split())[:limit]


def _headers(model: dict) -> dict:
    """Vendor-specific auth header.

    MiMo accepts either ``api-key`` or ``Authorization: Bearer``; the other
    vendors use the standard Bearer header. OpenRouter also likes an app label.
    """
    key = unprotect(model.get('api_key', ''))
    if not key:
        return {}
    vendor = model.get('vendor') or model.get('auth') or ''
    if model.get('auth') == 'api-key' or vendor == 'mimo':
        headers = {'api-key': key}
    else:
        headers = {'Authorization': 'Bearer ' + key}
    if vendor == 'openrouter':
        headers['HTTP-Referer'] = 'https://github.com/moect/moect'
        headers['X-Title'] = 'Moect AI'
    return headers


def _base(model: dict) -> str:
    return str(model.get('base_url') or '').rstrip('/')


def _token_param(model: dict) -> str:
    """Completion-length field for this model.

    A documented endpoint wins, because the same vendor can use different
    names on different hosts (SenseNova: ``max_tokens`` on the open platform,
    ``max_completion_tokens`` on the SenseCore compatible mode). A custom or
    self-hosted Base URL keeps whatever the saved configuration chose.
    """
    if model.get('kind') == 'ollama':
        return 'num_predict'
    vendor = str(model.get('vendor') or '')
    documented = catalog.endpoint_for(vendor, _base(model)).get('token_param')
    if documented:
        return str(documented)
    return (model.get('token_param')
            or catalog.token_param_for(vendor, _base(model))
            or ('max_completion_tokens' if vendor == 'mimo' else 'max_tokens'))


def _card(model: dict) -> dict:
    return catalog.model_card(model.get('vendor'), model.get('model'))


def _thinking_default(model: dict) -> bool:
    return bool(_card(model).get('thinking'))


def _can_toggle_thinking(model: dict) -> bool:
    """Only MiMo and SenseNova document an explicit thinking switch."""
    return str(model.get('vendor') or '') in ('mimo', 'sensenova')


def _sampling_locked(model: dict, thinking: bool | None) -> bool:
    """True when the vendor will ignore our temperature anyway."""
    if thinking is False:
        return False
    vendor = str(model.get('vendor') or '')
    if vendor not in FIXED_SAMPLING_WHEN_THINKING:
        return False
    return _thinking_default(model)


def _thinking_payload(model: dict, thinking: bool | None) -> dict:
    if thinking is None or not _can_toggle_thinking(model):
        return {}
    mode = 'enabled' if thinking else 'disabled'
    if str(model.get('vendor') or '') == 'mimo':
        return {'thinking': {'type': mode}}
    endpoint = catalog.endpoint_for(model.get('vendor'), _base(model))
    if endpoint.get('id') == 'compat':
        # The SenseCore compatible mode documents reasoning_effort, not the
        # thinking object that the open platform accepts.
        return {} if thinking else {'reasoning_effort': 'none'}
    return {'thinking': {'type': mode}}


def validate(model: dict, *, require_key: bool = True) -> None:
    """Reject configurations that the API would only fail on later.

    A wrong key family (MiMo ``tp-`` on a pay-as-you-go host), a missing key or
    a non-chat model id otherwise surfaces as a bare 401/404 that reads like a
    broken model instead of a configuration mistake.
    """
    name = str(model.get('model') or '').strip()
    if not name:
        raise ModelError('请先填写模型名称')
    if model.get('kind') == 'ollama' or model.get('local'):
        return
    key = unprotect(model.get('api_key') or '')
    if require_key and not key:
        raise ModelError('该模型尚未填写 API 密钥')
    mismatch = catalog.key_mismatch(model.get('vendor'), model.get('base_url'), key)
    if mismatch:
        raise ModelError(mismatch)
    card = _card(model)
    if card and not card.get('chat'):
        raise ModelError(f'{name} 不是对话模型：{card.get("note") or "请改用对话模型"}')


def complete(model: dict, messages: list[dict], *, temperature: float = 0.2,
             timeout: float = 120, max_tokens: int = 2048,
             thinking: bool | None = None) -> dict:
    """Send one completion and return the raw pieces callers need.

    ``text`` is the visible answer, ``reasoning`` the separate thinking block
    (MiMo uses ``reasoning_content``, SenseNova uses ``reasoning``), ``finish``
    the upstream stop reason and ``budget`` the output cap actually applied.
    ``thinking`` is tri-state: ``None`` keeps the vendor default, ``False`` asks
    for thinking to be disabled where the vendor documents a switch.
    """
    kind, base, name = model.get('kind'), _base(model), model.get('model')
    vendor = str(model.get('vendor') or '')
    budget = int(max_tokens)
    limit = catalog.output_limit(vendor, name)
    if limit and budget > limit:
        budget = limit
    reasoning: object = ''
    finish = ''
    usage: dict = {}
    if kind == 'ollama':
        body = {'model': name, 'messages': messages, 'stream': False,
                'options': {'temperature': temperature, 'num_predict': budget}}
        data = request_json(base + '/api/chat', body, timeout=timeout)
        message = data.get('message') if isinstance(data.get('message'), dict) else None
        text = (message or {}).get('content') or data.get('response') or ''
        finish = str(data.get('done_reason') or '')
    else:
        body = {'model': name, 'messages': messages, _token_param(model): budget,
                'stream': False}
        body.update(_thinking_payload(model, thinking))
        # MiMo forces temperature/top_p to its defaults while thinking is on;
        # omitting them keeps the request honest instead of silently overridden.
        if not _sampling_locked(model, thinking):
            body['temperature'] = temperature
        data = request_json(base + '/chat/completions', body, _headers(model), timeout=timeout)
        if isinstance(data.get('usage'), dict):
            usage = data['usage']
        choices = data.get('choices') if isinstance(data.get('choices'), list) else []
        message = (choices[0] or {}).get('message') if choices and isinstance(choices[0], dict) else {}
        finish = str((choices[0] or {}).get('finish_reason') or '') if choices else ''
        text = (message or {}).get('content') or ''
        if isinstance(text, list):
            text = ''.join(str(part.get('text') or '') if isinstance(part, dict) else str(part)
                           for part in text)
        reasoning = (message or {}).get('reasoning_content') or (message or {}).get('reasoning')
    return {'text': text.strip() if isinstance(text, str) else '',
            'reasoning': reasoning if isinstance(reasoning, str) else '',
            'finish': finish, 'budget': budget, 'usage': usage,
            'token_param': _token_param(model)}


def chat(model: dict, messages: list[dict], *, temperature: float = 0.2,
         timeout: float = 120, max_tokens: int = 2048,
         thinking: bool | None = None) -> str:
    """One completion with a retry when thinking consumes the whole budget.

    Reasoning models emit a thinking block before the answer and both share
    the same output cap. A cap that is fine for a plain model can therefore
    produce an empty answer with a successful HTTP status. Retrying once with a
    larger allowance gives the model room for the answer; only if that also
    fails is the limitation reported.
    """
    budget = _reasoning_budget(model, max_tokens)
    result = complete(model, messages, temperature=temperature, timeout=timeout,
                      max_tokens=budget, thinking=thinking)
    if result['text']:
        return result['text']
    if result['reasoning']:
        retry = _escalate(model, result)
        if retry:
            result = complete(model, messages, temperature=temperature, timeout=timeout,
                              max_tokens=retry, thinking=thinking)
            if result['text']:
                return result['text']
        # Still nothing but thinking. Vendors that document a switch can drop
        # the thinking block entirely, which is the reliable way to get an
        # answer when the reasoning length is unpredictable.
        if thinking is not False and _can_toggle_thinking(model):
            try:
                fallback = complete(model, messages, temperature=temperature,
                                    timeout=timeout, max_tokens=max_tokens,
                                    thinking=False)
            except ModelError:
                fallback = None
            if fallback and fallback['text']:
                return fallback['text']
    if result['reasoning']:
        raise ModelError(
            '推理模型的思考过程占满了输出上限（%d tokens），没有返回正文。'
            '已在 AI 设置中调高「单次输出上限」，或改用非推理模型。' % result['budget'])
    raise ModelError('模型没有返回内容，请检查模型名称与参数')


def _reasoning_budget(model: dict, asked: int) -> int:
    """Give reasoning models headroom beyond the answer budget.

    The caller asks for a visible-answer size; a model that thinks needs extra
    room for that block, otherwise the answer is starved on every request.
    """
    asked = max(1, int(asked))
    card = _card(model)
    allowance = int(card.get('reasoning_allowance') or 0)
    if allowance:
        return asked + allowance
    return asked * 2 if card.get('thinking') else asked


def _escalate(model: dict, result: dict) -> int:
    """Cap for the single retry, or 0 when no larger value is possible.

    The comparison uses the budget actually sent, because ``complete`` clamps
    to the vendor's documented output limit; retrying with the same clamped
    value would just fail again.
    """
    sent = int(result.get('budget') or 0)
    limit = catalog.output_limit(str(model.get('vendor') or ''), model.get('model'))
    target = sent * 2
    if limit:
        target = min(target, limit)
    return target if target > sent else 0


def embed(model: dict, texts: list[str], *, timeout: float = 120) -> list[list[float]]:
    if not texts:
        return []
    kind, base, name = model.get('kind'), _base(model), model.get('model')
    vectors: list[list[float]] = []
    if kind == 'ollama':
        for text in texts:
            data = request_json(base + '/api/embeddings', {'model': name, 'prompt': text}, timeout=timeout)
            vector = data.get('embedding')
            if not isinstance(vector, list) or not vector:
                raise ModelError('嵌入模型未返回向量，请确认模型已支持 embeddings 接口')
            vectors.append([float(value) for value in vector])
        return vectors
    data = request_json(base + '/embeddings', {'model': name, 'input': texts},
                        _headers(model), timeout=timeout)
    rows = data.get('data') if isinstance(data.get('data'), list) else []
    rows.sort(key=lambda row: row.get('index', 0) if isinstance(row, dict) else 0)
    for row in rows:
        vector = row.get('embedding') if isinstance(row, dict) else None
        if not isinstance(vector, list) or not vector:
            raise ModelError('嵌入模型未返回向量')
        vectors.append([float(value) for value in vector])
    if len(vectors) != len(texts):
        raise ModelError('嵌入结果数量与请求不一致')
    return vectors


def models(model: dict, timeout: float = 10) -> list[str]:
    base = _base(model)
    if model.get('kind') == 'ollama':
        data = request_json(base + '/api/tags', timeout=timeout)
        return sorted({str(row.get('name')) for row in data.get('models', [])
                       if isinstance(row, dict) and row.get('name')})
    data = request_json(base + '/models', headers=_headers(model), timeout=timeout)
    rows = data.get('data') if isinstance(data.get('data'), list) else []
    found = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = row.get('id') or row.get('name')
        if name:
            found.add(str(name))
    return sorted(found)


PROBE_PROMPT = '回复“就绪”两个字。'


def _probe(model: dict, timeout: float) -> dict:
    """Cheapest request that still proves key, model and parameters work.

    Thinking models spend the budget reasoning, so the probe disables thinking
    where the vendor documents a switch (MiMo, SenseNova). If a vendor rejects
    the switch, the request is retried without it rather than reported as a
    connection failure.
    """
    budget = 384 if _thinking_default(model) else 256
    attempts = [False, None] if _can_toggle_thinking(model) else [None]
    last: ModelError | None = None
    for thinking in attempts:
        try:
            probe = complete(model, [{'role': 'user', 'content': PROBE_PROMPT}],
                             temperature=0, timeout=timeout, max_tokens=budget,
                             thinking=thinking)
        except ModelError as error:
            last = error
            if error.status in (400, 422):
                continue
            raise
        if probe['text']:
            return probe
        if probe['reasoning'] and probe['finish'] == 'length':
            # Thinking ate the whole allowance; give it room before judging.
            roomy = complete(model, [{'role': 'user', 'content': PROBE_PROMPT}],
                             temperature=0, timeout=timeout,
                             max_tokens=max(budget * 4, 2048), thinking=thinking)
            if roomy['text'] or roomy['reasoning']:
                return roomy
        if probe['reasoning']:
            return probe
        last = ModelError('模型没有返回内容，请检查模型名称与参数')
    raise last or ModelError('模型没有返回内容，请检查模型名称与参数')


def check(model: dict, timeout: float = 15) -> dict:
    """Connectivity probe: validate settings, list models, then a short reply.

    Listing may be forbidden for some keys, so it is attempted but never
    fatal; the completion is the authoritative check.
    """
    started = time.monotonic()
    validate(model)
    found, listing_error = [], ''
    try:
        found = models(model, timeout=timeout)
    except ModelError as error:
        listing_error = str(error)
    probe = _probe(model, timeout=max(timeout, 60))
    reply = probe['text'] or '（仅返回思考内容）'
    name = model.get('model')
    endpoint = catalog.endpoint_for(model.get('vendor'), _base(model))
    return {'ok': True, 'models': found[:200], 'model_present': name in found if found else None,
            'listing_error': listing_error,
            'latency_ms': int((time.monotonic() - started) * 1000),
            'vendor': model.get('vendor'), 'reply': _short(reply, 40),
            'reasoning_only': not probe['text'], 'finish': probe['finish'],
            'local': bool(model.get('local')),
            'endpoint': endpoint.get('label') or _base(model),
            'base_url': _base(model), 'token_param': probe['token_param'],
            'budget': probe['budget'],
            'card': _card(model) or None}