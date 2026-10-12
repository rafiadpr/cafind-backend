import asyncio
import asyncpg
from app.config import get_settings

async def add_enum_values():
    settings = get_settings()
    # Parse asyncpg url from settings.database_url (replace postgresql+asyncpg:// with postgresql://)
    db_url = str(settings.DATABASE_URL).replace("postgresql+asyncpg://", "postgresql://")
    conn = await asyncpg.connect(db_url)
    
    for val in ["facility", "food_beverage"]:
        try:
            await conn.execute(f"ALTER TYPE aspectenum ADD VALUE IF NOT EXISTS '{val}';")
            print(f"Successfully ensured '{val}' in aspectenum")
        except Exception as e:
            print(f"Notice on adding '{val}': {e}")
            
    rows = await conn.fetch("SELECT enumlabel FROM pg_enum JOIN pg_type ON pg_enum.enumtypid=pg_type.oid WHERE typname='aspectenum'")
    print("Current aspectenum in DB:", [r[0] for r in rows])
    await conn.close()

if __name__ == "__main__":
    asyncio.run(add_enum_values())
