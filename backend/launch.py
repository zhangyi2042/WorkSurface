from __future__ import annotations

import os

import uvicorn

from main import app


if __name__ == "__main__":
    host = os.environ.get("WORKSURFACE_BACKEND_HOST", "127.0.0.1")
    port = int(os.environ.get("WORKSURFACE_BACKEND_PORT", "728"))
    uvicorn.run(app, host=host, port=port, reload=False)
