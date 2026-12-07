"""Local demo API for transfers between two RUB accounts."""
import json
import sqlite3
from contextlib import closing
from uuid import uuid4

MAX_TRANSFER = 1_000_000


def create_app(database_path):
    with closing(sqlite3.connect(database_path)) as db:
        db.executescript("""
            CREATE TABLE accounts (
                id TEXT PRIMARY KEY,
                balance INTEGER NOT NULL CHECK (balance >= 0)
            );
            INSERT INTO accounts VALUES ('alice', 10000), ('bob', 2500);
            CREATE TABLE transfers (
                request_key TEXT PRIMARY KEY,
                id TEXT NOT NULL UNIQUE,
                sender TEXT NOT NULL REFERENCES accounts(id),
                recipient TEXT NOT NULL REFERENCES accounts(id),
                amount INTEGER NOT NULL CHECK (amount > 0),
                CHECK (sender <> recipient)
            );
        """)

    def app(environ, start_response):
        if (environ["REQUEST_METHOD"], environ["PATH_INFO"]) == ("POST", "/transfers"):
            status, body = handle_transfer(database_path, environ)
        else:
            status, body = "404 Not Found", {"error": "route_not_found"}

        encoded = json.dumps(body).encode()
        start_response(status, [
            ("Content-Type", "application/json"),
            ("Content-Length", str(len(encoded))),
        ])
        return [encoded]

    return app


def handle_transfer(database_path, environ):
    size = int(environ.get("CONTENT_LENGTH") or 0)
    try:
        body = json.loads(environ["wsgi.input"].read(size))
    except (ValueError, UnicodeError):
        return "400 Bad Request", {"error": "invalid_json"}
    if not isinstance(body, dict):
        return "400 Bad Request", {"error": "invalid_request"}

    key = environ.get("HTTP_IDEMPOTENCY_KEY", "").strip()
    if not key or len(key) > 128:
        return "400 Bad Request", {"error": "invalid_idempotency_key"}

    sender, recipient, amount = (body.get(field) for field in ("sender", "recipient", "amount"))
    if not all(isinstance(account, str) and account for account in (sender, recipient)):
        return "422 Unprocessable Entity", {"error": "invalid_account"}
    if sender == recipient or type(amount) is not int or not 1 <= amount <= MAX_TRANSFER:
        return "422 Unprocessable Entity", {"error": "invalid_transfer"}

    with closing(sqlite3.connect(database_path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        # Serialize writers before checking the request key or account balance.
        db.execute("BEGIN IMMEDIATE")
        return transfer(db, key, sender, recipient, amount)


def transfer(db, key, sender, recipient, amount):
    previous = db.execute(
        "SELECT id, sender, recipient, amount FROM transfers WHERE request_key = ?", (key,)
    ).fetchone()
    if previous:
        transfer_id, *original = previous
        if original != [sender, recipient, amount]:
            return "409 Conflict", {"error": "idempotency_key_conflict"}
        return "200 OK", receipt(transfer_id, sender, recipient, amount)

    accounts = dict(db.execute(
        "SELECT id, balance FROM accounts WHERE id IN (?, ?)", (sender, recipient)
    ))
    if len(accounts) != 2:
        return "404 Not Found", {"error": "account_not_found"}
    if accounts[sender] < amount:
        return "409 Conflict", {"error": "insufficient_funds"}

    transfer_id = uuid4().hex
    db.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount, sender))
    db.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, recipient))
    db.execute(
        "INSERT INTO transfers (request_key, id, sender, recipient, amount) VALUES (?, ?, ?, ?, ?)",
        (key, transfer_id, sender, recipient, amount),
    )
    return "201 Created", receipt(transfer_id, sender, recipient, amount)


def receipt(transfer_id, sender, recipient, amount):
    return {"id": transfer_id, "sender": sender, "recipient": recipient, "amount": amount}
