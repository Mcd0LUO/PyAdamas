const N: usize = 780000;
const FNV_OFFSET: u64 = 2166136261;
const FNV_PRIME: u64 = 16777619;

fn fnv_int(mut h: u64, value: i64) -> u64 {
    for b in format!("{}\n", value).as_bytes() {
        h ^= *b as u64;
        h = h.wrapping_mul(FNV_PRIME);
        h &= 0xffff_ffff;
    }
    h
}

fn fib_memo(n: usize, memo: &mut [i64; 26]) -> i64 {
    if n < 2 {
        return n as i64;
    }
    if memo[n] >= 0 {
        return memo[n];
    }
    let value = fib_memo(n - 1, memo) + fib_memo(n - 2, memo);
    memo[n] = value;
    value
}

fn main() {
    let mut total = 0i64;
    let mut last = [-1i64; 26];

    for _ in 0..N {
        let mut memo = [-1i64; 26];
        total += fib_memo(25, &mut memo);
        last = memo;
    }

    let mut digest = FNV_OFFSET;
    for (key, value) in last.iter().enumerate() {
        let value = if key < 2 { key as i64 } else { *value };
        digest = fnv_int(digest, value);
    }

    println!("P36_MEMO");
    println!("N={}", N);
    println!("total={}", total);
    println!("memo_hash={:08x}", digest);
    println!();
}
