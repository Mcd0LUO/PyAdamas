/* 0.564: array-typed extern variables -- declared with the C/Python-identical T[N] form. */
#include <stdint.h>
int vals3[3] = {10, 20, 30};
int64_t vals64[3] = {100, 200, 300};
char* names[2] = {"aa", "bb"};

int* vals_addr(void) { return vals3; }
