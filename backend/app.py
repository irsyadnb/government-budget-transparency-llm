#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/app.py
#
# FastAPI application untuk APBD Explorer
# Menyediakan endpoints untuk query natural language dan menghasilkan visualisasi

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
import os

# Import routes
from routes import health, meta, debug, query, orchestrator_route

# Create FastAPI app
app = FastAPI(
    title="APBD Explorer API",
    description="Natural language interface untuk eksplorasi data APBD Indonesia",
    version="1.0.0",
)

# Configure CORS
# In production, replace with specific origins
origins = [
    "http://localhost:3000",  # Next.js default
    "http://localhost:3001",
    "http://127.0.0.1:3000",
    os.getenv("FRONTEND_URL", ""),  # Allow env-based frontend URL
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins if origins[3] else ["*"],  # Allow all if no specific frontend URL
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(health.router, prefix="/api", tags=["health"])
app.include_router(meta.router, prefix="/api", tags=["meta"])
app.include_router(debug.router, prefix="/api/debug", tags=["debug"])
app.include_router(query.router, prefix="/api/query", tags=["query"])
app.include_router(orchestrator_route.router, prefix="/api", tags=["orchestrator"])

@app.get("/")
def root():
    return {
        "message": "APBD Explorer API",
        "version": "1.0.0",
        "docs": "/docs",
        "endpoints": {
            "health": "/api/health",
            "vega_spec": "/api/vega-spec (POST)",
            "query": "/api/query/trend, /api/query/top_regions",
        }
    }


if __name__ == "__main__":
    import uvicorn
    
    # Get port from environment or use default
    port = int(os.getenv("PORT", "8000"))
    host = os.getenv("HOST", "0.0.0.0")
    
    print(f"\n{'='*70}")
    print(f"APBD Explorer API Server")
    print(f"{'='*70}")
    print(f"Server running at: http://{host}:{port}")
    print(f"API docs available at: http://{host}:{port}/docs")
    print(f"{'='*70}\n")
    
    uvicorn.run(
        "app:app",
        host=host,
        port=port,
        reload=True,  # Enable auto-reload during development
        log_level="info",
    )
