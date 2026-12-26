# Every route slow, database fine

Symptoms: all routes slow down together, event loop lag is high, and database query time is normal.

Something is blocking the async worker: time.sleep, a synchronous network call or a heavy loop. Look for it in the latest deploy, even if the changed file belongs to another route.

Fix: roll back.
