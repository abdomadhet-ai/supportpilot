from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api import actions, analytics, auth, channels, ingest, kb, tickets, users
from app.api import settings as settings_api
from app.config import get_settings
from app.db.session import get_db

settings = get_settings()

app = FastAPI(title="SupportPilot API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

API_PREFIX = "/api/v1"
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(users.router, prefix=API_PREFIX)
app.include_router(channels.router, prefix=API_PREFIX)
app.include_router(ingest.router, prefix=API_PREFIX)
app.include_router(kb.router, prefix=API_PREFIX)
app.include_router(tickets.router, prefix=API_PREFIX)
app.include_router(actions.router, prefix=API_PREFIX)
app.include_router(settings_api.router, prefix=API_PREFIX)
app.include_router(analytics.router, prefix=API_PREFIX)

MAX_REQUEST_BYTES = 512 * 1024
# KB uploads may be larger; the parser enforces its own 10 MB limit.
UPLOAD_PATHS = ("/api/v1/kb/documents",)
MAX_UPLOAD_BYTES = 11 * 1024 * 1024
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


@app.middleware("http")
async def limit_request_size(request: Request, call_next):
    # Rejects oversized bodies early. Uvicorn behind a proxy should also cap body size.
    length = request.headers.get("content-length")
    limit = MAX_UPLOAD_BYTES if request.url.path.startswith(UPLOAD_PATHS) else MAX_REQUEST_BYTES
    if length and length.isdigit() and int(length) > limit:
        return JSONResponse({"detail": "Request body too large"}, status_code=413)
    if request.method in ("POST", "PUT", "PATCH") and not length \
            and "chunked" in request.headers.get("transfer-encoding", "").lower():
        # A chunked body has no declared size, so the check above cannot apply.
        return JSONResponse({"detail": "Content-Length required"}, status_code=411)
    response = await call_next(request)
    for header, value in SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    return response


@app.get("/healthz", tags=["health"])
def healthz(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
