"""Shared pytest configuration to keep test runs isolated from local .env overrides."""

from collections.abc import Iterator

import pytest

from app.core.config import settings


@pytest.fixture(autouse=True)
def _isolate_auth_settings() -> Iterator[None]:
    """Ensure local .env auth toggles do not leak into automated tests."""
    orig_pw = settings.enable_student_password_auth
    settings.enable_student_password_auth = None
    try:
        yield
    finally:
        settings.enable_student_password_auth = orig_pw
