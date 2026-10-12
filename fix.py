import asyncio
import asyncpg

async def reset_database():
    # Connect to the default 'postgres' database to manage 'cafind'
    conn = await asyncpg.connect("postgresql://postgres:andre123@localhost:5434/postgres")
    
    # 1. Force close any active connections to cafind (like DBeaver or old runs)
    await conn.execute("""
        SELECT pg_terminate_backend(pg_stat_activity.pid)
        FROM pg_stat_activity
        WHERE pg_stat_activity.datname = 'cafind' AND pid <> pg_backend_pid();
    """)
    
    # 2. Drop and recreate the database
    await conn.execute("DROP DATABASE IF EXISTS cafind;")
    await conn.execute("CREATE DATABASE cafind;")
    
    await conn.close()
    print("Success: The 'cafind' database has been completely wiped and recreated!")

asyncio.run(reset_database())