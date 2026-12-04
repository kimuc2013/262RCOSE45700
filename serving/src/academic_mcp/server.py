import argparse
import logging
import atexit
import os
from typing import Any, Annotated

from mcp.server.fastmcp import FastMCP, Context
from mcp.types import ToolAnnotations, CallToolResult

from .service import INSTRUCTIONS, build_service
from .runtime import ServingError
from .wire import ResponseDetail, tool_result
from mcp.server.fastmcp.exceptions import ToolError
from starlette.applications import Starlette
from starlette.middleware.gzip import GZipMiddleware


class ServingMCP(FastMCP):
    def streamable_http_app(self) -> Starlette:
        app = super().streamable_http_app()
        # Negotiate compression rather than changing the protocol payload.
        # Starlette excludes text/event-stream, so SSE is not buffered here.
        if os.getenv('SERVING_HTTP_GZIP', 'true').lower() == 'true':
            app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=4)
        return app


def create_server(host='127.0.0.1', port=8000):
    service = build_service()
    # FastMCP stateless HTTP enters the protocol lifespan per request, so a
    # pooled retriever must stay alive until this serving process exits.
    atexit.register(service.close)

    mcp = ServingMCP("KU Academic Evidence", host=host, port=port,
                  stateless_http=True, json_response=True)
    if service.telemetry is not None:
        from .live_metrics import register_routes
        register_routes(mcp, service.telemetry.path)
    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    async def measured(tool, ctx, call, arguments):
        if service.telemetry is None:
            return await call()
        request = ctx.request_context.request
        # Label only. This client-supplied marker grants no access/privileges.
        experiment = bool(request and request.headers.get('x-ku-experiment') in ('cache-benchmark-v1', 'agent-comparison-20261204'))
        return await service.telemetry.observe(tool, call, experiment=experiment, arguments=arguments)

    @mcp.tool(annotations=read_only, structured_output=True)
    async def get_academic_calendar(ctx: Context, semester: str, keyword: str = "", response_detail: ResponseDetail = "compact") -> Annotated[CallToolResult, dict[str, Any]]:
        """학기(YYYY-1 또는 YYYY-2)와 행사명으로 수집된 공식 일정을 조회합니다. 날짜를 추정하지 않습니다."""
        try:
            return tool_result(await measured('get_academic_calendar', ctx, lambda: service.acalendar(semester, keyword),
                dict(semester=semester, keyword=keyword, response_detail=response_detail)), response_detail)
        except ServingError as exc:
            raise ToolError(f'{exc.code}: {exc}') from exc

    @mcp.tool(annotations=read_only, structured_output=True)
    async def search_academic_info(ctx: Context, query: str, history: list[dict[str, str]] | None = None,
                             top_k: int = 5, semester: str | None = None, target: str | None = None, response_detail: ResponseDetail = "compact") -> Annotated[CallToolResult, dict[str, Any]]:
        """공개 학부 학사자료의 근거 후보와 URL을 반환합니다. status와 최신성 경고를 확인하세요.
        history는 이전 user/assistant 메시지입니다. 검색 모드는 응답의 retrieval_mode에 표시됩니다. evidence_available이면 원문으로 답할 수 있는 부분을 답하고 없는 사실은 추정하지 마세요.
        answer_context가 있으면 문서별 sources와 guidance를 사용하고 문서 제목의 적용 대상을 보존하세요.
        후속 질문은 클라이언트가 대화의 대상을 포함한 독립 질문으로 작성해 호출하세요.
        이미 독립된 질문은 사용자 원문 그대로 query에 전달하고 동의어로 바꾸거나 배경 설명을 덧붙이지 마세요.
        검색 개수를 별도로 요청받지 않았다면 기본 top_k=5를 사용하세요.
        기본 응답은 compact입니다. 상세 HTTP 진단이 필요한 경우에만 response_detail="full"을 사용하세요.
        """
        try:
            return tool_result(await measured('search_academic_info', ctx, lambda: service.asearch(query, history, top_k, semester, target),
                dict(query=query, history=history, top_k=top_k, semester=semester, target=target, response_detail=response_detail)), response_detail)
        except ServingError as exc:
            raise ToolError(f'{exc.code}: {exc}') from exc

    # Optional credentials stay in deployment environment, never in source.
    if os.getenv('ANSWER_BASE_URL') and os.getenv('ANSWER_MODEL'):
        from .answer import FinalAnswers
        final_answers = FinalAnswers(service, base_url=os.environ['ANSWER_BASE_URL'],
            model=os.environ['ANSWER_MODEL'], api_key=os.getenv('ANSWER_API_KEY',''),
            budget=float(os.getenv('ANSWER_BUDGET_SECONDS','1.85')),
            max_tokens=int(os.getenv('ANSWER_MAX_TOKENS','512')),
            reasoning_effort=os.getenv('ANSWER_REASONING_EFFORT') or None)
        atexit.register(final_answers.close)

        @mcp.tool(annotations=read_only, structured_output=True)
        async def answer_academic_question(ctx: Context, query: str, history: list[dict[str,str]] | None = None,
                top_k: int = 5, semester: str | None = None, target: str | None = None, response_detail: ResponseDetail = "compact") -> Annotated[CallToolResult, dict[str, Any]]:
            """근거 검색과 최종 문장 생성을 함께 수행합니다. display_verbatim=true면 answer와 citations를 그대로 표시하세요.
            answer_timeout은 답변 생성 실패이며 근거 부족이나 정답이 아닙니다. 이 도구 이후 클라이언트가 다시 생성하는 시간은 서버가 제어할 수 없습니다.
            """
            try:
                return tool_result(await measured('answer_academic_question', ctx, lambda: final_answers.answer(query,history,top_k,semester,target),
                    dict(query=query, history=history, top_k=top_k, semester=semester, target=target, response_detail=response_detail)), response_detail)
            except ServingError as exc:
                raise ToolError(f'{exc.code}: {exc}') from exc

    @mcp.prompt()
    def grounded_answer() -> str:
        """공식 근거에 한정하여 답변하도록 클라이언트에 제공하는 지침입니다."""
        return INSTRUCTIONS

    return mcp


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--transport', choices=['stdio', 'streamable-http'], default='stdio')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)  # stderr, never contaminate the stdio protocol
    create_server(args.host, args.port).run(transport=args.transport)


if __name__ == '__main__':
    main()
