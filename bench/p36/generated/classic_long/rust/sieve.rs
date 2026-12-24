const N: usize = 30000000;

fn main() {
    let mut flags = vec![1i32; N];
    flags[0] = 0;
    flags[1] = 0;
    let mut p: usize = 2;
    while p * p < N {
        if flags[p] == 1 {
            let mut q = p * p;
            while q < N {
                flags[q] = 0;
                q += p;
            }
        }
        p += 1;
    }
    let mut count = 0;
    for i in 0..N {
        if flags[i] == 1 {
            count += 1;
        }
    }
    println!("{}", count);
}
