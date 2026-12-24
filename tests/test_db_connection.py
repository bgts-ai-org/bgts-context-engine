"""Connection timeout configuration without opening a database socket."""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from bce.config import Settings
from bce.storage.relational import db


@pytest.mark.parametrize(
    ("bce_timeout", "pg_timeout", "expected"),
    [
        (None, None, 5),
        (None, "3", 3),
        (None, "0", 0),
        (None, "-1", -1),
        ("7", "3", 7),
        ("7", "0", 7),
        ("0", "3", 0),
    ],
)
def test_connection_passes_timeout_to_psycopg(
    monkeypatch: pytest.MonkeyPatch,
    bce_timeout: str | None,
    pg_timeout: str | None,
    expected: int,
) -> None:
    for key, value in (("BCE_DB_CONNECT_TIMEOUT", bce_timeout), ("PGCONNECT_TIMEOUT", pg_timeout)):
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)

    connect = Mock()
    monkeypatch.setattr(db.psycopg, "connect", connect)
    settings = Settings(_env_file=None)

    with db.connection(settings) as conn:
        assert conn is connect.return_value

    connect.assert_called_once_with(
        settings.dsn, options="-c plan_cache_mode=force_custom_plan", connect_timeout=expected
    )
    connect.return_value.close.assert_called_once_with()
