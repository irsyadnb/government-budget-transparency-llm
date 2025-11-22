#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/config.py
#
# Konfigurasi shared untuk backend

from pathlib import Path
import os

# Backend root directory
BACKEND_ROOT = Path(__file__).resolve().parent

# Database paths
DUCKDB_PATH = os.getenv(
    "DUCKDB_PATH",
    str(BACKEND_ROOT / "warehouse" / "duckdb" / "apbd.duckdb")
)

CHROMA_DB_PATH = os.getenv(
    "CHROMA_DB_PATH",
    str(BACKEND_ROOT / "rag" / "chroma_db")
)

# Model configuration
DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "gemini-2.5-flash-lite")

# API configuration
API_HOST = os.getenv("HOST", "0.0.0.0")
API_PORT = int(os.getenv("PORT", "8000"))

# Frontend URL for CORS
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000")
