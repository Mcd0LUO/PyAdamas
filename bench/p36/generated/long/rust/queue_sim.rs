const N: usize = 104000;
const STEPS: usize = 200;
const FNV_OFFSET: u64 = 2166136261;
const FNV_PRIME: u64 = 16777619;

#[derive(Clone, Copy)]
struct Item {
    arrival: i64,
    delay: i64,
}

fn fnv_int(mut h: u64, value: i64) -> u64 {
    for b in format!("{}\n", value).as_bytes() {
        h ^= *b as u64;
        h = h.wrapping_mul(FNV_PRIME);
        h &= 0xffff_ffff;
    }
    h
}

fn simulate() -> (i64, u64, usize, u64) {
    let mut pending: Vec<Item> = Vec::with_capacity(64);
    let mut done = 0i64;
    let mut dequeued_hash = FNV_OFFSET;

    for t in 0..STEPS as i64 {
        if t % 3 == 0 {
            pending.push(Item {
                arrival: t,
                delay: 3 + t % 4,
            });
        }

        let mut head = 0;
        while head < pending.len() {
            let item = pending[head];
            if item.arrival + item.delay <= t {
                done += 1;
                dequeued_hash = fnv_int(dequeued_hash, item.arrival);
                head += 1;
            } else {
                break;
            }
        }

        if head > 0 {
            pending = pending[head..].to_vec();
        }
    }

    let mut final_hash = FNV_OFFSET;
    for item in &pending {
        final_hash = fnv_int(final_hash, item.arrival);
    }
    (done, dequeued_hash, pending.len(), final_hash)
}

fn main() {
    let mut done_total = 0i64;
    let mut final_count_total = 0usize;
    let mut dequeued_hash = FNV_OFFSET;
    let mut final_hash = FNV_OFFSET;

    for _ in 0..N {
        let (done, dh, count, fh) = simulate();
        done_total += done;
        final_count_total += count;
        dequeued_hash = dh;
        final_hash = fh;
    }

    println!("P36_QUEUE");
    println!("N={}", N);
    println!("done={}", done_total);
    println!("dequeued_hash={:08x}", dequeued_hash);
    println!("final_count={}", final_count_total);
    println!("final_hash={:08x}", final_hash);
    println!();
}
