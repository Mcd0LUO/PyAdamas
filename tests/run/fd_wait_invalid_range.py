# asyncio.wait_writable fd range check (149 audit invalidfd).
# poll's fd field is int: 4294967297 truncates to a writable 1, and negative values are silently ignored by poll
# (only an external timeout ends it). Neither means 'wait on this fd'; per language.md:656-659 the
# contract ends the wait with OSError; 999999 is still an int, so poll's POLLNVAL reports the error.
import asyncio


async def probe(fd: int) -> None:
    try:
        await asyncio.wait_for(asyncio.wait_writable(fd), 0.05)
        print("ready")
    except TimeoutError:
        print("timeout")
    except OSError:
        print("bad")


asyncio.run(probe(999999))
asyncio.run(probe(4294967297))
asyncio.run(probe(-1))
# A valid fd must not be caught by the range check
asyncio.run(probe(1))

# --- expect ---
# bad
# bad
# bad
# ready
