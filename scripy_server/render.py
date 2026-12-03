"""Single Render web service: website, API and one lifespan-managed worker."""
import logging
import os

from .settings import Settings


def main():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    try:
        settings = Settings.from_env()
        if not settings.database_url:
            raise ValueError('Set DATABASE_URL to your private PostgreSQL connection string before deploying.')
        if not settings.embedded_worker:
            raise ValueError('Set SCRIPY_EMBEDDED_WORKER=1 for the single-service Render deployment.')
        if settings.browser_enabled:
            raise ValueError('Set SCRIPY_BROWSER_ENABLED=0 for Render Free. Browser rendering needs a larger, separately tested worker.')
        port = int(os.environ.get('PORT', '8000'))
        if not 1 <= port <= 65535: raise ValueError('PORT must be between 1 and 65535.')
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    import uvicorn
    from .api import create_app
    uvicorn.run(create_app(settings), host='0.0.0.0', port=port, workers=1,
        proxy_headers=False, access_log=False, limit_concurrency=20, timeout_graceful_shutdown=35)


if __name__ == '__main__':
    main()
