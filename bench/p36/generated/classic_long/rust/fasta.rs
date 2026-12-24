const N: i32 = 40000000;

fn build(n: i32) -> String {
    let mut seed: i64 = 42;
    let mut s = String::new();
    let mut total: i32 = 0;
    while total < n {
        seed = (seed * 1103515245 + 12345) % 2147483648;
        match seed % 4 {
            0 => s.push_str("ACGT"),
            1 => s.push_str("AAAA"),
            2 => s.push_str("CCCC"),
            _ => s.push_str("GGGG"),
        }
        total += 4;
    }
    s
}

fn main() {
    let s = build(N);
    let bytes = s.as_bytes();
    let mut h: i64 = 0;
    for i in 0..N {
        h = (h * 31 + bytes[i as usize] as i64) % 1000000007;
    }
    println!("{}", N);
    println!("{}", h);
}
