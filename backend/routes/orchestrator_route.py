#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/routes/orchestrator_route.py
#
# FastAPI route untuk orchestrator pipeline
# Endpoint: POST /api/vega-spec

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from typing import Any, Dict, Optional
import traceback

from orchestrator import Orchestrator

router = APIRouter()

# Global orchestrator instance (reused across requests)
_orchestrator: Optional[Orchestrator] = None


def get_orchestrator() -> Orchestrator:
    """Get or create orchestrator instance."""
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = Orchestrator(
            model_name="gemini-2.5-flash-lite",
            db_path=None,  # Use defaults
            duckdb_path=None,
        )
    return _orchestrator


class VegaSpecRequest(BaseModel):
    """Request body for vega-spec endpoint."""
    prompt: str = Field(..., description="Natural language query dari pengguna")
    skip_visualization: bool = Field(
        False,
        description="Jika True, skip visualization step (hanya sampai SQL execution)"
    )


class VegaSpecResponse(BaseModel):
    """Response body for vega-spec endpoint."""
    spec: Optional[Dict[str, Any]] = Field(
        None,
        description="Vega-Lite specification (sesuai dengan format yang diharapkan frontend)"
    )
    narrative: Optional[str] = Field(
        None,
        description="Penjelasan naratif dari visualisasi"
    )
    insights: Optional[list] = Field(
        None,
        description="Insight-insight penting dari data"
    )
    status: str = Field(..., description="Status pipeline: success, rejected, failed_*, no_data")
    error: Optional[str] = Field(None, description="Error message jika gagal")
    query_metadata: Optional[Dict[str, Any]] = Field(
        None,
        description="Metadata tambahan tentang query (intent, selected_accounts, dll)"
    )


@router.post("/vega-spec", response_model=VegaSpecResponse)
async def generate_vega_spec(request: VegaSpecRequest) -> VegaSpecResponse:
    """
    Generate Vega-Lite specification from natural language query.
    
    Pipeline:
    1. Intent normalization
    2. Account retrieval (RAG)
    3. Account selection
    4. SQL planning
    5. SQL execution
    6. Vega schema generation
    7. Vega validation
    
    Returns:
    - VegaSpecResponse dengan spec, narrative, insights, dan metadata
    """
    try:
        orch = get_orchestrator()
        
        # Run pipeline
        result = orch.run_pipeline(
            user_query=request.prompt,
            skip_visualization=request.skip_visualization,
        )
        
        status = result.get("status", "unknown")
        
        print(status)
        
        # Handle rejected queries
        if status == "rejected":
            return VegaSpecResponse(
                spec=None,
                narrative=None,
                insights=None,
                status="rejected",
                error=result.get("error", "Query tidak dapat dipenuhi"),
                query_metadata=None,
            )
        
        # Handle no data
        if status == "no_data":
            return VegaSpecResponse(
                spec=None,
                narrative="Query berhasil dijalankan tetapi tidak mengembalikan data.",
                insights=["Tidak ada data yang tersedia untuk kriteria yang diminta"],
                status="no_data",
                error=result.get("warning"),
                query_metadata={
                    "intent": result.get("intent"),
                    "selected_accounts": result.get("selection", {}).get("selected_accounts", []),
                    "sql_queries": result.get("sql_plan", {}).get("sql_queries", []),
                },
            )
        
        # Handle failed steps
        if status.startswith("failed_"):
            raise HTTPException(
                status_code=500,
                detail={
                    "error": result.get("error", f"Pipeline failed at: {status}"),
                    "status": status,
                    "query": request.prompt,
                }
            )
        
        # Handle success (with or without visualization)
        if status in ["success", "success_no_viz"]:
            visualization = result.get("visualization", {})
            
            # Extract spec, narrative, insights from visualization
            spec = visualization.get("vega_spec")
            narrative = visualization.get("narrative")
            insights = visualization.get("insights", [])
            
            # Build metadata
            query_metadata = {
                "intent": result.get("intent"),
                "selected_accounts": result.get("selection", {}).get("selected_accounts", []),
                "sql_queries": result.get("sql_plan", {}).get("sql_queries", []),
                "execution_summary": {
                    query_id: {
                        "row_count": exec_res.get("row_count", 0),
                        "col_count": len(exec_res.get("cols", [])),
                        "error": exec_res.get("error"),
                    }
                    for query_id, exec_res in result.get("execution_results", {}).items()
                },
            }
            
            return VegaSpecResponse(
                spec=spec,
                narrative=narrative,
                insights=insights,
                status=status,
                error=None,
                query_metadata=query_metadata,
            )
        
        # Unknown status
        raise HTTPException(
            status_code=500,
            detail={
                "error": f"Unknown pipeline status: {status}",
                "query": request.prompt,
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        # Log full traceback for debugging
        print(f"\n{'='*70}")
        print(f"ERROR in /vega-spec endpoint:")
        print(f"{'='*70}")
        print(traceback.format_exc())
        print(f"{'='*70}\n")
        
        raise HTTPException(
            status_code=500,
            detail={
                "error": f"Internal server error: {str(e)}",
                "type": type(e).__name__,
                "query": request.prompt,
            }
        )
