const N: usize = 264000;
const FNV_OFFSET: u64 = 2166136261;
const FNV_PRIME: u64 = 16777619;
const LCG_MOD: i64 = 1 << 31;

fn fnv_text(mut h: u64, text: &str) -> u64 {
    for b in text.as_bytes() {
        h ^= *b as u64;
        h = h.wrapping_mul(FNV_PRIME);
        h &= 0xffff_ffff;
    }
    h
}

fn main() {
    let mut total_len = 0i64;
    let mut content_hash = FNV_OFFSET;
    let mut last_line = String::new();

    for seed in 0..N as i64 {
        let mut x = seed;
        let mut parts = Vec::with_capacity(60);
        for _ in 0..60 {
            x = (x * 1103515245 + 12345) % LCG_MOD;
            parts.push((x % 10).to_string());
        }
        let line = parts.join("");
        let transformed: String = line
            .chars()
            .map(|ch| if ch == '0' { '_' } else { ch })
            .collect();

        total_len += transformed.len() as i64;
        content_hash = fnv_text(content_hash, &format!("{}\n", transformed));
        last_line = transformed;
    }

    println!("P36_STRING");
    println!("N={}", N);
    println!("total_len={}", total_len);
    println!("content_hash={:08x}", content_hash);
    println!("last_len={}", last_line.len());
    println!("last_line={}", last_line);
    println!();
}
