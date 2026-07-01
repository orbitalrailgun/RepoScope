from reposcope.ratelimit.sql_state_store import SqlTokenStateStore
from reposcope.ratelimit.token_pool import TokenPool, fingerprint
from reposcope.storage.db import get_engine, init_db, session_scope


def test_cooldown_survives_across_pool_instances(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)

    with session_scope(engine) as session:
        store = SqlTokenStateStore(session)
        pool = TokenPool(["tok-a"], provider="github", state_store=store)
        handle = pool.acquire()
        pool.cooldown(handle, 9999)

    # A brand-new process (new session, new TokenPool) should see the persisted cooldown
    # instead of immediately hammering the token again.
    with session_scope(engine) as session:
        store = SqlTokenStateStore(session)
        pool = TokenPool(["tok-a"], provider="github", state_store=store)
        loaded = store.load("github", fingerprint("tok-a"))
        assert loaded is not None
        _, _, cooldown_until = loaded
        assert cooldown_until > 0
        assert pool._handles[0].cooldown_until == cooldown_until


def test_fingerprint_never_stores_raw_token(tmp_path):
    engine = get_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)

    with session_scope(engine) as session:
        store = SqlTokenStateStore(session)
        pool = TokenPool(["super-secret-token"], provider="github", state_store=store)
        pool.cooldown(pool.acquire(), 5)

    with session_scope(engine) as session:
        from reposcope.storage.models import RateLimitState

        rows = session.query(RateLimitState).all()
        assert len(rows) == 1
        assert "super-secret-token" not in rows[0].token_fingerprint
