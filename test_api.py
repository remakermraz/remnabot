import asyncio
from app.services.remnawave import RemnawaveClient

async def main():
    client = RemnawaveClient()

    print("Testing connection...")
    result = await client.get_all_users(page=1, size=5)
    print(result)

asyncio.run(main())