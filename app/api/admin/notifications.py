from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.database import get_db
from app.db.models import Cafe
from app.services.fcm import PushDeliveryError, send_cafe_notification

router = APIRouter(prefix="/admin/notifications", tags=["Admin Notifications"])
templates = Jinja2Templates(
    directory=str(Path(__file__).resolve().parents[2] / "templates" / "admin")
)


def _parse_tokens(raw: str) -> list[str]:
    tokens: list[str] = []
    seen: set[str] = set()
    for part in raw.replace("\r", "\n").replace(",", "\n").split("\n"):
        token = part.strip()
        if token and token not in seen:
            seen.add(token)
            tokens.append(token)
    return tokens


async def _form(
    request: Request,
    db: AsyncSession,
    *,
    cafe_id: UUID | None = None,
    title: str = "",
    body: str = "",
    error: str | None = None,
    status_code: int = 200,
):
    cafes = (await db.execute(select(Cafe.id, Cafe.name, Cafe.address).order_by(Cafe.name, Cafe.id))).all()
    settings = get_settings()
    demo_tokens = _parse_tokens(settings.FCM_DEMO_DEVICE_TOKEN.get_secret_value()) if settings.FCM_DEMO_DEVICE_TOKEN else []
    sent_param = request.query_params.get("sent", "")
    sent_count = int(sent_param) if sent_param.isdigit() else 0
    return templates.TemplateResponse(
        request=request,
        name="notifications.html",
        context={
            "cafes": cafes,
            "has_demo_device": bool(demo_tokens),
            "demo_device_count": len(demo_tokens),
            "cafe_id": cafe_id,
            "title": title,
            "body": body,
            "error": error,
            "sent": sent_count > 0,
            "sent_count": sent_count,
        },
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


@router.get("", response_class=HTMLResponse)
async def notifications_page(request: Request, db: AsyncSession = Depends(get_db)):
    return await _form(request, db)


@router.post("", response_class=HTMLResponse)
async def send_notification(
    request: Request,
    cafe_id: Annotated[UUID, Form()],
    title: Annotated[str, Form(max_length=100)],
    body: Annotated[str, Form(max_length=240)],
    db: AsyncSession = Depends(get_db),
    device_token: Annotated[str, Form()] = "",
):
    settings = get_settings()
    title, body = title.strip(), body.strip()
    configured_device = settings.FCM_DEMO_DEVICE_TOKEN
    tokens = _parse_tokens(configured_device.get_secret_value() if configured_device else device_token)
    if not title or not body or not tokens or any(len(t) > 4096 for t in tokens):
        return await _form(
            request, db, cafe_id=cafe_id, title=title, body=body,
            error="Isi judul, pesan, dan perangkat tujuan.", status_code=422,
        )
    if await db.get(Cafe, cafe_id) is None:
        return await _form(
            request, db, title=title, body=body,
            error="Kafe tidak ditemukan. Pilih kafe yang masih ada.", status_code=404,
        )
    if not settings.FCM_PROJECT_ID:
        return await _form(
            request, db, cafe_id=cafe_id, title=title, body=body,
            error="Proyek Firebase belum diatur di backend. Isi FCM_PROJECT_ID lalu coba lagi.",
            status_code=503,
        )

    access_token = settings.FCM_ACCESS_TOKEN.get_secret_value() if settings.FCM_ACCESS_TOKEN else None
    sent_count = 0
    last_error: str | None = None
    for token in tokens:
        try:
            await run_in_threadpool(
                send_cafe_notification,
                project_id=settings.FCM_PROJECT_ID, token=token, cafe_id=cafe_id,
                title=title, body=body,
                access_token=access_token,
            )
            sent_count += 1
        except PushDeliveryError as error:
            last_error = str(error)
    if sent_count == 0:
        return await _form(
            request, db, cafe_id=cafe_id, title=title, body=body,
            error=last_error or "Gagal mengirim notifikasi ke Firebase.", status_code=502,
        )
    return RedirectResponse(f"/admin/notifications?sent={sent_count}", status_code=303)
