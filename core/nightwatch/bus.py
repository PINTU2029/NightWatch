"""In-process pub/sub feeding the SSE stream. A slow browser drops messages instead of slowing the system."""
import asyncio


class Bus:
    def __init__(self):
        self.subs: set[asyncio.Queue] = set()

    def publish(self, kind: str, data) -> None:
        for q in list(self.subs):
            if q.full():
                q.get_nowait()
            q.put_nowait((kind, data))

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self.subs.add(q)
        return q

    def unsubscribe(self, q) -> None:
        self.subs.discard(q)
