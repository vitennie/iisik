from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from threading import Event

import fakeredis
import grpc
import pytest
from redis import ConnectionError

from app.clients.network import client, serve
from app.clients.proto import market_data_pb2 as pb, market_data_pb2_grpc as pb_grpc
from app.services.market_data.cache import MarketCache
from app.shared.errors import ServiceUnavailableError
from app.shared.security import SYSTEM_ACTOR


@contextmanager
def market_server(container, cache=None, timeout=1):
    token = container.settings.service_token
    server, port = serve("market_data", container.services["market_data"], address="127.0.0.1:0",
                         service_token=token, response_cache=cache)
    remote = client("market_data", target=f"127.0.0.1:{port}", service_token=token, timeout=timeout)
    try:
        yield remote
    finally:
        server.stop(0).wait()
        remote.channel.close()


def test_generated_stub_and_dto_roundtrip(fresh):
    with market_server(fresh) as remote:
        stub = pb_grpc.MarketDataServiceStub(remote.channel)
        metadata = (("service-token", fresh.settings.service_token),)
        request = pb.GetLatestValueRequest(indicator_code="REFINANCING_RATE", on_date="2026-07-01")
        response = stub.GetLatestValue(request, timeout=1, metadata=metadata)
        assert (response.value_date, response.value) == ("2026-06-25", "9.2500")
        assert remote.get_latest_value("REFINANCING_RATE", date(2026, 7, 1)).value == Decimal("9.2500")
        assert remote.get_latest_value("REFINANCING_RATE", date(2025, 12, 31)) is None
        with pytest.raises(grpc.RpcError) as exc:
            stub.GetLatestValue(request, timeout=1)
        assert exc.value.code() == grpc.StatusCode.UNAUTHENTICATED
        request.on_date = "bad-date"
        with pytest.raises(grpc.RpcError) as exc:
            stub.GetLatestValue(request, timeout=1, metadata=metadata)
        assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT


def test_read_retries_transient_error_but_write_does_not(fresh, monkeypatch):
    service = fresh.services["market_data"]
    original = service.list_indicators
    attempts = {"read": 0, "write": 0}

    def list_indicators():
        attempts["read"] += 1
        if attempts["read"] < 3:
            raise ServiceUnavailableError("market-data-service")
        return original()

    def record_value(*args):
        attempts["write"] += 1
        raise ServiceUnavailableError("market-data-service")

    monkeypatch.setattr(service, "list_indicators", list_indicators)
    monkeypatch.setattr(service, "record_value", record_value)
    with market_server(fresh) as remote:
        assert remote.list_indicators()
        with pytest.raises(ServiceUnavailableError):
            remote.record_value(SYSTEM_ACTOR, "REFINANCING_RATE", date.today(), Decimal("8"))
    assert attempts == {"read": 3, "write": 1}


def test_deadline_on_network_read(fresh, monkeypatch):
    service = fresh.services["market_data"]
    release = Event()

    def slow_read():
        release.wait(timeout=3)
        return []

    monkeypatch.setattr(service, "list_indicators", slow_read)
    with market_server(fresh, timeout=0.05) as remote:
        try:
            with pytest.raises(ServiceUnavailableError, match="DEADLINE_EXCEEDED"):
                remote.list_indicators()
        finally:
            release.set()


def test_cache_invalidates_even_if_redis_is_offline_during_write(fresh, monkeypatch, caplog):
    connection = fakeredis.FakeRedis()
    cache = MarketCache(fresh.dbs["market_data"], connection)
    indicator = "REFINANCING_RATE"
    on_date = date(2026, 7, 2)
    cache_get = connection.get
    cache_setex = connection.setex

    def offline(*args):
        raise ConnectionError("offline")

    with caplog.at_level("INFO", logger="ratemon.cache"), market_server(fresh, cache) as remote:
        assert remote.get_latest_value(indicator, on_date).value == Decimal("9.2500")
        assert remote.get_latest_value(indicator, on_date).value == Decimal("9.2500")
        assert "cache hit" in caplog.text
        monkeypatch.setattr(connection, "get", offline)
        monkeypatch.setattr(connection, "setex", offline)
        assert remote.record_value(SYSTEM_ACTOR, indicator, on_date, Decimal("8")).value == Decimal("8.0000")
        assert remote.get_latest_value(indicator, on_date).value == Decimal("8.0000")
        assert "cache read failed" in caplog.text
        monkeypatch.setattr(connection, "get", cache_get)
        monkeypatch.setattr(connection, "setex", cache_setex)
        assert remote.get_latest_value(indicator, on_date).value == Decimal("8.0000")
