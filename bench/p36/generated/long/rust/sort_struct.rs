const N: usize = 15600;
const FNV_OFFSET: u64 = 2166136261;
const FNV_PRIME: u64 = 16777619;
const LCG_MOD: i64 = 1 << 31;

#[derive(Clone, Copy)]
struct Record {
    a: i64,
    b: i64,
    c: i64,
}

fn fnv_text(mut h: u64, text: &str) -> u64 {
    for b in text.as_bytes() {
        h ^= *b as u64;
        h = h.wrapping_mul(FNV_PRIME);
        h &= 0xffff_ffff;
    }
    h
}

fn make_records(seed: i64) -> Vec<Record> {
    let mut out = Vec::with_capacity(500);
    let mut x = seed;
    for _ in 0..500 {
        x = (x * 1103515245 + 12345) % LCG_MOD;
        let a = x % 1000;
        x = (x * 1103515245 + 12345) % LCG_MOD;
        let b = x % 1000;
        out.push(Record { a, b, c: a + b });
    }
    out
}

fn main() {
    let mut total = 0i64;
    let mut digest = FNV_OFFSET;
    let mut last = Vec::new();

    for seed in 0..N as i64 {
        let mut records = make_records(seed);
        records.sort_by(|x, y| {
            x.a.cmp(&y.a).then(x.b.cmp(&y.b)).then(x.c.cmp(&y.c))
        });
        last = records.clone();

        for r in &records {
            total += r.c;
            digest = fnv_text(
                digest,
                &format!("{},{},{}\n", r.a, r.b, r.c),
            );
        }
    }

    println!("P36_SORT");
    println!("N={}", N);
    println!("sum={}", total);
    println!("record_hash={:08x}", digest);
    println!("last_count={}", last.len());
    for r in &last {
        println!("{},{},{}", r.a, r.b, r.c);
    }
    println!();
}
