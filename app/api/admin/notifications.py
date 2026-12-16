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
    return templates.TemplateResponse(
        request=request,
        name="notifications.html",
        context={
            "cafes": cafes,
            "has_demo_device": bool(settings.FCM_DEMO_DEVICE_TOKEN),
            "cafe_id": cafe_id,
            "title": title,
            "body": body,
            "error": error,
            "sent": request.query_params.get("sent") == "1",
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
    token = configured_device.get_secret_value() if configured_device else device_token.strip()
    if not title or not body or not token or len(token) > 4096:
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

    try:
        await run_in_threadpool(
            send_cafe_notification,
            project_id=settings.FCM_PROJECT_ID, token=token, cafe_id=cafe_id,
            title=title, body=body,
            access_token=settings.FCM_ACCESS_TOKEN.get_secret_value()
            if settings.FCM_ACCESS_TOKEN else None,
        )
    except PushDeliveryError as error:
        return await _form(
            request, db, cafe_id=cafe_id, title=title, body=body,
            error=str(error), status_code=502,
        )
    return RedirectResponse("/admin/notifications?sent=1", status_code=303)
