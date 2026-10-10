import asyncio
import os
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text
from dotenv import load_dotenv

load_dotenv()
engine = create_async_engine(os.getenv('DATABASE_URL'))

async def run():
    async with engine.begin() as conn:
        await conn.execute(text('DELETE FROM cafes'))
    await engine.dispose()

asyncio.run(run())
