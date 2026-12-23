const N: usize = 2560000;
const FNV_OFFSET: u64 = 2166136261;
const FNV_PRIME: u64 = 16777619;

enum Shape {
    Empty,
    Rect(i64, i64),
    Square(i64),
}

impl Shape {
    fn area(&self) -> i64 {
        match self {
            Shape::Empty => 0,
            Shape::Rect(w, h) => w * h,
            Shape::Square(s) => s * s,
        }
    }
}

fn fnv_int(mut h: u64, value: i64) -> u64 {
    for b in format!("{}\n", value).as_bytes() {
        h ^= *b as u64;
        h = h.wrapping_mul(FNV_PRIME);
        h &= 0xffff_ffff;
    }
    h
}

fn main() {
    let mut shapes = Vec::with_capacity(100);
    for i in 0..100i64 {
        if i % 3 == 0 {
            shapes.push(Shape::Empty);
        } else if i % 3 == 1 {
            shapes.push(Shape::Rect(i, i + 1));
        } else {
            shapes.push(Shape::Square(i));
        }
    }

    let mut total = 0i64;
    let mut digest = FNV_OFFSET;
    for _ in 0..N {
        for shape in &shapes {
            let area = shape.area();
            total += area;
            digest = fnv_int(digest, area);
        }
    }

    println!("P36_OBJ");
    println!("N={}", N);
    println!("total={}", total);
    println!("area_hash={:08x}", digest);
    println!();
}
