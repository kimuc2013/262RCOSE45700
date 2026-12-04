"""Presentation-only MCP envelopes. Never modify cached or model-facing results."""
import json
from typing import Any, Literal
from mcp.types import CallToolResult, TextContent

ResponseDetail = Literal['compact', 'full']
# These operational breakdowns stay in server telemetry and can be requested in
# full mode. Stage durations, counts, coverage, release and observation ID remain.
HTTP_DIAGNOSTICS = frozenset({'http_elapsed_ms', 'http_connections', 'http_bytes', 'http_timing_scope'})


def present(result: dict[str, Any], detail: ResponseDetail = 'compact') -> dict[str, Any]:
    if detail not in ('compact', 'full'):
        raise ValueError('response_detail must be compact or full')
    payload = dict(result)
    if isinstance(result.get('metrics'), dict):
        payload['metrics'] = {k: v for k, v in result['metrics'].items()
                              if detail == 'full' or k not in HTTP_DIAGNOSTICS}
        payload['metrics']['response_detail'] = detail + '-v1'
    if detail == 'compact' and isinstance(result.get('evidence'), list):
        evidence = []
        for row in result['evidence']:
            item = dict(row)
            # Embeddings are search internals, never a source for academic facts.
            item.pop('embedding', None)
            if item.get('section_original') == item.get('section'):
                item.pop('section_original', None)
            evidence.append(item)
        payload['evidence'] = evidence
    return payload


def tool_result(result: dict[str, Any], detail: ResponseDetail = 'compact') -> CallToolResult:
    payload = present(result, detail)
    # Keep the complete public JSON in both representations for text-only
    # clients. Only whitespace and explicitly documented diagnostics differ.
    text = json.dumps(payload, ensure_ascii=False, allow_nan=False,
                      **({'indent': 2} if detail == 'full' else {'separators': (',', ':')}))
    return CallToolResult(content=[TextContent(type='text', text=text)], structuredContent=payload)
