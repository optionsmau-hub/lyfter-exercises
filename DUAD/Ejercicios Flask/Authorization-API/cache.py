import json
import logging
import os

import redis
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# A single connection string keeps this compatible with hosted Redis
# providers (which hand out one URL with embedded credentials) and with
# a local "redis://localhost:6379/0" during development.
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
CACHE_TTL_SECONDS = int(os.environ.get("CACHE_TTL_SECONDS", "300"))

redis_client = redis.Redis.from_url(REDIS_URL, decode_responses=True)

def _safe_get(key):
    # A cache outage must not take the API down with it: a Redis error is
    # treated as a cache miss so the caller falls back to the database.
    try:
        return redis_client.get(key)
    except redis.exceptions.RedisError:
        logger.warning("Redis GET failed for key %s", key, exc_info=True)
        return None


def _safe_set(key, value):
    try:
        redis_client.set(key, value, ex=CACHE_TTL_SECONDS)
    except redis.exceptions.RedisError:
        logger.warning("Redis SET failed for key %s", key, exc_info=True)


def _safe_delete(*keys):
    try:
        redis_client.delete(*keys)
    except redis.exceptions.RedisError:
        logger.warning("Redis DELETE failed for keys %s", keys, exc_info=True)


class EntityCache:
    """Cache-aside helper for one entity, built around its key prefix.

    Each entity gets one key per item ("<prefix>:<id>") plus one key for
    the whole serialized list. Caching another entity only takes a new
    instance, e.g. EntityCache("invoice", "invoices:all").
    """

    def __init__(self, prefix, list_key):
        self.prefix = prefix
        self.list_key = list_key

    def _item_key(self, item_id):
        return f"{self.prefix}:{item_id}"

    def get(self, item_id):
        cached = _safe_get(self._item_key(item_id))
        return json.loads(cached) if cached is not None else None

    def set(self, item_id, data):
        _safe_set(self._item_key(item_id), json.dumps(data))

    def delete(self, item_id):
        _safe_delete(self._item_key(item_id))

    def get_list(self):
        cached = _safe_get(self.list_key)
        return json.loads(cached) if cached is not None else None

    def set_list(self, data):
        _safe_set(self.list_key, json.dumps(data))

    def delete_list(self):
        _safe_delete(self.list_key)

    def invalidate(self, item_id):
        # A write to one item stales its own entry and the list that
        # contains it, but never another item's entry. Both keys go in a
        # single DELETE so Redis is hit once.
        _safe_delete(self._item_key(item_id), self.list_key)


product_cache = EntityCache("product", "products:all")
