"""Checks that a live map service's reply is a real answer.

A failed service must never read as "nothing here". Two cheap guards:

  checked_json(response, need)  the reply must be JSON, must not carry an
      ArcGIS error body (they arrive with HTTP 200), and must have the
      fields a real answer always has ("features", "count", ...). A reply
      like {} or {"error": ...} raises instead of reading as "no results".

  layer_has_features(url)  one whole-layer count, asked only when a query
      came back empty. A layer that holds nothing at all is broken (or
      mid-reload), so an empty answer from it can't mean "nothing here".
      A good (non-empty) answer is remembered for an hour.

Known limit: a service that answers a real query with a valid-looking empty
result while the rest of its layer is intact can't be told apart from a
genuine "nothing here".
"""

import time

import requests

from http_identity import USER_AGENT  # noqa: E402
LAYER_OK_S = 3600
_layer_ok = {}


class BadServiceReply(requests.RequestException):
    """The service answered, but not with a usable result."""


def checked_json(response, need=()):
    """The reply's JSON, or BadServiceReply. need: keys (any one of them
    suffices when several are given) a real answer always contains."""
    try:
        data = response.json()
    except ValueError as exc:
        raise BadServiceReply("reply wasn't JSON (maintenance page?)") \
            from exc
    if not isinstance(data, dict):
        raise BadServiceReply("reply wasn't a result")
    if "error" in data:
        raise BadServiceReply(f"service error: {str(data['error'])[:120]}")
    if need and not any(key in data for key in need):
        raise BadServiceReply("reply had none of the expected fields "
                              f"({', '.join(need)})")
    return data


def layer_has_features(url, timeout=15, post=True):
    """Whether the map layer at `url` holds any features at all. Raises
    when the count itself can't be read."""
    if _layer_ok.get(url, 0) > time.time():
        return True
    params = {"where": "1=1", "returnCountOnly": "true", "f": "json"}
    call = requests.post if post else requests.get
    response = call(f"{url}/query", **({"data": params} if post else
                                       {"params": params}),
                    timeout=timeout, headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    count = checked_json(response, ("count",)).get("count")
    if count:
        _layer_ok[url] = time.time() + LAYER_OK_S
        return True
    return False


def require_layer_nonempty(url, what, timeout=15, post=True):
    """Call when a query returned no features: raises if the whole layer is
    empty (the service is broken, not "nothing here")."""
    if not layer_has_features(url, timeout, post):
        raise BadServiceReply(f"{what} holds no records right now")
