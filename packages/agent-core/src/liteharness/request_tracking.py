"""Bind HTTP attempts to their owning conversation across model worker threads."""
from contextvars import ContextVar

active_request_tracker: ContextVar = ContextVar("active_request_tracker", default=None)
