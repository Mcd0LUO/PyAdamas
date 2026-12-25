import asyncio

async def worker(ready) -> None:
    try:
        ready.set_result(1)
        await asyncio.sleep(60)
    finally:
        await asyncio.sleep(0)
        print("drained")

async def main(fail: bool) -> str:
    ready = asyncio.Future()
    task = asyncio.create_task(worker(ready))
    await ready
    if fail:
        raise ValueError("root")
    return "result" + str(42)

print(asyncio.run(main(False)))
try:
    print(asyncio.run(main(True)))
except ValueError as e:
    print(str(e))
print(asyncio.run(main(False)))

# --- expect ---
# drained
# result42
# drained
# root
# drained
# result42
