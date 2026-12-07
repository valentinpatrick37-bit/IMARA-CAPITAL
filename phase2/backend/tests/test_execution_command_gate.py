import os
from types import SimpleNamespace

# The API settings are validated at import time; these dummy values are never used
# because every test replaces db() with an in-memory fake client.
os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_SERVICE_ROLE_KEY", "test-service-role-key")
os.environ.setdefault("TRADESYNC_HMAC_SECRET", "test-hmac-secret")

from app import main


class FakeQuery:
    def __init__(self, client, table_name):
        self.client = client
        self.table_name = table_name

    def select(self, *_args, **_kwargs):
        return self

    def eq(self, *_args, **_kwargs):
        return self

    def execute(self):
        return SimpleNamespace(data=self.client.rows.get(self.table_name, []))


class FakeClient:
    def __init__(self, *, approved=True):
        self.rows = {
            "accounts": [{"id": "account-1", "kind": "demo"}],
            "mt5_account_policies": [{
                "policy": {"execution_enabled": False, "kill_switch": True},
                "max_open_risk_pct": 2,
            }],
            "mt5_execution_approvals": [{"demo_tests_passed": approved}],
        }
        self.rpc_calls = []

    def table(self, table_name):
        return FakeQuery(self, table_name)

    def rpc(self, function_name, args):
        self.rpc_calls.append((function_name, args))
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=[]))


def test_next_command_does_not_claim_when_execution_is_disabled(monkeypatch):
    client = FakeClient(approved=True)
    monkeypatch.setattr(main, "db", lambda: client)
    monkeypatch.setattr(
        main,
        "build_execution_config",
        lambda **_kwargs: {"execution_enabled": False, "kill_switch": True},
    )

    result = main.next_execution_command(
        mt5_login=123,
        mt5_server="Demo",
        terminal={"user_id": "user-1"},
    )

    assert result["command"] is None
    assert result["reason"] == "execution_disabled"
    assert client.rpc_calls == []


def test_next_command_does_not_claim_when_kill_switch_is_active(monkeypatch):
    client = FakeClient(approved=True)
    monkeypatch.setattr(main, "db", lambda: client)
    monkeypatch.setattr(
        main,
        "build_execution_config",
        lambda **_kwargs: {"execution_enabled": True, "kill_switch": True},
    )

    result = main.next_execution_command(
        mt5_login=123,
        mt5_server="Demo",
        terminal={"user_id": "user-1"},
    )

    assert result["command"] is None
    assert result["reason"] == "kill_switch_active"
    assert client.rpc_calls == []


def test_next_command_requires_demo_approval_even_when_policy_is_enabled(monkeypatch):
    client = FakeClient(approved=False)
    monkeypatch.setattr(main, "db", lambda: client)
    monkeypatch.setattr(
        main,
        "build_execution_config",
        lambda **_kwargs: {"execution_enabled": True, "kill_switch": False},
    )

    result = main.next_execution_command(
        mt5_login=123,
        mt5_server="Demo",
        terminal={"user_id": "user-1"},
    )

    assert result["command"] is None
    assert result["reason"] == "demo_approval_required"
    assert client.rpc_calls == []


def test_next_command_claims_only_when_policy_and_demo_approval_allow_it(monkeypatch):
    client = FakeClient(approved=True)
    monkeypatch.setattr(main, "db", lambda: client)
    monkeypatch.setattr(
        main,
        "build_execution_config",
        lambda **_kwargs: {"execution_enabled": True, "kill_switch": False},
    )

    result = main.next_execution_command(
        mt5_login=123,
        mt5_server="Demo",
        terminal={"user_id": "user-1"},
    )

    assert result["command"] is None
    assert result["demo_tests_passed"] is True
    assert len(client.rpc_calls) == 1
