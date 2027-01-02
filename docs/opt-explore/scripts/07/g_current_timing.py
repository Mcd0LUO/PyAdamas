import time


def lcg(x: int) -> int:
    return (x * 1103515245 + 12345) & 0x7fffffff


def life(w: int, hh: int, gens: int) -> tuple[int, float]:
    total: int = w * hh
    grid = buffer_i32(total)
    nxt = buffer_i32(total)
    x: int = 2024
    i: int = 0
    while i < total:
        x = lcg(x)
        if (x & 1) == 1:
            grid[i] = 1
        i += 1
    xm: list[int] = [0] * w
    xp: list[int] = [0] * w
    ym: list[int] = [0] * hh
    yp: list[int] = [0] * hh
    i = 0
    while i < w:
        xm[i] = (i + w - 1) % w
        xp[i] = (i + 1) % w
        i += 1
    i = 0
    while i < hh:
        ym[i] = (i + hh - 1) % hh
        yp[i] = (i + 1) % hh
        i += 1
    alive_total: int = 0
    t0: float = time.perf_counter()
    g: int = 0
    while g < gens:
        alive: int = 0
        y: int = 0
        while y < hh:
            up: int = ym[y] * w
            dn: int = yp[y] * w
            row: int = y * w
            xi: int = 0
            while xi < w:
                l: int = xm[xi]
                r: int = xp[xi]
                nn: int = grid[up + l] + grid[up + xi] + grid[up + r] + grid[row + l] + grid[row + r] + grid[dn + l] + grid[dn + xi] + grid[dn + r]
                cur: int = grid[row + xi]
                nv: int = 0
                if cur == 1:
                    if nn == 2 or nn == 3:
                        nv = 1
                elif nn == 3:
                    nv = 1
                nxt[row + xi] = nv
                alive += nv
                xi += 1
            y += 1
        tg = grid
        grid = nxt
        nxt = tg
        alive_total = alive_total * 31 + alive
        g += 1
    return alive_total, time.perf_counter() - t0


def bfs(n: int, deg: int) -> tuple[int, float]:
    adj = buffer_i32(n * deg)
    x: int = 12345
    i: int = 0
    while i < n * deg:
        x = (x * 1103515245 + 12345) & 0x7fffffff
        adj[i] = x % n
        i += 1
    visited = buffer_i32(n)
    queue = buffer_i32(n)
    t0: float = time.perf_counter()
    head: int = 0
    tail: int = 1
    queue[0] = 0
    visited[0] = 1
    total: int = 0
    cnt: int = 0
    while head < tail:
        u: int = queue[head]
        head += 1
        cnt += 1
        total += u
        base: int = u * deg
        k: int = 0
        while k < deg:
            v: int = adj[base + k]
            if visited[v] == 0:
                visited[v] = 1
                queue[tail] = v
                tail += 1
            k += 1
    return cnt, time.perf_counter() - t0


def main() -> None:
    i: int = 0
    life_ms: float = 0.0
    life_check: int = 0
    while i < 3:
        c, d = life(128, 128, 8)
        life_check = c
        life_ms += d * 1000.0
        i += 1
    print("G13_SCALED_MS", life_ms / 3.0, life_check)

    i = 0
    bfs_ms: float = 0.0
    bfs_check: int = 0
    while i < 1:
        c, d = bfs(300000, 8)
        bfs_check = c
        bfs_ms += d * 1000.0
        i += 1
    print("G7_SCALED_MS", bfs_ms / 3.0, bfs_check)


main()
