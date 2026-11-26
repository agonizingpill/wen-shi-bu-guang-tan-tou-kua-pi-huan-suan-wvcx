"""兼容 uvicorn lab.main:app 这一常见入口；规范入口为 lab.app:app。"""
from .app import app

__all__ = ["app"]
