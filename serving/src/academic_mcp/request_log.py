"""Bounded, redacted tool payloads for the owner-only request inspector.

These are MCP tool executions, not HTTP access logs or client LLM answers.
Never accepts headers, credentials, or conversation bodies as input.
"""
import json
import re
import sqlite3
import time
from pathlib import Path

TOOLS = ('search_academic_info', 'answer_academic_question', 'get_academic_calendar')
FAILURES = ('error', 'cancelled', 'answer_timeout', 'SERVER_BUSY', 'QUEUE_TIMEOUT')
SUCCESS = ('answered', 'found', 'evidence_available')
MAX_BYTES = 24576
PRIVATE = re.compile(r'비밀번호|인증키|주민\s*등록|주민번호|내\s*(?:성적|학번|성적표|시간표)|제\s*(?:성적|학번)|password|bearer|access[_ -]?token|api[_ -]?key|\bMCP_[A-Z_]*TOKEN\b|authorization', re.I)
PATTERNS = [
    (re.compile(r'Bearer\s+[A-Za-z0-9._~+/=-]+', re.I), 'Bearer [REDACTED]'),
    (re.compile(r'\b(?:sk-|gh[pousr]_|github_pat_)[A-Za-z0-9_-]{8,}\b'), '[SECRET]'),
    (re.compile(r'\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b'), '[TOKEN]'),
    (re.compile(r'[\w.+-]{1,128}@[\w.-]{1,253}\.[A-Za-z]{2,24}'), '[EMAIL]'),
    (re.compile(r'(?<!\d)(?:01[016789]|02|0[3-6][1-5])[- .]?\d{3,4}[- .]?\d{4}(?!\d)'), '[PHONE]'),
    (re.compile(r'(?<!\d)\d{6}[- ]?[1-8]\d{6}(?!\d)'), '[PERSONAL_ID]'),
    (re.compile(r'(?<!\d)(?:19|20)\d{6,8}(?!\d)'), '[STUDENT_ID]'),
]
DENIED_KEYS = re.compile(r'^(?:embedding|history|authorization|cookie|set-cookie|token|access[_-]?token|refresh[_-]?token)$|secret|password|api[_-]?key', re.I)


def redact(text):
    has_digits = bool(re.search(r'\d', text))
    for pattern, replacement in PATTERNS:
        if replacement == '[EMAIL]' and '@' not in text:
            continue
        if replacement in ('[PHONE]', '[PERSONAL_ID]', '[STUDENT_ID]') and not has_digits:
            continue
        text = pattern.sub(replacement, text)
    return text


def capture(tool, arguments, result, values):
    """Returns an independent JSON-safe copy; never mutates the tool response."""
    arguments = arguments or {}
    if result is not None:
        from .wire import present
        result = present(result, arguments.get('response_detail', 'compact'))
    query = str(arguments.get('query', arguments.get('keyword', '')))[:4000]
    private = bool(PRIVATE.search(query)) or (result or {}).get('status') == 'login_required'
    omitted = []
    budget = [MAX_BYTES - 4096]

    def clean(value, path='', depth=0):
        if depth > 9 or budget[0] <= 0:
            omitted.append(path)
            return '[TRUNCATED]'
        if isinstance(value, str):
            limit = min(2400, max(0, budget[0] // 4))
            if len(value) > limit:
                omitted.append(path)
            # Bound work before regex redaction as well as before storage.
            text = redact(value[:limit]) + ('…' if len(value) > limit else '')
            budget[0] -= len(text.encode()) + 16
            return text
        if isinstance(value, dict):
            out = {}
            for k, v in list(value.items())[:60]:
                if DENIED_KEYS.search(str(k)):
                    continue
                out[str(k)] = clean(v, path + '.' + str(k), depth + 1)
                if budget[0] <= 0:
                    omitted.append(path)
                    break
            return out
        if isinstance(value, (list, tuple)):
            if len(value) > 10:
                omitted.append(path)
            out = []
            for i, item in enumerate(value[:10]):
                out.append(clean(item, path + f'[{i}]', depth + 1))
                if budget[0] <= 0:
                    break
            return out
        if value is None or type(value) in (bool, int, float):
            budget[0] -= 16
            return value
        return None

    request = {k: arguments[k] for k in ('query', 'keyword', 'semester', 'target', 'top_k', 'response_detail') if k in arguments}
    # A history count supports diagnosis without retaining other users' messages.
    request['history_messages'] = len(arguments.get('history') or [])
    if private:
        request = {'body': '[개인정보 관련 질문 본문 미보관]', 'history_messages': request['history_messages']}
        response = {'status': values.get('status'), 'body': '[개인정보 관련 응답 본문 미보관]'}
        display_query = '[개인정보 관련 질문 본문 미보관]'
    else:
        request = clean(request, 'request')
        display_query = redact(query)[:500]
        response = clean(result or {'status': values.get('status'), 'error_type': values.get('error_type'),
                                   'error_code': values.get('error_code')}, 'response')
    metrics = (result or {}).get('metrics') or {}
    summary = {k: values.get(k) for k in ('status', 'elapsed_ms', 'cache_hit', 'retrieval_cache_hit',
        'semantic_cache_hit', 'coalesced', 'model_calls', 'shared_model_calls', 'model_calls_complete',
        'model_free_response', 'server_version', 'error_type') if k in values}
    summary.update(tool=tool, query=display_query, request_id=metrics.get('request_id', (result or {}).get('request_id')))
    data = {'summary': summary, 'request': request, 'response': response,
            'privacy': {'policy': 'redacted-v1', 'private_body_omitted': private,
                        'truncated': bool(omitted), 'truncated_fields': omitted[:30],
                        'scope': 'server_tool_response; client_final_answer_not_collected'}}
    if len(json.dumps(data, ensure_ascii=False).encode()) > MAX_BYTES:
        data['response'] = {'status': values.get('status'), 'body': '[응답 크기 제한으로 본문 생략]'}
        data['privacy']['truncated'] = True
    return data


def read_requests(path, *, hours=1, traffic='all', tool='all', outcome='all', cache='all', q='', before_id=None, limit=50, detail_id=None):
    if hours not in (.25, 1, 24) or traffic not in ('all', 'live', 'experiment') or tool not in ('all', *TOOLS):
        raise ValueError('invalid_filter')
    if outcome not in ('all', 'success', 'failure', 'review') or cache not in ('all', 'hit', 'miss', 'model_free'):
        raise ValueError('invalid_filter')
    if len(q) > 200 or not 1 <= limit <= 100 or (before_id is not None and before_id < 1):
        raise ValueError('invalid_filter')
    now = time.time()
    empty = {'items': [], 'next_before_id': None, 'matched': 0,
             'capture': {'enabled': False, 'retention_hours': 24, 'max_rows': 5000, 'policy': 'redacted-v1'}, 'as_of': now}
    if not Path(path).is_file():
        return empty
    with sqlite3.connect('file:' + str(Path(path).resolve()) + '?mode=ro', uri=True, timeout=.2) as db:
        db.execute('PRAGMA query_only=ON')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='request_details'").fetchone():
            return empty
        meta = db.execute('SELECT payload FROM request_log_state ORDER BY updated DESC LIMIT 1').fetchone()
        if meta:
            empty['capture'] = json.loads(meta[0])
        cutoff = now - 3600 * min(hours, empty['capture']['retention_hours'])
        where, args = ['ts >= ?'], [cutoff]
        if detail_id:
            if not re.fullmatch(r'[0-9a-f]{32}', detail_id):
                raise ValueError('invalid_id')
            row = db.execute('SELECT id,ts,trace_id,traffic,payload FROM request_details WHERE trace_id=? AND ts>=?', (detail_id, cutoff)).fetchone()
            if not row:
                return None
            attempts = db.execute("SELECT ts,payload FROM telemetry_events WHERE trace_id=? AND kind='api' AND ts>=? ORDER BY id LIMIT 30", (detail_id, cutoff)).fetchall()
            return dict(id=row[0], ts=row[1], observation_id=row[2], traffic=row[3],
                        api_attempts=[dict(ts=ts, **json.loads(payload)) for ts, payload in attempts],
                        api_attempts_scope='physical work on this trace; shared work can belong to another trace; may complete after response',
                        **json.loads(row[4]))
        if traffic != 'all':
            where.append('traffic=?'); args.append(traffic)
        if tool != 'all':
            where.append('tool=?'); args.append(tool)
        if outcome == 'success':
            where.append("status IN ('answered','found','evidence_available')")
        elif outcome == 'failure':
            where.append("status IN ('error','cancelled','answer_timeout','SERVER_BUSY','QUEUE_TIMEOUT')")
        elif outcome == 'review':
            where.append("status NOT IN ('answered','found','evidence_available','error','cancelled','answer_timeout','SERVER_BUSY','QUEUE_TIMEOUT')")
        if cache != 'all':
            clause = {'hit': "json_extract(payload,'$.summary.cache_hit')=1 OR json_extract(payload,'$.summary.retrieval_cache_hit')=1",
                      'miss': "COALESCE(json_extract(payload,'$.summary.cache_hit'),0)=0 AND COALESCE(json_extract(payload,'$.summary.retrieval_cache_hit'),0)=0",
                      'model_free': "json_extract(payload,'$.summary.model_free_response')=1"}[cache]
            where.append('(' + clause + ')')
        if q:
            where.append("(query_text LIKE ? ESCAPE '!' OR trace_id=?)")
            args.extend(['%' + q.replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%', q])
        condition = ' AND '.join(where)
        empty['matched'] = db.execute('SELECT count(*) FROM request_details WHERE ' + condition, args).fetchone()[0]
        if before_id is not None:
            condition += ' AND id<?'; args.append(before_id)
        rows = db.execute("SELECT id,ts,trace_id,traffic,json_extract(payload,'$.summary') FROM request_details WHERE " + condition + ' ORDER BY id DESC LIMIT ?', [*args, limit + 1]).fetchall()
        more = len(rows) > limit
        empty['items'] = [dict(id=r[0], ts=r[1], observation_id=r[2], traffic=r[3], **json.loads(r[4])) for r in rows[:limit]]
        empty['next_before_id'] = rows[limit-1][0] if more else None
        return empty
