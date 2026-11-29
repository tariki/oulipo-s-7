"""GET /healthz と GET /readyz(HealthRouter)。

- /healthz: HTTPが応答できれば200を返す。辞書の読み込み中も200
- /readyz: 変換用辞書の読み込みが終わっていれば200、終わる前は503。ホスティング先の起動確認に使う。
  Cloud Run では、起動確認が通るまでの間だけ CPU が十分に割り当てられるため、辞書の読み込みを
  その間に済ませる(docs/architecture.md「コールドスタート対策」)

どちらも API仕様書には載せない(docs/functional-design.md「HealthRouter」)。
/api/ の外に置き、利用制限・起動中の503(StartupGate)・リクエストのログの対象にしない。
"""

import threading

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter()


@router.get("/healthz", include_in_schema=False)
async def get_health() -> dict[str, str]:
    """HTTPが応答できれば200を返す。変換が混んでいても詰まらないよう非同期関数にする。"""
    return {"status": "ok"}


@router.get("/readyz", include_in_schema=False)
async def get_ready(request: Request) -> JSONResponse:
    """辞書の読み込みが終わっていれば200、終わる前は503を返す。"""
    ready: threading.Event = request.app.state.ready
    if ready.is_set():
        return JSONResponse({"status": "ready"})
    return JSONResponse({"status": "starting"}, status_code=503)
