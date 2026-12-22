const N: i32 = 350;
const MAXITER: i32 = 50;

fn run(size: i32, maxiter: i32) -> i64 {
    let mut total: i64 = 0;
    for y in 0..size {
        let ci = 2.0 * (y as f64) / (size as f64) - 1.0;
        for x in 0..size {
            let cr = 2.0 * (x as f64) / (size as f64) - 1.5;
            let mut zr = 0.0;
            let mut zi = 0.0;
            let mut i = 0;
            while i < maxiter && zr * zr + zi * zi <= 4.0 {
                let t = zr * zr - zi * zi + cr;
                zi = 2.0 * zr * zi + ci;
                zr = t;
                i += 1;
            }
            total += i as i64;
        }
    }
    total
}

fn main() {
    println!("{}", run(N, MAXITER));
}

