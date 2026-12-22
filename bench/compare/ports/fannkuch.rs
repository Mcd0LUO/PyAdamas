const N: usize = 8;

fn fannkuch(n: usize) -> (i32, i32) {
    let mut perm: Vec<i32> = vec![0i32; n];
    let mut count: Vec<i32> = vec![0i32; n];
    for i in 0..n {
        perm[i] = i as i32;
    }
    let mut temp: Vec<i32> = vec![0i32; n];
    let mut max_flips: i32 = 0;
    let mut checksum: i32 = 0;
    let mut perm_count: i32 = 0;
    loop {
        let k = perm[0];
        if k != 0 {
            for i in 0..n {
                temp[i] = perm[i];
            }
            let mut flips: i32 = 0;
            while temp[0] != 0 {
                let mut m = temp[0] as usize;
                let mut i: usize = 0;
                while i < m {
                    let t = temp[i];
                    temp[i] = temp[m];
                    temp[m] = t;
                    i += 1;
                    m -= 1;
                }
                flips += 1;
            }
            if flips > max_flips {
                max_flips = flips;
            }
            if perm_count % 2 == 0 {
                checksum += flips;
            } else {
                checksum -= flips;
            }
        }
        perm_count += 1;
        let mut i: usize = 1;
        loop {
            if i >= n {
                return (checksum, max_flips);
            }
            if count[i] < i as i32 {
                break;
            }
            count[i] = 0;
            i += 1;
        }
        let first = perm[0];
        let mut j: usize = 0;
        while j < i {
            perm[j] = perm[j + 1];
            j += 1;
        }
        perm[i] = first;
        count[i] += 1;
    }
}

fn main() {
    let (c, m) = fannkuch(N);
    println!("{}", c);
    println!("{}", m);
}

