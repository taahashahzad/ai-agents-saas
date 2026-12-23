"""Compatibility entry point. Keep both ASGI import paths on the same middleware and routes."""
from app.main import app, create_app

__all__ = ["app", "create_app"]
