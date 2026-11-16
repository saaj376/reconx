"""Redis-atomic per-workspace/principal HTTP admission, with fail-closed OIDC mode."""

from hashlib import sha256
from redis import Redis
from fastapi import HTTPException

SCRIPT = """local n=redis.call('INCR',KEYS[1]); if n==1 then redis.call('EXPIRE',KEYS[1],60) end; return n"""


def enforce(settings, ctx):
    key = (
        "reconx:http-budget:"
        + sha256((str(ctx.tenant_id) + ":" + ctx.actor_id).encode()).hexdigest()
    )
    client = Redis.from_url(
        settings.redis_url.get_secret_value(),
        socket_connect_timeout=0.3,
        socket_timeout=0.3,
    )
    try:
        count = client.eval(SCRIPT, 1, key)
    except Exception:
        raise HTTPException(
            503,
            "Identity admission service is unavailable",
            headers={"Retry-After": "5"},
        ) from None
    finally:
        client.close()
    if count > settings.http_requests_per_minute:
        raise HTTPException(
            429, "Workspace request budget exceeded", headers={"Retry-After": "60"}
        )
