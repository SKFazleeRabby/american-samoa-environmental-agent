"""HTTP access to the same agent used by the terminal chat."""
from typing import Annotated
from uuid import UUID
import json

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from api.chat_schemas import ChatRequest, ChatResponse
from ai_drought_agent.app.services.chat_service import ChatError, ChatService


router = APIRouter(prefix='/chat', tags=['Agent chat'])


def get_chat_service(request: Request) -> ChatService:
    return request.app.state.chat_service


Service = Annotated[ChatService, Depends(get_chat_service)]


@router.post('/stream', response_class=StreamingResponse,
             responses={200: {'content': {'text/event-stream': {}}}},
             summary='Stream public agent activity, draft answer text, evidence and the reviewed final reply')
def stream_chat(request: ChatRequest, service: Service):
    try:
        events = service.stream(request.message, request.conversation_id)
    except ChatError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail, headers=exc.headers) from None

    def encode():
        try:
            for event in events:
                yield 'data: ' + json.dumps(event, ensure_ascii=False, allow_nan=False) + '\n\n'
        finally:
            events.close()

    return StreamingResponse(encode(), media_type='text/event-stream', background=BackgroundTask(events.close), headers={
        'Cache-Control': 'no-cache, no-store', 'X-Accel-Buffering': 'no',
    })


@router.post('', response_model=ChatResponse, summary='Send a message to the routed AI agent',
             responses={404: {'description': 'Conversation unknown or expired'},
                        409: {'description': 'Conversation busy or turn limit reached'},
                        429: {'description': 'Model service rate limited; see Retry-After'},
                        503: {'description': 'Agent unavailable or session capacity reached'}})
def chat(request: ChatRequest, response: Response, service: Service):
    try:
        result = service.send(request.message, request.conversation_id)
    except ChatError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail, headers=exc.headers) from None
    response.headers['Cache-Control'] = 'no-store'
    return result


@router.delete('/{conversation_id}', status_code=204, summary='Forget a conversation')
def forget(conversation_id: UUID, service: Service):
    try:
        service.delete(conversation_id)
    except ChatError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None
    return Response(status_code=204)
