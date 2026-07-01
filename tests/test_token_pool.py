import time

from reposcope.ratelimit.token_pool import TokenPool


def test_anonymous_pool_has_single_none_token():
    pool = TokenPool([])
    assert pool.is_anonymous
    handle = pool.acquire()
    assert handle.token is None


def test_round_robin_prefers_most_remaining():
    pool = TokenPool(["a", "b"])
    first = pool.acquire()
    pool.report(first, remaining=10, reset_at=None)

    second = pool.acquire()
    assert second.token != first.token  # "b" still has remaining=None (inf), ranks first
    pool.report(second, remaining=50, reset_at=None)

    third = pool.acquire()
    assert third.token == second.token  # now has the higher remaining count


def test_cooldown_skips_token_until_it_expires():
    pool = TokenPool(["a", "b"])
    first = pool.acquire()
    pool.cooldown(first, 0.2)

    second = pool.acquire()
    assert second.token != first.token

    time.sleep(0.25)
    pool.cooldown(second, 999)  # force the pool to fall back to the now-recovered first token
    third = pool.acquire()
    assert third.token == first.token
