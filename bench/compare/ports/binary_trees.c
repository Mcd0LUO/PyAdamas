#include <stdio.h>
#include <stdlib.h>

static const int N = 12;

struct Node {
    struct Node *left;
    struct Node *right;
};

static struct Node *make_tree(int depth) {
    if (depth == 0) return NULL;
    struct Node *node = malloc(sizeof *node);
    if (!node) return NULL;
    node->left = make_tree(depth - 1);
    node->right = make_tree(depth - 1);
    return node;
}

static long long check(const struct Node *node) {
    if (!node) return 1;
    return 1 + check(node->left) + check(node->right);
}

int main(void) {
    printf("%lld\n", check(make_tree(N)));
    return 0;
}

