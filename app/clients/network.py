"""gRPC clients and servers for the five domain services."""

import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextvars import ContextVar
from dataclasses import dataclass
from hmac import compare_digest
from threading import Lock
from types import SimpleNamespace

import grpc
from grpc_health.v1 import health, health_pb2, health_pb2_grpc
from sqlalchemy.exc import OperationalError

from app.clients.rpc_contracts import CONTRACTS
from app.shared import errors
from app.shared.tracing import operation_id

log = logging.getLogger("ratemon.grpc")
deadline = ContextVar("grpc_deadline", default=None)
TRANSIENT = {grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED}
CHANNEL_OPTIONS = (
    ("grpc.enable_retries", 0),
    ("grpc.use_local_subchannel_pool", 1),
    ("grpc.dns_min_time_between_resolutions_ms", 1000),
    ("grpc.initial_reconnect_backoff_ms", 200),
    ("grpc.max_reconnect_backoff_ms", 1000),
)
ERRORS = {
    cls.grpc_status: cls for cls in (
        errors.ValidationError, errors.PreconditionError, errors.ForbiddenError,
        errors.UnauthenticatedError, errors.TooManyRequestsError,
    )
}


def readonly(method):
    return method.startswith(("get_", "list_")) or method in {
        "preview", "portfolio_summary", "metrics_trend", "proposal_statistics", "alert_statistics",
    }


def rpc_error(exc, service):
    status = exc.code()
    metadata = dict(exc.trailing_metadata() or ())
    details = json.loads(metadata.get("domain-details-bin", b"{}"))
    if status in TRANSIENT:
        return errors.ServiceUnavailableError(details.get("service", service), status.name)
    if status == grpc.StatusCode.NOT_FOUND:
        return errors.NotFoundError(details.get("entity", service), details.get("key", ""), exc.details())
    return ERRORS.get(status.name, errors.DomainError)(exc.details(), **details)


@dataclass
class Connection:
    channel: grpc.Channel
    stub: object
    active_calls: int = 0


class Remote:
    def __init__(self, name, contract, target, service_token, timeout):
        self.name = name
        self.contract = contract
        self.timeout = timeout
        self.target = target
        self._connection_lock = Lock()
        self._connection = self._connect()
        self.metadata = (("service-token", service_token),)

    def _connect(self):
        channel = grpc.insecure_channel(self.target, options=CHANNEL_OPTIONS)
        return Connection(channel, getattr(self.contract.grpc, self.contract.service + "Stub")(channel))

    @property
    def channel(self):
        return self._connection.channel

    def _invoke(self, binding, request, timeout, request_id):
        with self._connection_lock:
            connection = self._connection
            connection.active_calls += 1
        try:
            rpc = getattr(connection.stub, binding.name)
            return rpc(request, timeout=timeout, metadata=(*self.metadata, ("request-id", request_id)))
        except grpc.RpcError as exc:
            # Resolve the service again after a transport failure. Compose can assign a new IP on restart.
            if exc.code() in TRANSIENT and "domain-details-bin" not in dict(exc.trailing_metadata() or ()):
                with self._connection_lock:
                    if self._connection is connection:
                        self._connection = self._connect()
            raise
        finally:
            with self._connection_lock:
                connection.active_calls -= 1
                if connection is not self._connection and not connection.active_calls:
                    connection.channel.close()

    def _call(self, method, *args):
        binding = self.contract.methods[method]
        request = binding.make_request(args)
        attempts = 3 if readonly(method) else 1
        inherited_deadline = deadline.get()
        for attempt in range(1, attempts + 1):
            remaining = inherited_deadline - time.monotonic() - 0.05 if inherited_deadline else self.timeout
            if remaining <= 0:
                raise errors.ServiceUnavailableError(self.name, "DEADLINE_EXCEEDED")
            try:
                request_id = operation_id.get()
                log.info("call %s.%s attempt=%s request_id=%s", self.name, binding.name, attempt, request_id)
                response = self._invoke(binding, request, min(remaining, self.timeout), request_id)
                return binding.parse_response(response)
            except grpc.RpcError as exc:
                log.warning("call failed %s.%s attempt=%s status=%s request_id=%s",
                            self.name, binding.name, attempt, exc.code().name, request_id)
                delay = 0.2 * 2 ** (attempt - 1)
                if exc.code() in TRANSIENT and attempt < attempts and (not inherited_deadline or
                        inherited_deadline > time.monotonic() + delay + 0.05):
                    time.sleep(delay)
                    continue
                raise rpc_error(exc, self.name) from exc


def client(name, *, target=None, service_token=None, timeout=None):
    contract = CONTRACTS[name]
    remote_type = type("Remote" + contract.service, (Remote, contract.interface), {})
    return remote_type(
        contract.interface.service_name, contract,
        target or os.getenv(name.upper() + "_GRPC", f"{name}:50051"),
        service_token or os.getenv("SERVICE_TOKEN", "dev-service-token"),
        float(os.getenv("GRPC_TIMEOUT", "5")) if timeout is None else timeout,
    )


def serve(name, service, *, address="[::]:50051", service_token=None, response_cache=None):
    contract = CONTRACTS[name]
    expected_token = (service_token or os.getenv("SERVICE_TOKEN", "dev-service-token")).encode()

    def handler(method, rpc):
        operation = getattr(service, method)

        def call(request, context):
            metadata = dict(context.invocation_metadata())
            token = metadata.get("service-token", "")
            if not compare_digest(token.encode(), expected_token):
                context.abort(grpc.StatusCode.UNAUTHENTICATED, "Invalid service token")
            try:
                arguments = rpc.parse_request(request)
            except (ValueError, KeyError, TypeError) as exc:
                log.warning("invalid request %s.%s: %s", name, rpc.name, exc)
                context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Invalid protobuf field")
            remaining = context.time_remaining()
            marker = deadline.set(None if remaining is None else time.monotonic() + remaining)
            request_id = metadata.get("request-id", "-")
            trace = operation_id.set(request_id)
            try:
                log.info("operation %s.%s request_id=%s", name, rpc.name, request_id)
                def execute():
                    return rpc.make_response(operation(*arguments))

                response = response_cache.read(method, request, rpc.response, execute) if response_cache else execute()
                log.info("completed %s.%s request_id=%s", name, rpc.name, request_id)
                return response
            except errors.DomainError as exc:
                log.warning("domain error %s.%s status=%s request_id=%s: %s",
                            name, rpc.name, exc.grpc_status, request_id, exc)
                context.set_trailing_metadata((("domain-details-bin", json.dumps(exc.details, default=str).encode()),))
                context.abort(getattr(grpc.StatusCode, exc.grpc_status), str(exc))
            except OperationalError:
                log.exception("database failure %s.%s request_id=%s", name, rpc.name, request_id)
                context.abort(grpc.StatusCode.UNAVAILABLE, "Database temporarily unavailable")
            except Exception:
                log.exception("operation failed %s.%s request_id=%s", name, rpc.name, request_id)
                context.abort(grpc.StatusCode.INTERNAL, "Internal service error")
            finally:
                deadline.reset(marker)
                operation_id.reset(trace)

        return call

    servicer = SimpleNamespace(**{rpc.name: handler(method, rpc) for method, rpc in contract.methods.items()})
    server = grpc.server(ThreadPoolExecutor(max_workers=16))
    getattr(contract.grpc, f"add_{contract.service}Servicer_to_server")(servicer, server)
    health_service = health.HealthServicer()
    health_service.set("", health_pb2.HealthCheckResponse.SERVING)
    health_pb2_grpc.add_HealthServicer_to_server(health_service, server)
    port = server.add_insecure_port(address)
    server.start()
    log.info("serving %s on port %s", contract.service, port)
    return server, port
