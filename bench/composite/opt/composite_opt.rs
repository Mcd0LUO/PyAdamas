fn numeric_kernel(n: i64, acc: u32) -> u32 {
    let mut h = acc;
    let mut x: u64 = 1234567;
    let mut f: f64 = 0.0;
    for i in 0..n {
        x = (x * 1103515245 + 12345) & 0x7fffffff;
        let m = x & 3;
        if m == 0 {
            h ^= (x >> 2) as u32;
        } else if m == 1 {
            h = h.wrapping_add(x as u32);
        } else {
            h = h.wrapping_mul(3).wrapping_add((x & 65535) as u32);
        }
        f += 1.0 / ((i & 1023) + 1) as f64;
    }
    h ^ ((f * 1000.0) as u32)
}

fn radix_sort_u64(a: &mut [u64; 500]) {
    let mut tmp = [0u64; 500];
    let mut src_is_tmp = false;
    for shift in (0..20).step_by(7) {
        let mut count = [0usize; 128];
        {
            let src: &[u64; 500] = if src_is_tmp { &tmp } else { a };
            for i in 0..500 {
                count[((src[i] >> shift) & 127) as usize] += 1;
            }
        }
        let mut sum = 0usize;
        for i in 0..128 {
            let c = count[i];
            count[i] = sum;
            sum += c;
        }
        let src: &[u64; 500] = if src_is_tmp { &tmp } else { a };
        let src_copy = *src;
        if src_is_tmp {
            for i in 0..500 {
                let d = ((src_copy[i] >> shift) & 127) as usize;
                a[count[d]] = src_copy[i];
                count[d] += 1;
            }
        } else {
            for i in 0..500 {
                let d = ((src_copy[i] >> shift) & 127) as usize;
                tmp[count[d]] = src_copy[i];
                count[d] += 1;
            }
        }
        src_is_tmp = !src_is_tmp;
    }
    if src_is_tmp {
        a.copy_from_slice(&tmp);
    }
}

fn sort_kernel(rounds: i32, acc: u32) -> u32 {
    let mut h = acc;
    let mut rows = [0u64; 500];
    for seed in 0..rounds {
        let mut x: u64 = seed as u64;
        for i in 0..500 {
            x = (x * 1103515245 + 12345) & 0x7fffffff;
            let a = x % 1000;
            x = (x * 1103515245 + 12345) & 0x7fffffff;
            let b = x % 1000;
            rows[i] = (a << 10) | b;
        }
        radix_sort_u64(&mut rows);
        for i in 0..500 {
            let k = rows[i];
            let a = (k >> 10) as u32;
            let b = (k & 1023) as u32;
            h = h
                .wrapping_mul(31)
                .wrapping_add(a.wrapping_mul(1000003))
                .wrapping_add(b.wrapping_mul(1009))
                .wrapping_add(a.wrapping_add(b));
        }
    }
    h
}

fn string_kernel(rounds: i32, acc: u32) -> u32 {
    let mut h = acc;
    let mut total_len: u32 = 0;
    let mut buf = [0u8; 60];
    for seed in 0..rounds {
        let mut x: u64 = seed as u64;
        for i in 0..60 {
            x = (x * 1103515245 + 12345) & 0x7fffffff;
            buf[i] = 48 + (x % 10) as u8;
        }
        total_len = total_len.wrapping_add(60);
        for i in 0..60 {
            let b = if buf[i] == 48 { 95 } else { buf[i] };
            h = (h ^ (b as u32)).wrapping_mul(16777619);
        }
        h = (h ^ 10).wrapping_mul(16777619);
    }
    h ^ total_len
}

fn main() {
    let mut h = numeric_kernel(2000000, 2166136261);
    h = sort_kernel(1200, h);
    h = string_kernel(60000, h);
    println!("{}", h);
}
