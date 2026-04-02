"""Context hub REST endpoints for the web UI.

Author: Leif Naess
"""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Request

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/context", tags=["context"])


@router.get("/list")
async def list_context(request: Request, path: str = "") -> dict[str, Any]:
    """List files and directories at a path in the context hub.

    Author: Leif Naess
    """
    hub = request.app.state.context_hub
    if hub is None:
        raise HTTPException(status_code=503, detail="Context hub not configured")

    try:
        entries = hub.list_directory(path)
    except Exception as exc:
        logger.exception("Failed to list context hub path: %s", path)
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return {"path": path or "/", "entries": entries}


@router.get("/read")
async def read_context(request: Request, path: str = "", depth: str = "L0") -> dict[str, Any]:
    """Read from the context hub at the specified tier.

    - depth=L0: Scan all areas (abstracts)
    - depth=L1: Folder overview + file list
    - depth=L2: Full file content

    Author: Leif Naess
    """
    loader = request.app.state.context_loader
    if loader is None:
        raise HTTPException(status_code=503, detail="Context hub not configured")

    from aios.context.loader import LoadTier

    try:
        tier = LoadTier(depth)
    except ValueError:
        raise HTTPException(  # noqa: B904
            status_code=400,
            detail=f"Invalid depth: {depth}. Use L0, L1, or L2.",
        )

    if tier == LoadTier.L0:
        result = loader.scan_abstracts("web-ui")
    elif tier == LoadTier.L1:
        if not path:
            raise HTTPException(status_code=400, detail="L1 requires a folder path")
        result = loader.load_overview(path, "web-ui")
    elif tier == LoadTier.L2:
        if not path:
            raise HTTPException(status_code=400, detail="L2 requires a file path")
        result = loader.load_file(path, "web-ui")
    else:
        raise HTTPException(status_code=400, detail=f"Unknown depth: {depth}")

    return {
        "tier": result.tier,
        "path": result.path,
        "content": result.content,
        "token_estimate": result.token_estimate,
        "warning": result.warning,
    }


@router.get("/config")
async def get_config(request: Request) -> dict[str, Any]:
    """Return non-sensitive configuration for the settings page.

    Author: Leif Naess
    """
    settings = request.app.state.settings

    return {
        "aios_env": settings.aios_env,
        "context_hub_configured": bool(settings.context_hub_repo_url),
        "ollama_configured": bool(settings.ollama_base_url),
        "n8n_configured": bool(settings.n8n_base_url),
        "gmail_check_interval": settings.gmail_check_interval_seconds,
        "model_routes": {
            "summarize": settings.model_route_summarize,
            "chat_simple": settings.model_route_chat_simple,
            "chat_complex": settings.model_route_chat_complex,
            "task": settings.model_route_task,
            "pdf_qa": settings.model_route_pdf_qa,
            "context_scan": settings.model_route_context_scan,
        },
    }
