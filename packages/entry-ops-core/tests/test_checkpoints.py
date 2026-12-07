"""Checkpoint allow-list conflicts."""

from entry_ops_core.checkpoints import get_allowed_checkpoints


def test_duplicate_checkpoint_key_with_different_values_fails():
    playbook = {
        "actions": {
            "A": [{"checkpoint_key": "same", "allowed_values": ["YES"]}],
            "B": [{"checkpoint_key": "same", "allowed_values": ["NO"]}],
        }
    }
    try:
        get_allowed_checkpoints(playbook)
    except ValueError as exc:
        assert "conflicting" in str(exc)
    else:
        raise AssertionError("expected ValueError")
