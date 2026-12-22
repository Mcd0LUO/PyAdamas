const N: i32 = 12;

struct Node {
    left: Option<Box<Node>>,
    right: Option<Box<Node>>,
}

fn make(depth: i32) -> Option<Box<Node>> {
    if depth == 0 {
        return None;
    }
    Some(Box::new(Node {
        left: make(depth - 1),
        right: make(depth - 1),
    }))
}

fn check(node: &Option<Box<Node>>) -> i64 {
    match node {
        None => 1,
        Some(n) => 1 + check(&n.left) + check(&n.right),
    }
}

fn main() {
    let root = make(N);
    println!("{}", check(&root));
}

