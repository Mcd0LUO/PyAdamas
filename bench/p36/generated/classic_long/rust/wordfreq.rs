use std::collections::HashMap;

const N: i32 = 3200000;

fn main() {
    let mut x: i64 = 12345;
    let mut counts: HashMap<String, i32> = HashMap::new();
    for _ in 0..N {
        x = (x * 1103515245 + 12345) % 2147483648;
        let w = format!("w{}", x % 1000);
        *counts.entry(w).or_insert(0) += 1;
    }
    let mut total: i64 = 0;
    let mut best: i32 = 0;
    for v in counts.values() {
        total += *v as i64;
        if *v > best {
            best = *v;
        }
    }
    println!("{} {} {}", counts.len(), total, best);
}
