# Fintech Transfers QA

Two concurrent requests each try to transfer RUB 70 from an account with RUB 100 available. With distinct idempotency keys, one request succeeds and the other gets an insufficient-funds response. With the same key, both responses identify the same transfer. In both cases the tests verify a single debit, a single credit, and one journal entry in SQLite. [Concurrent transfer test](tests/test_transfers.py#L66)

This suite exercises a local REST API for transfers between two demo accounts. Pytest starts the HTTP server on a free port and creates an isolated SQLite database for each test.

## Quick start

Requires Python 3.13. Run from the repository root:

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements.txt
.venv/bin/python -m pytest -q
```

On Windows, use `py -3.13 -m venv .venv` and substitute `.venv\Scripts\python.exe` for `.venv/bin/python`. Installation requires PyPI access. The tests use loopback and synthetic accounts.

## API and coverage

`POST /transfers` accepts an `Idempotency-Key` header and a JSON body such as `{"sender":"alice","recipient":"bob","amount":3000}`. Amounts are integers in kopecks. The demo accounts start with RUB 100 and RUB 25.

| Scenario | HTTP status | SQL assertion |
| --- | --- | --- |
| Valid transfer, including one kopeck or the entire balance | 201 | Both balances and the journal reflect the transfer |
| Insufficient funds | 409 | Balances and journal are unchanged |
| Replay with the same key and payload | 200 | The original transfer ID is returned and no additional money moves |
| Reuse of a successful key with a different amount | 409 | The original transfer remains intact |
| Concurrent requests with distinct keys | 201 and 409 | One journal entry and final balances of RUB 30 and RUB 95 |
| Concurrent requests with the same key | 201 and 200 | The responses share one transfer ID and the journal contains one entry |
| Invalid amount, self-transfer, unknown account, or missing key | 422, 404, or 400 | Balances and journal are unchanged |

SQLite commits the debit, credit, and journal entry in one transaction. A key is recorded when the transfer succeeds.

## Reports

```bash
.venv/bin/python -m pytest --junitxml=junit.xml --alluredir=allure-results --clean-alluredir
allure serve allure-results
```

The report includes SQLite balance and journal snapshots. Viewing it requires the Allure CLI.
