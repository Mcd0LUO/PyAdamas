/* cfloat32.c -- C float (single precision) marshaling test helper symbols
 *
 * Before 0.304 cdecl skipped functions with C float arguments/returns entirely; now it generates
 * the float32 kind and the call boundary converts double<->float (cvtsd2ss/cvtss2sd).
 * C float struct fields are likewise handled as float32 (4 bytes/4-aligned).
 */
float f32_mul(float a, float b) { return a * b; }
float f32_of_int(int n) { return (float)n * 0.5f; }
double f32_roundtrip(double x) { float f = (float)x; return (double)f; }
float f32_global = 2.5f;
static float f32_arr[3] = {1.25f, 2.5f, 3.75f};
float* f32_arr_ptr(void) { return f32_arr; }

struct fpair {
    float x;
    float y;
};

/* 8 bytes, one SSE chunk: by-value return and argument both go through xmm. */
struct fpair fpair_make(float x, float y) {
    struct fpair p;
    p.x = x;
    p.y = y;
    return p;
}
float fpair_add(struct fpair p) { return p.x + p.y; }
static struct fpair fpair_g = {7.25f, 0.5f};
struct fpair* fpair_ptr(void) { return &fpair_g; }
float fpair_ptr_add(struct fpair* p) { return p->x + p->y; }
