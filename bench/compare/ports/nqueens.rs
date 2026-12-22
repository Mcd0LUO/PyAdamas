const N: usize = 12;

fn place(row: usize, n: usize, cols: &mut [i32], d1: &mut [i32], d2: &mut [i32]) -> i64 {
    if row == n {
        return 1;
    }
    let mut total: i64 = 0;
    for c in 0..n {
        if cols[c] == 0 && d1[row + c] == 0 && d2[row + n - c] == 0 {
            cols[c] = 1;
            d1[row + c] = 1;
            d2[row + n - c] = 1;
            total += place(row + 1, n, cols, d1, d2);
            cols[c] = 0;
            d1[row + c] = 0;
            d2[row + n - c] = 0;
        }
    }
    total
}

fn main() {
    let mut cols = vec![0i32; N];
    let mut d1 = vec![0i32; 2 * N];
    let mut d2 = vec![0i32; 2 * N];
    println!("{}", place(0, N, &mut cols, &mut d1, &mut d2));
}

