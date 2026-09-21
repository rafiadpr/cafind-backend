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
