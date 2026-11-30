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

PRODUCT_KEY_TEMPLATE = "product:{product_id}"
PRODUCT_LIST_KEY = "products:all"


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


def get_product(product_id):
    cached = _safe_get(PRODUCT_KEY_TEMPLATE.format(product_id=product_id))
    return json.loads(cached) if cached is not None else None


def set_product(product_id, data):
    _safe_set(PRODUCT_KEY_TEMPLATE.format(product_id=product_id), json.dumps(data))


def delete_product(product_id):
    _safe_delete(PRODUCT_KEY_TEMPLATE.format(product_id=product_id))


def get_product_list():
    cached = _safe_get(PRODUCT_LIST_KEY)
    return json.loads(cached) if cached is not None else None


def set_product_list(data):
    _safe_set(PRODUCT_LIST_KEY, json.dumps(data))


def delete_product_list():
    _safe_delete(PRODUCT_LIST_KEY)
