"""Redis cache for typed market-data responses."""

import logging
import os
from hashlib import sha256

import redis
from google.protobuf.message import DecodeError

from app.services.market_data.models import CacheRevision

log = logging.getLogger("ratemon.cache")
CATALOG_METHODS = {"list_indicators", "get_indicator"}
VALUE_METHODS = {"get_latest_value", "list_values", "get_statistics"}


class MarketCache:
    def __init__(self, database, connection=None, ttl=60):
        self.database = database
        self.redis = (connection if connection is not None else
                      redis.Redis.from_url(os.getenv("REDIS_URL", "redis://redis:6379/0"),
                                           socket_timeout=0.4, socket_connect_timeout=0.4))
        self.ttl = ttl

    def read(self, method, request, response_type, load):
        if method not in CATALOG_METHODS and method not in VALUE_METHODS:
            return load()
        scope = request.indicator_code if method in VALUE_METHODS else "catalog"
        with self.database.session() as session:
            revision = session.get(CacheRevision, scope)
            version = revision.version if revision else "initial"
        digest = sha256(request.SerializeToString(deterministic=True)).hexdigest()
        key = f"ratemon:market:v1:{scope}:{version}:{method}:{digest}"
        try:
            cached = self.redis.get(key)
            if cached is not None:
                response = response_type.FromString(cached)
                log.info("cache hit method=%s scope=%s", method, scope)
                return response
        except (redis.RedisError, DecodeError) as exc:
            log.warning("cache read failed method=%s scope=%s error=%s", method, scope, type(exc).__name__)

        response = load()
        try:
            self.redis.setex(key, self.ttl, response.SerializeToString())
            log.info("cache fill method=%s scope=%s revision=%s", method, scope, version)
        except redis.RedisError as exc:
            log.warning("cache write failed method=%s scope=%s error=%s", method, scope, type(exc).__name__)
        return response
