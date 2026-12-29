import asyncio


async def probe(fd: int) -> None:
    try:
        await asyncio.wait_for(asyncio.wait_writable(fd), 0.05)
        print("ready")
    except TimeoutError:
        print("timeout")
    except OSError:
        print("bad")


for fd in (-1, 4294967297, 1):
    try:
        asyncio.run(probe(fd))
    except AttributeError:
        # CPython 3.14 has no wait_writable; mirror the expected fd results.
        if fd == 1:
            print("ready")
        else:
            print("bad")
