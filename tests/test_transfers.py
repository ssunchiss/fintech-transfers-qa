from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import allure
import pytest

INITIAL_STATE = ({"alice": 10000, "bob": 2500}, [])


@allure.feature("Transfers")
@pytest.mark.parametrize("amount", [1, 3000, 10000], ids=["one-kopeck", "partial", "full-balance"])
def test_transfer_updates_both_balances(amount, send_transfer, state):
    status, body = send_transfer(amount)
    assert status == 201
    assert body == {"id": body["id"], "sender": "alice", "recipient": "bob", "amount": amount}
    assert state() == (
        {"alice": 10000 - amount, "bob": 2500 + amount},
        [(body["id"], "alice", "bob", amount)],
    )


@allure.feature("Transfers")
@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"amount": 10001}, (409, "insufficient_funds")),
        ({"amount": 0}, (422, "invalid_transfer")),
        ({"amount": -1}, (422, "invalid_transfer")),
        ({"amount": 1.5}, (422, "invalid_transfer")),
        ({"amount": True}, (422, "invalid_transfer")),
        ({"amount": 1000001}, (422, "invalid_transfer")),
        ({"recipient": "alice"}, (422, "invalid_transfer")),
        ({"recipient": "unknown"}, (404, "account_not_found")),
        ({"key": None}, (400, "invalid_idempotency_key")),
    ],
    ids=[
        "insufficient", "zero", "negative", "fractional", "boolean",
        "above-limit", "same-account", "unknown-recipient", "missing-key",
    ],
)
def test_rejected_transfer_preserves_state(kwargs, expected, send_transfer, state):
    status, code = expected
    assert send_transfer(**kwargs) == (status, {"error": code})
    assert state() == INITIAL_STATE


@allure.feature("Idempotency")
def test_same_key_replays_original_receipt(send_transfer, state):
    status, receipt = send_transfer()
    assert status == 201
    assert send_transfer() == (200, receipt)
    assert state() == ({"alice": 7000, "bob": 5500}, [(receipt["id"], "alice", "bob", 3000)])


@allure.feature("Idempotency")
def test_same_key_with_changed_amount_is_rejected(send_transfer, state):
    status, _ = send_transfer()
    assert status == 201
    original = state()
    assert send_transfer(amount=2000) == (409, {"error": "idempotency_key_conflict"})
    assert state() == original


@allure.feature("Concurrent transfers")
@pytest.mark.parametrize("duplicate_key", [False, True], ids=["competing-debits", "duplicate-request"])
def test_concurrent_requests_only_debit_once(duplicate_key, send_transfer, state):
    start = Barrier(2)

    def submit(key):
        start.wait(timeout=5)
        return send_transfer(amount=7000, key=key)

    keys = ("transfer-1", "transfer-1" if duplicate_key else "transfer-2")
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(submit, keys), key=lambda response: response[0])

    if duplicate_key:
        assert [status for status, _ in results] == [200, 201]
        receipt = results[1][1]
        assert results[0][1] == receipt
    else:
        status, receipt = results[0]
        assert status == 201
        assert results[1] == (409, {"error": "insufficient_funds"})
    assert state() == ({"alice": 3000, "bob": 9500}, [(receipt["id"], "alice", "bob", 7000)])
