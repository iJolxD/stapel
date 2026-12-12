"""Startet Stapel (Port 8000) und den Website-Server (Port 8001) in einem Prozess."""
import asyncio
import os

import uvicorn

from .main import app, sites_app


async def main():
    common = dict(host="0.0.0.0", proxy_headers=True, forwarded_allow_ips="*", log_level=os.environ.get("STAPEL_LOG", "info"))
    servers = [uvicorn.Server(uvicorn.Config(app, port=8000, **common)),
               uvicorn.Server(uvicorn.Config(sites_app, port=8001, **common))]
    await asyncio.gather(*(s.serve() for s in servers))


if __name__ == "__main__":
    asyncio.run(main())
