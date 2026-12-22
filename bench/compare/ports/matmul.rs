const N: usize = 120;

fn make_matrix(n: usize) -> Vec<i64> {
    let mut out = vec![0i64; n * n];
    for i in 0..n * n {
        out[i] = ((i as i64) * 7 + 3) % 11;
    }
    out
}

fn main() {
    let a = make_matrix(N);
    let b = make_matrix(N);
    let mut c = vec![0i64; N * N];
    for i in 0..N {
        for k in 0..N {
            let aik = a[i * N + k];
            if aik != 0 {
                for j in 0..N {
                    c[i * N + j] += aik * b[k * N + j];
                }
            }
        }
    }
    let mut total: i64 = 0;
    for v in c {
        total += v;
    }
    println!("{}", total);
}

