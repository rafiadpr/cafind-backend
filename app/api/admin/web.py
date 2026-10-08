import uuid
from datetime import datetime, timezone
from fastapi import APIRouter, Request, Depends, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db.database import get_db
from app.db.models import Cafe, Review

# Define the router and point Jinja2 to our templates directory
router = APIRouter(prefix="/admin", tags=["Admin Web"])
templates = Jinja2Templates(directory="app/templates/admin")

# ==========================================
# CAFES CRUD
# ==========================================

@router.get("/cafes", response_class=HTMLResponse)
async def admin_cafes_page(request: Request, db: AsyncSession = Depends(get_db)):
    """Render the Cafes management page."""
    result = await db.execute(select(Cafe).order_by(Cafe.name))
    cafes = result.scalars().all()
    return templates.TemplateResponse(
        request=request, 
        name="cafes.html", 
        context={"cafes": cafes}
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
    cafe_id: uuid.UUID,
    name: str = Form(...),
    address: str = Form(...),
    latitude: float = Form(0.0),
    longitude: float = Form(0.0),
    db: AsyncSession = Depends(get_db)
):
    """Handle the 'Edit Cafe' form submission."""
    cafe = await db.get(Cafe, cafe_id)
    if cafe:
        cafe.name = name
        cafe.address = address
        cafe.latitude = latitude
        cafe.longitude = longitude
        await db.commit()
    return RedirectResponse(url="/admin/cafes", status_code=303)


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
async def admin_reviews_page(request: Request, db: AsyncSession = Depends(get_db)):
    """Render the Reviews management page."""
    # We need to load cafes to display cafe.name in the table, and for the add/edit dropdowns
    rev_result = await db.execute(
        select(Review).options(selectinload(Review.cafe)).order_by(Review.published_at.desc())
    )
    reviews = rev_result.scalars().all()
    
    # We also need a plain list of cafes for the Add/Edit forms
    cafe_result = await db.execute(select(Cafe).order_by(Cafe.name))
    cafes = cafe_result.scalars().all()
    
    return templates.TemplateResponse(
        request=request, 
        name="reviews.html", 
        context={"reviews": reviews, "cafes": cafes}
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
