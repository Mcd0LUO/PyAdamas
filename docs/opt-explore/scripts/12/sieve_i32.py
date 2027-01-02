def main() -> int:
    limit: int = 200000
    sieve = buffer_i32(limit + 1)
    sieve[0] = 1
    sieve[1] = 1
    i: int = 2
    while i * i <= limit:
        if sieve[i] == 0:
            j: int = i * i
            while j <= limit:
                sieve[j] = 1
                j += i
        i += 1
    cnt: int = 0
    k: int = 2
    while k <= limit:
        if sieve[k] == 0:
            cnt += 1
        k += 1
    print(cnt)
    return 0

main()
