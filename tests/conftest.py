import json
import sqlite3
from contextlib import closing
from socketserver import ThreadingMixIn
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from wsgiref.simple_server import WSGIServer, make_server

import allure
import pytest

from transfers import create_app


class ThreadedServer(ThreadingMixIn, WSGIServer):
    pass


@pytest.fixture
def database(tmp_path):
    return tmp_path / "transfers.sqlite"


@pytest.fixture
def post(database):
    with make_server("127.0.0.1", 0, create_app(database), server_class=ThreadedServer) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            def send(payload, key="transfer-1"):
                headers = {"Content-Type": "application/json"}
                if key is not None:
                    headers["Idempotency-Key"] = key
                request = Request(
                    f"http://127.0.0.1:{server.server_port}/transfers",
                    data=json.dumps(payload).encode(),
                    headers=headers,
                    method="POST",
                )
                try:
                    response = urlopen(request, timeout=10)
                except HTTPError as error:
                    response = error
                with response:
                    body = response.read().decode()
                    assert response.headers.get_content_type() == "application/json"
                    return response.status, json.loads(body)

            yield send
        finally:
            server.shutdown()
            worker.join()


@pytest.fixture
def send_transfer(post):
    def send(amount=3000, key="transfer-1", sender="alice", recipient="bob"):
        return post({"sender": sender, "recipient": recipient, "amount": amount}, key)

    return send


@pytest.fixture
def state(database, post):
    def read():
        with closing(sqlite3.connect(database)) as db:
            balances = dict(db.execute("SELECT id, balance FROM accounts"))
            transfers = db.execute(
                "SELECT id, sender, recipient, amount FROM transfers ORDER BY id"
            ).fetchall()
        allure.attach(
            json.dumps({"balances": balances, "transfers": transfers}, indent=2),
            "SQLite after request",
            allure.attachment_type.JSON,
        )
        return balances, transfers

    return read
