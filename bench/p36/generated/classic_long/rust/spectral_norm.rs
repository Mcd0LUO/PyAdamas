const N: usize = 3000;

fn eval_a(i: usize, j: usize) -> f64 {
    1.0 / (((i + j) * (i + j + 1) / 2 + i + 1) as f64)
}

fn mul_ata(v: &[f64], out: &mut [f64], n: usize) {
    for i in 0..n {
        let mut total = 0.0;
        for j in 0..n {
            total += eval_a(i, j) * v[j];
        }
        out[i] = total;
    }
}

fn mul_a(u: &[f64], out: &mut [f64], n: usize) {
    for i in 0..n {
        let mut total = 0.0;
        for j in 0..n {
            total += eval_a(j, i) * u[j];
        }
        out[i] = total;
    }
}

fn main() {
    let u = vec![1.0f64; N];
    let mut v = vec![0.0f64; N];
    let mut tmp = vec![0.0f64; N];
    for _ in 0..10 {
        mul_ata(&u, &mut v, N);
        mul_a(&v, &mut tmp, N);
    }
    let mut v_bv = 0.0;
    let mut v_vv = 0.0;
    for i in 0..N {
        v_bv += u[i] * tmp[i];
        v_vv += tmp[i] * tmp[i];
    }
    println!("{}", ((v_bv / v_vv).sqrt() * 1000000.0) as i64);
}
