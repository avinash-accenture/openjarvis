"""Life IOS integration for SHIELD.

Opt-in: does nothing unless ``LIFEIOS_COS_CONFIG`` is set (see
``protected_window``). When on, it adds

* a middleware that answers 503 on ``/v1/*`` and ``/api/*`` during the Life IOS
  protected window, and
* the ``/api/lifeios`` routes (``POST /api/lifeios/infer``).
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from shield.lifeios import protected_window


def install(app: FastAPI) -> bool:
    """Wire Life IOS into the app. Returns False (and changes nothing) when off."""
    if not protected_window.enabled():
        return False

    from shield.lifeios.routes import router

    @app.middleware("http")
    async def _lifeios_protected_window(request: Request, call_next):
        path = request.url.path
        if path.startswith("/v1/") or path.startswith("/api/"):
            state = protected_window.status()
            if state.active:
                detail = f"Life IOS protected window is active: {state.reason}."
                return JSONResponse(
                    {"detail": detail + " Nothing runs now."}, status_code=503
                )
        return await call_next(request)

    app.include_router(router)
    return True
