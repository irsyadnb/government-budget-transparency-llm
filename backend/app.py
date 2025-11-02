from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import ORJSONResponse
from .routes.health import router as health_router
from .routes.meta import router as meta_router
from .routes.query import router as query_router
from .routes.debug import router as debug_router

app = FastAPI(title="APBD-AI BE", default_response_class=ORJSONResponse)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

app.include_router(health_router, prefix="/health", tags=["health"])
app.include_router(meta_router,  prefix="/meta",   tags=["meta"])
app.include_router(query_router, prefix="/query",  tags=["query"])
app.include_router(debug_router, prefix="/debug", tags=["debug"])
