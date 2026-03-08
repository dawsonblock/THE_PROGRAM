"""Tests for auth module."""

from auth import authenticate, process_data


def test_admin_login():
    result = authenticate("admin", "secret")
    assert result["status"] == "ok"


def test_denied():
    result = authenticate("user", "wrong")
    assert result["status"] == "denied"


def test_process_data():
    assert process_data(["a", "b"]) == ["A", "B"]
