def lcg(x: int) -> int:
    return (x * 1103515245 + 12345) & 0x7fffffff


def life(w: int, hh: int, gens: int) -> int:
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
    return alive_total


print(life(64, 64, 2))
