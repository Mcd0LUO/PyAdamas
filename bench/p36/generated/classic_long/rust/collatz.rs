const N: i64 = 1700000;

fn steps(mut n: i64) -> i64 {
    let mut c: i64 = 0;
    while n != 1 {
        if n % 2 == 0 {
            n /= 2;
        } else {
            n = 3 * n + 1;
        }
        c += 1;
    }
    c
}

fn main() {
    let mut total: i64 = 0;
    let mut best: i64 = 0;
    let mut bestn: i64 = 1;
    let mut i: i64 = 1;
    while i < N {
        let s = steps(i);
        total += s;
        if s > best {
            best = s;
            bestn = i;
        }
        i += 1;
    }
    println!("{} {} {}", total, best, bestn);
}
