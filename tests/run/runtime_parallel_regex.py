# pyadamas: vt-isolate
# Only integer results cross M boundaries; programs and Match objects stay local.
import re


def worker(ch, seed: int) -> None:
    score = 0
    fixed = re.compile(r"(?P<outer>(?P<inner>a))")
    for i in range(250):
        if (i + seed) % 7 == 0:
            re.purge()
        if re.sub(r".*?", "X", "a中") == "XXXXX":
            score += 1
        if len(re.split(r".*?", "a")) == 4:
            score += 1
        tag = str((i + seed) % 17)
        if re.search("^" + tag + "$", tag) is not None:
            score += 1
        match = fixed.search("a")
        if match is not None:
            if match.lastindex == 1 and match.lastgroup == "outer":
                score += 1
    ch.send(score)


ch = make_chan(int, 8)
handles = []
for worker_id in range(8):
    handles.append(go worker(ch, worker_id))
for handle in handles:
    join(handle)
total = 0
for j in range(8):
    total += ch.recv()
print(total)

# --- expect ---
# 8000
