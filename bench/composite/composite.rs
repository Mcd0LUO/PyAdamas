fn numeric_kernel(n: i64, acc: u32) -> u32 {
    let mut h = acc;
    let mut x: u64 = 1234567;
    let mut f: f64 = 0.0;
    let mut i: i64 = 0;
    while i < n {
        x = (x * 1103515245 + 12345) & 0x7fffffff;
        let m = x & 3;
        if m == 0 {
            h ^= (x >> 2) as u32;
        } else if m == 1 {
            h = h.wrapping_add(x as u32);
        } else {
            h = h.wrapping_mul(3).wrapping_add((x & 65535) as u32);
        }
        f += 1.0 / (((i & 1023) + 1) as f64);
        i += 1;
    }
    h ^ ((f * 1000.0) as u32)
}

fn sort_kernel(rounds: i32, acc: u32) -> u32 {
    let mut h = acc;
    let mut seed: i32 = 0;
    while seed < rounds {
        let mut rows: Vec<(i64, i64, i64)> = Vec::with_capacity(500);
        let mut x: i64 = seed as i64;
        for _ in 0..500 {
            x = (x * 1103515245 + 12345) % 2147483648;
            let a = x % 1000;
            x = (x * 1103515245 + 12345) % 2147483648;
            let b = x % 1000;
            rows.push((a, b, a + b));
        }
        rows.sort();
        for i in 0..500 {
            let (a, b, c) = rows[i];
            h = h
                .wrapping_mul(31)
                .wrapping_add((a as u32).wrapping_mul(1000003))
                .wrapping_add((b as u32).wrapping_mul(1009))
                .wrapping_add(c as u32);
        }
        seed += 1;
    }
    h
}

fn string_kernel(rounds: i32, acc: u32) -> u32 {
    let mut h = acc;
    let mut total_len: u32 = 0;
    let mut seed: i32 = 0;
    while seed < rounds {
        let mut x: i64 = seed as i64;
        let mut parts: Vec<String> = Vec::with_capacity(60);
        for _ in 0..60 {
            x = (x * 1103515245 + 12345) % 2147483648;
            parts.push((x % 10).to_string());
        }
        let line = parts.join("");
        let transformed: String = line
            .chars()
            .map(|ch| if ch == '0' { '_' } else { ch })
            .collect();
        total_len = total_len.wrapping_add(transformed.len() as u32);
        for b in transformed.as_bytes() {
            h = (h ^ (*b as u32)).wrapping_mul(16777619);
        }
        h = (h ^ 10).wrapping_mul(16777619);
        seed += 1;
    }
    h ^ total_len
}

fn main() {
    let mut h = numeric_kernel(2000000, 2166136261);
    h = sort_kernel(1200, h);
    h = string_kernel(60000, h);
    println!("{}", h);
}
