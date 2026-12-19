# Coroutine and async generator locals survive suspension, not failed assignments.
import asyncio


async def read(flag: bool) -> int:
    if flag:
        value = 0
    await asyncio.sleep(0)
    return value

print(asyncio.run(read(True)))
try:
    print(asyncio.run(read(False)))
except UnboundLocalError:
    print("missing async")


async def agen(flag: bool):
    if flag:
        value = 3
    yield 1
    await asyncio.sleep(0)
    yield value

async def collect() -> None:
    for flag in [True, False]:
        try:
            async for item in agen(flag):
                print(item)
        except UnboundLocalError:
            print("missing agen")

asyncio.run(collect())


async def erase(arg: str, flag: bool) -> str:
    await asyncio.sleep(0)
    del arg
    await asyncio.sleep(0)
    if flag:
        arg = "again"
    return arg

print(asyncio.run(erase("old", True)))
try:
    print(asyncio.run(erase("old", False)))
except UnboundLocalError:
    print("removed")


async def capture() -> None:
    try:
        raise ValueError("bad")
    except ValueError as reason:
        await asyncio.sleep(0)
        print(str(reason))
    print(reason)

try:
    asyncio.run(capture())
except UnboundLocalError:
    print("cleared async")


async def fail() -> int:
    await asyncio.sleep(0)
    raise ValueError("fail")

async def maybe(flag: bool) -> int:
    if flag:
        result = 3
    try:
        result = await fail()
    except ValueError:
        await asyncio.sleep(0)
    return result

print(asyncio.run(maybe(True)))
try:
    print(asyncio.run(maybe(False)))
except UnboundLocalError:
    print("await failed")


async def task(flag: bool) -> int:
    if flag:
        counter = 4
    async def read() -> int:
        return counter
    return await read()

print(asyncio.run(task(True)))
try:
    print(asyncio.run(task(False)))
except NameError:
    print("missing")


async def owner() -> None:
    try:
        raise ValueError("oops")
    except ValueError as ex:
        async def get() -> str:
            await asyncio.sleep(0)
            return str(ex)
        print(await get())
    print(await get())

try:
    asyncio.run(owner())
except NameError:
    print("empty async cell")


async def sleeper(flag: bool) -> None:
    if flag:
        state = "cancel"
    try:
        await asyncio.sleep(1)
    finally:
        print(state)

async def stop(flag: bool) -> None:
    t = asyncio.create_task(sleeper(flag))
    await asyncio.sleep(0)
    t.cancel()
    try:
        await t
    except UnboundLocalError:
        print("unbound cancellation")
    except BaseException:
        print("cancelled")

asyncio.run(stop(True))
asyncio.run(stop(False))

# --- expect ---
# 0
# missing async
# 1
# 3
# 1
# missing agen
# again
# removed
# bad
# cleared async
# 3
# await failed
# 4
# missing
# oops
# empty async cell
# cancel
# cancelled
# unbound cancellation
