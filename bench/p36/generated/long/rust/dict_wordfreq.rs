use std::collections::HashMap;

const N: usize = 14000;
const FNV_OFFSET: u64 = 2166136261;
const FNV_PRIME: u64 = 16777619;
const LCG_MOD: i64 = 1 << 31;

const WORDS: [&str; 16] = [
    "alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta",
    "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron", "pi",
];

fn fnv_text(mut h: u64, text: &str) -> u64 {
    for b in text.as_bytes() {
        h ^= *b as u64;
        h = h.wrapping_mul(FNV_PRIME);
        h &= 0xffff_ffff;
    }
    h
}

fn main() {
    let mut total_words = 0i64;
    let mut entry_hash = FNV_OFFSET;
    let mut top3_hash = FNV_OFFSET;
    let mut last: Vec<(String, i64)> = Vec::new();

    for seed in 0..N as i64 {
        let mut counts: HashMap<&str, i64> = HashMap::new();
        let mut x = seed;
        for _ in 0..400 {
            x = (x * 1103515245 + 12345) % LCG_MOD;
            *counts.entry(WORDS[(x % 16) as usize]).or_insert(0) += 1;
        }
        total_words += 400;

        let mut rows: Vec<(i64, String, i64)> = counts
            .iter()
            .map(|(word, count)| (-*count, word.to_string(), *count))
            .collect();
        rows.sort_by(|a, b| a.0.cmp(&b.0).then(a.1.cmp(&b.1)));
        last = rows.iter().map(|(_, w, c)| (w.clone(), *c)).collect();

        for (_, word, count) in &rows {
            entry_hash = fnv_text(
                entry_hash,
                &format!("{},{}\n", word, count),
            );
        }
        for i in 0..3 {
            top3_hash = fnv_text(top3_hash, &format!("{}\n", rows[i].1));
        }
    }

    println!("P36_WORDFREQ");
    println!("N={}", N);
    println!("words={}", total_words);
    println!("entry_hash={:08x}", entry_hash);
    println!("top3_hash={:08x}", top3_hash);
    println!("last_count={}", last.len());
    for (word, count) in &last {
        println!("{},{}", word, count);
    }
    println!();
}
