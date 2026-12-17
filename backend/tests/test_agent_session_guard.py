"""B7: lease renewal keeps ownership; a takeover closes the old socket."""
import asyncio

from agent_runtime.session_guard import LeaseRenewer, SocketOwnership


class FakeEventLog:
    def __init__(self, ok: bool = True):
        self.ok = ok
        self.calls = []

    def renew_lease(self, session_id, owner_id, ttl_seconds):
        self.calls.append((session_id, owner_id, ttl_seconds))
        return self.ok


def _run_renewer(log: FakeEventLog) -> list:
    async def scenario():
        renewer = LeaseRenewer(log, "s1", "pod-a", 6, interval=0.01)
        renewer.start()
        await asyncio.sleep(0.05)
        await renewer.stop()
        return log.calls

    return asyncio.run(scenario())


def test_lease_is_renewed_while_connected():
    calls = _run_renewer(FakeEventLog(ok=True))
    assert len(calls) >= 2
    assert all(call == ("s1", "pod-a", 6) for call in calls)


def test_renewal_stops_when_ownership_is_lost():
    calls = _run_renewer(FakeEventLog(ok=False))
    assert len(calls) == 1


class FakeSocket:
    def __init__(self):
        self.closed = []

    async def close(self, code=None, reason=None):
        self.closed.append((code, reason))


def test_takeover_closes_the_old_socket_and_unregister_is_identity_checked():
    async def scenario():
        ownership = SocketOwnership()
        old, new = FakeSocket(), FakeSocket()
        assert await ownership.register("s1", old)
        assert await ownership.register("s1", new, takeover=False) is False
        assert await ownership.register("s1", new, takeover=True) is True
        assert old.closed and old.closed[0][0] == SocketOwnership.CLOSE_CODE
        assert ownership.peek("s1") is new
        # The old connection's finally must not tear down the new owner.
        assert ownership.unregister("s1", old) is False
        assert ownership.unregister("s1", new) is True
        assert ownership.peek("s1") is None

    asyncio.run(scenario())
