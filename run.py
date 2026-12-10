import uvicorn

from app.core.config import settings


def uvicorn_options(cfg=settings) -> dict:
    """Auto-reload only in development.

    One process on purpose: rate limits and upload state live in memory, so
    several workers would each keep their own copy.
    X-Forwarded-For is honoured only from FORWARDED_ALLOW_IPS peers.
    """
    return dict(
        host=cfg.HOST,
        port=8001,
        reload=cfg.is_development,
        forwarded_allow_ips=cfg.FORWARDED_ALLOW_IPS,
        timeout_keep_alive=5,  # Keep-alive timeout
        timeout_graceful_shutdown=30,  # Graceful shutdown timeout
    )


if __name__ == "__main__":
    uvicorn.run("app.main:app", **uvicorn_options())
