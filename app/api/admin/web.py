from pathlib import Path
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal
from fastapi import APIRouter, Request, Depends, Form, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_
from sqlalchemy.orm import selectinload, joinedload, noload, load_only

from app.db.database import get_db
from app.db.models import Cafe, Review
from app.schemas.cafe import CafeNotificationPromo
from app.services.review_pagination import pagination_context

# Define the router and point Jinja2 to our templates directory
router = APIRouter(prefix="/admin", tags=["Admin Web"])
templates = Jinja2Templates(directory=str(Path(__file__).resolve().parents[2] / "templates" / "admin"))
WIB = timezone(timedelta(hours=7))

@router.get("", response_class=HTMLResponse)
@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, db: AsyncSession = Depends(get_db)):
    cafe_stats = (await db.execute(select(func.count(Cafe.id), func.avg(func.nullif(Cafe.rating, 0))))).one()
    review_stats = (await db.execute(select(func.count(Review.id), func.count(Review.id).filter(Review.is_processed.is_(True))))).one()
    top_cafes = (await db.execute(select(Cafe).order_by(Cafe.rating.desc(), Cafe.review_count.desc()).limit(5))).scalars().all()
    latest_reviews = (await db.execute(select(Review).options(selectinload(Review.cafe)).order_by(Review.published_at.desc()).limit(4))).scalars().all()
    distribution = (await db.execute(select(func.floor(Review.rating).label("stars"), func.count(Review.id)).group_by("stars"))).all()
    counts = {int(stars): count for stars, count in distribution if stars is not None}
    total, processed = review_stats
    return templates.TemplateResponse(request=request, name="dashboard.html", context={
        "total_cafes": cafe_stats[0], "average_rating": cafe_stats[1] or 0,
        "total_reviews": total, "processed_reviews": processed,
        "top_cafes": top_cafes, "latest_reviews": latest_reviews,
        "distribution": [(stars, counts.get(stars, 0), round(counts.get(stars, 0) / total * 100) if total else 0) for stars in range(5, 0, -1)],
    })


# ==========================================
# CAFES CRUD
# ==========================================

@router.get("/cafes", response_class=HTMLResponse)
async def admin_cafes_page(request: Request, db: AsyncSession = Depends(get_db)):
    """Render the Cafes management page."""
    return await _render_cafes(request, db)


def _promo_form_values(promo: dict[str, str] | None) -> dict[str, str]:
    if not promo:
        return {"promo_summary": "", "promo_source_url": "", "promo_ends_at": ""}

    ends_at = datetime.fromisoformat(promo["ends_at"]).astimezone(WIB)
    return {
        "promo_summary": promo["summary"],
        "promo_source_url": promo["source_url"],
        "promo_ends_at": ends_at.strftime("%Y-%m-%dT%H:%M"),
    }


async def _render_cafes(
    request: Request,
    db: AsyncSession,
    *,
    edit_cafe_id: uuid.UUID | None = None,
    edit_values: dict | None = None,
    edit_error: str | None = None,
):
    result = await db.execute(select(Cafe).order_by(Cafe.name))
    cafes = result.scalars().all()
    return templates.TemplateResponse(
        request=request,
        name="cafes.html",
        context={
            "cafes": cafes,
            "promo_forms": {cafe.id: _promo_form_values(cafe.notification_promo) for cafe in cafes},
            "edit_cafe_id": edit_cafe_id,
            "edit_values": edit_values,
            "edit_error": edit_error,
        },
        status_code=422 if edit_error else 200,
    )


@router.post("/cafes/create")
async def create_cafe(
    name: str = Form(...),
    address: str = Form(...),
    latitude: float = Form(0.0),
    longitude: float = Form(0.0),
    db: AsyncSession = Depends(get_db)
):
    """Handle the 'Add New Cafe' form submission."""
    new_cafe = Cafe(
        id=uuid.uuid4(),
        name=name,
        address=address,
        latitude=latitude,
        longitude=longitude,
        rating=0.0,
        review_count=0
    )
    db.add(new_cafe)
    await db.commit()
    return RedirectResponse(url="/admin/cafes", status_code=303)


@router.post("/cafes/{cafe_id}/edit")
async def edit_cafe(
    request: Request,
    cafe_id: uuid.UUID,
    name: str = Form(...),
    address: str = Form(...),
    latitude: float = Form(0.0),
    longitude: float = Form(0.0),
    promo_summary: str = Form(""),
    promo_source_url: str = Form(""),
    promo_ends_at: str = Form(""),
    remove_promo: bool = Form(False),
    db: AsyncSession = Depends(get_db)
):
    """Handle the 'Edit Cafe' form submission."""
    cafe = await db.get(Cafe, cafe_id)
    if cafe is None:
        return RedirectResponse(url="/admin/cafes", status_code=303)

    fields = {"name": name, "address": address, "latitude": latitude, "longitude": longitude}
    promo_fields = {
        "promo_summary": promo_summary.strip(),
        "promo_source_url": promo_source_url.strip(),
        "promo_ends_at": promo_ends_at.strip(),
    }
    if remove_promo:
        cafe.notification_promo = None
    elif any(promo_fields.values()) and promo_fields != _promo_form_values(cafe.notification_promo):
        try:
            cafe.notification_promo = _parse_promo(promo_fields)
        except ValueError as error:
            return await _render_cafes(
                request, db,
                edit_cafe_id=cafe_id,
                edit_values={**fields, **promo_fields},
                edit_error=str(error),
            )

    for field, value in fields.items():
        setattr(cafe, field, value)
    await db.commit()
    return RedirectResponse(url="/admin/cafes", status_code=303)


def _parse_promo(fields: dict[str, str]) -> dict[str, str]:
    if not all(fields.values()):
        raise ValueError("Lengkapi ringkasan promo, tautan sumber, dan tanggal kedaluwarsa.")
    if len(fields["promo_summary"]) > 100:
        raise ValueError("Ringkasan promo terlalu panjang. Gunakan maksimal 100 karakter.")

    try:
        ends_at = datetime.strptime(fields["promo_ends_at"], "%Y-%m-%dT%H:%M").replace(tzinfo=WIB)
    except ValueError as error:
        raise ValueError("Pilih tanggal dan jam kedaluwarsa yang valid.") from error

    try:
        return CafeNotificationPromo(
            summary=fields["promo_summary"],
            source_url=fields["promo_source_url"],
            ends_at=ends_at,
        ).model_dump(mode="json")
    except ValidationError as error:
        raise ValueError("Masukkan tautan sumber yang valid dan diawali https:// atau http://.") from error


@router.post("/cafes/{cafe_id}/delete")
async def delete_cafe(cafe_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """Handle the 'Delete Cafe' button submission."""
    cafe = await db.get(Cafe, cafe_id)
    if cafe:
        await db.delete(cafe)
        await db.commit()
    return RedirectResponse(url="/admin/cafes", status_code=303)

# ==========================================
# REVIEWS CRUD
# ==========================================

@router.get("/reviews", response_class=HTMLResponse)
async def admin_reviews_page(
    request: Request,
    db: AsyncSession = Depends(get_db),
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    q: Annotated[str, Query(max_length=200)] = '',
    status: Literal['', 'processed', 'pending'] = '',
):
    """Fetch only one page, with search and status filtering in PostgreSQL."""
    q = q.strip()
    filters = []
    if q:
        filters.append(or_(Review.author_name.icontains(q, autoescape=True),
            Review.text.icontains(q, autoescape=True), Cafe.name.icontains(q, autoescape=True)))
    if status:
        filters.append(Review.is_processed.is_(status == 'processed'))
    total = (await db.execute(select(func.count(Review.id)).join(Cafe).where(*filters))).scalar_one()
    pagination = pagination_context(total, page, page_size, q, status)
    reviews = (await db.execute(
        select(Review).join(Cafe).where(*filters)
        .options(joinedload(Review.cafe).load_only(Cafe.id, Cafe.name), noload(Review.aspect_sentiments))
        .order_by(Review.published_at.desc(), Review.id.desc())
        .limit(page_size).offset((pagination['page'] - 1) * page_size)
    )).scalars().all()
    cafes = (await db.execute(select(Cafe).options(load_only(Cafe.id, Cafe.name)).order_by(Cafe.name))).scalars().all()
    return templates.TemplateResponse(
        request=request, name="reviews.html",
        context={"reviews": reviews, "cafes": cafes, 'pagination': pagination},
    )


@router.post("/reviews/create")
async def create_review(
    cafe_id: uuid.UUID = Form(...),
    author_name: str = Form(...),
    rating: float = Form(...),
    text: str = Form(...),
    published_at: str = Form(...), # Comes as 'YYYY-MM-DD' from HTML input type="date"
    db: AsyncSession = Depends(get_db)
):
    """Handle the 'Add New Review' form submission."""
    pub_date = datetime.strptime(published_at, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    new_review = Review(
        id=uuid.uuid4(),
        cafe_id=cafe_id,
        author_name=author_name,
        rating=rating,
        text=text,
        raw_text=text,
        published_at=pub_date,
        likes=0,
        is_processed=False
    )
    db.add(new_review)
    await db.commit()
    return RedirectResponse(url="/admin/reviews", status_code=303)


@router.post("/reviews/{review_id}/edit")
async def edit_review(
    review_id: uuid.UUID,
    cafe_id: uuid.UUID = Form(...),
    author_name: str = Form(...),
    rating: float = Form(...),
    text: str = Form(...),
    published_at: str = Form(...),
    db: AsyncSession = Depends(get_db)
):
    """Handle the 'Edit Review' form submission."""
    review = await db.get(Review, review_id)
    if review:
        pub_date = datetime.strptime(published_at, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        review.cafe_id = cafe_id
        review.author_name = author_name
        review.rating = rating
        review.text = text
        review.published_at = pub_date
        # If the text changed, we might want to flag it for re-processing in ML
        if review.text != review.raw_text:
            review.is_processed = False
        await db.commit()
    return RedirectResponse(url="/admin/reviews", status_code=303)


@router.post("/reviews/{review_id}/delete")
async def delete_review(review_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """Handle the 'Delete Review' button submission."""
    review = await db.get(Review, review_id)
    if review:
        await db.delete(review)
        await db.commit()
    return RedirectResponse(url="/admin/reviews", status_code=303)
