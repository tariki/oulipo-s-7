import json
from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from s7.config import load_settings
from s7.domain.limits import AUXILIARY_REQUESTS_PER_MINUTE


def test_healthz_returns_ok(make_app: Callable[..., FastAPI]) -> None:
    # Given
    client = TestClient(make_app())

    # When
    response = client.get("/healthz")

    # Then
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_healthz_is_not_in_openapi(make_app: Callable[..., FastAPI]) -> None:
    # Given
    client = TestClient(make_app())

    # When
    spec = client.get("/api/openapi.json").json()

    # Then: API仕様書には載せない
    assert "/healthz" not in spec["paths"]
    assert "/readyz" not in spec["paths"]


def test_probes_are_not_rate_limited(client: TestClient) -> None:
    """起動確認は1秒ごとに届くため、利用制限(画面の補助の枠)に数えない。"""
    # When: 画面の補助の枠を超える回数を送る
    statuses = {
        client.get(path).status_code
        for path in ("/readyz", "/healthz")
        for _ in range(AUXILIARY_REQUESTS_PER_MINUTE + 1)
    }

    # Then
    assert statuses == {200}
    assert client.get("/api/v1/meta").status_code == 200  # 画面の補助の枠も減っていない


def test_startup_and_shutdown_are_logged_as_json(
    make_app: Callable[..., FastAPI], capsys: pytest.CaptureFixture[str]
) -> None:
    # Given
    app = make_app(load_settings({"S7_LOG_FORMAT": "json"}))

    # When: lifespan を動かし、辞書の読み込みが終わるのを待つ
    with TestClient(app):
        assert app.state.ready.wait(timeout=5)

    # Then
    entries = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(e["kind"], e["message"]) for e in entries] == [
        ("app", "起動しました"),
        ("app", "辞書を読み込みました"),
        ("app", "終了しました"),
    ]
