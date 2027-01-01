import json
import logging
import re

import pytest

from s7.logging_config import (
    LogFormat,
    configure_logging,
    log_app,
    log_error,
    log_event,
    log_request,
)

ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


def read_json_lines(capsys: pytest.CaptureFixture[str]) -> list[dict[str, object]]:
    out = capsys.readouterr().out
    return [json.loads(line) for line in out.splitlines()]


def test_log_app_json_has_required_fields(capsys: pytest.CaptureFixture[str]) -> None:
    # Given
    configure_logging("json", "INFO")

    # When
    log_app("起動しました", dictionary_version="2026.10.0", lemma_count=3)

    # Then: 1行1つのJSONで、必須の4項目と、camelCaseにした追加の項目を持つ
    [entry] = read_json_lines(capsys)
    assert isinstance(entry["time"], str)
    assert ISO_UTC.match(entry["time"])
    assert entry["severity"] == "INFO"
    assert entry["kind"] == "app"
    assert entry["message"] == "起動しました"
    assert entry["dictionaryVersion"] == "2026.10.0"
    assert entry["lemmaCount"] == 3


def test_log_app_respects_level(capsys: pytest.CaptureFixture[str]) -> None:
    # Given
    configure_logging("json", "WARNING")

    # When
    log_app("出ない")
    log_app("出る", severity="WARNING")

    # Then
    entries = read_json_lines(capsys)
    assert [e["message"] for e in entries] == ["出る"]
    assert entries[0]["severity"] == "WARNING"


def test_extra_fields_cannot_override_required_fields(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given
    configure_logging("json", "INFO")

    # When: 必須の項目と同じ名前を追加の項目に渡す
    log_app("起動しました", kind="request", severity_note="x", time="dummy")

    # Then: 必須の項目は変わらない
    [entry] = read_json_lines(capsys)
    assert entry["kind"] == "app"
    assert entry["time"] != "dummy"
    assert entry["severityNote"] == "x"


def test_snake_case_with_several_parts_becomes_camel_case(
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Given
    configure_logging("json", "INFO")

    # When
    log_app("x", noun_excluded_count=1)

    # Then
    [entry] = read_json_lines(capsys)
    assert entry["nounExcludedCount"] == 1


def test_configure_logging_twice_keeps_single_handler(capsys: pytest.CaptureFixture[str]) -> None:
    # Given: 2回設定する(テストやリロードで起こりうる)
    configure_logging("json", "INFO")
    configure_logging("json", "INFO")

    # When
    log_app("1回だけ出る")

    # Then
    assert len(read_json_lines(capsys)) == 1
    assert len(logging.getLogger().handlers) == 1


def test_text_format_exception_stays_on_one_line(capsys: pytest.CaptureFixture[str]) -> None:
    # Given
    configure_logging("text", "INFO")

    # When: メッセージに改行があり、例外も付く
    try:
        raise ValueError("吾輩は猫である")
    except ValueError:
        logging.getLogger("uvicorn.error").exception("1行目\n2行目")

    # Then: 1行で、例外のメッセージは出さず、ファイル名だけを出す
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    assert "吾輩は猫である" not in out
    assert 'exceptionType="ValueError"' in out
    assert "test_logging_config.py:" in out
    assert "/workspaces/" not in out


def test_debug_level_outputs_debug_severity(capsys: pytest.CaptureFixture[str]) -> None:
    # Given
    configure_logging("json", "DEBUG")

    # When
    log_app("詳細", severity="DEBUG")

    # Then
    [entry] = read_json_lines(capsys)
    assert entry["severity"] == "DEBUG"


def test_text_format_is_single_readable_line(capsys: pytest.CaptureFixture[str]) -> None:
    # Given
    configure_logging("text", "INFO")

    # When
    log_app("起動しました", port=8000)

    # Then
    out = capsys.readouterr().out
    assert out.count("\n") == 1
    assert re.match(r"^\S+Z INFO app 起動しました port=8000$", out.strip())


def test_uvicorn_error_logger_uses_same_format(capsys: pytest.CaptureFixture[str]) -> None:
    # Given
    configure_logging("json", "INFO")

    # When: Uvicornが自分のロガーに出したログ
    logging.getLogger("uvicorn.error").info("Started server process")

    # Then
    [entry] = read_json_lines(capsys)
    assert entry["kind"] == "app"
    assert entry["message"] == "Started server process"


def test_uvicorn_access_logger_is_silenced(capsys: pytest.CaptureFixture[str]) -> None:
    # Given
    configure_logging("json", "INFO")

    # When: アクセスログにはクエリ文字列(見出し語)が入りうる
    logging.getLogger("uvicorn.access").info("GET /api/v1/senses?lemma=猫")

    # Then
    assert capsys.readouterr().out == ""


def test_exception_logs_type_and_stack_without_message(capsys: pytest.CaptureFixture[str]) -> None:
    # Given
    configure_logging("json", "INFO")

    # When: 例外のメッセージに入力文が入っている
    try:
        raise ValueError("吾輩は猫である")
    except ValueError:
        logging.getLogger("uvicorn.error").exception("Exception in ASGI application")

    # Then: 型と場所だけを出し、メッセージは出さない
    out = capsys.readouterr().out
    assert "吾輩は猫である" not in out
    [entry] = [json.loads(line) for line in out.splitlines()]
    assert entry["severity"] == "ERROR"
    assert entry["exceptionType"] == "ValueError"
    assert isinstance(entry["stack"], list)
    assert entry["stack"]


@pytest.mark.parametrize("log_format", ["json", "text"])
def test_exc_info_false_logs_without_exception_fields(
    capsys: pytest.CaptureFixture[str], log_format: LogFormat
) -> None:
    # Given
    configure_logging(log_format, "INFO")

    # When: 外部ライブラリが exc_info=False を渡す(LogRecord.exc_info が False になる)
    logging.getLogger("uvicorn.error").error("例外なし", exc_info=False)

    # Then: 整形で落ちずに1行出て、例外の項目を持たない
    captured = capsys.readouterr()
    assert captured.out.count("\n") == 1
    assert "例外なし" in captured.out
    assert "exceptionType" not in captured.out
    assert "Logging error" not in captured.err


def test_log_request_has_request_fields(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("json", "INFO")

    log_request(
        method="POST",
        path="/api/v1/transform",
        status=200,
        duration_ms=12,
        client="web",
        error_code=None,
        mode="gojuon",
        n=7,
        chars=120,
    )

    [entry] = read_json_lines(capsys)
    assert entry["kind"] == "request"
    assert {k: entry[k] for k in ("method", "path", "status", "durationMs", "client")} == {
        "method": "POST",
        "path": "/api/v1/transform",
        "status": 200,
        "durationMs": 12,
        "client": "web",
    }
    assert (entry["errorCode"], entry["mode"], entry["n"], entry["chars"]) == (
        None,
        "gojuon",
        7,
        120,
    )


def test_log_request_without_transform_fields(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("json", "INFO")

    log_request(
        method="GET",
        path="/api/v1/meta",
        status=503,
        duration_ms=0,
        client=None,
        error_code="SERVICE_STARTING",
    )

    [entry] = read_json_lines(capsys)
    assert entry["errorCode"] == "SERVICE_STARTING"
    assert "mode" not in entry


def test_log_event_nests_event_fields(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("json", "INFO")

    log_event({"event": "copy", "pageViewId": "7f3a9c2e5b1d4a60", "transformSeq": 2})

    [entry] = read_json_lines(capsys)
    assert entry["kind"] == "analytics"
    assert entry["event"] == {"event": "copy", "pageViewId": "7f3a9c2e5b1d4a60", "transformSeq": 2}


def test_log_error_outputs_type_and_stack_without_message(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("json", "INFO")
    try:
        raise ValueError("本文を含むメッセージ")
    except ValueError as error:
        log_error("想定外のエラー", error)

    [entry] = read_json_lines(capsys)
    assert (entry["kind"], entry["severity"], entry["exceptionType"]) == (
        "app",
        "ERROR",
        "ValueError",
    )
    assert entry["stack"]
    assert "本文を含む" not in json.dumps(entry, ensure_ascii=False)
