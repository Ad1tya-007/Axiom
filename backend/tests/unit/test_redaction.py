"""Redaction drops secret-shaped keys before a log line is rendered."""

import logging

from app.core.logging import render_log


def test_authorization_header_is_not_rendered() -> None:
    record = logging.LogRecord("axiom", logging.INFO, __file__, 1, "outbound request", (), None)
    record.fields = {"Authorization": "Bearer " + ("super-" "secret-token"), "run_id": "run-1"}
    line = render_log(record)
    assert ("super-" "secret-token") not in line
    assert "Bearer " + ("super-" "secret-token") not in line


def test_authorization_in_the_message_is_scrubbed() -> None:
    record = logging.LogRecord(
        "axiom",
        logging.INFO,
        __file__,
        1,
        "Authorization: Bearer " + ("super-" "secret-token"),
        (),
        None,
    )
    line = render_log(record)
    assert ("super-" "secret-token") not in line
