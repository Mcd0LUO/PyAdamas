/* gzip_glue.c -- C glue for raw deflate/inflate (used by stdlib/gzip.py).
 *
 * z_stream stays entirely on the C side: Python passes bytes buffers and
 * list[int] out parameters only, which avoids replicating the z_stream
 * pointer/callback field ABI in .cpya. The file is compiled at link time by the
 * toolchain (the cimport link "gzip_glue.c" directive) together with -lz.
 *
 * Both entries work on raw deflate (windowBits = -MAX_WBITS): the gzip header
 * and trailer are assembled/validated on the Python side following the CPython
 * gzip module, so every byte stays under control.
 */
#include <zlib.h>
#include <stdint.h>
#include <string.h>

/* Input chunk cap: uInt is 32-bit, keep half a margin. */
#define PA_CHUNK 0x7FFFFFFF

/* Raw deflate. Returns the number of bytes written on success; -1 when dst is too
 * small (the caller grows the buffer and restarts compression from scratch); any
 * other negative value is a zlib error code. level 0..9. */
int64_t pa_gzip_deflate_raw(const void* src, int64_t src_len,
                            void* dst, int64_t dst_cap,
                            int64_t level, int64_t* out_len) {
    z_stream s;
    memset(&s, 0, sizeof s);
    int ret = deflateInit2(&s, (int)level, Z_DEFLATED, -MAX_WBITS, 8,
                           Z_DEFAULT_STRATEGY);
    if (ret != Z_OK) return ret;
    const unsigned char* p = (const unsigned char*)src;
    int64_t remain = src_len;
    int64_t produced = 0;
    for (;;) {
        uInt chunk = remain > PA_CHUNK ? PA_CHUNK : (uInt)remain;
        s.next_in = (Bytef*)p;
        s.avail_in = chunk;
        s.next_out = (Bytef*)dst + produced;
        s.avail_out = (uInt)(dst_cap - produced);
        int flush = (remain - chunk == 0) ? Z_FINISH : Z_NO_FLUSH;
        ret = deflate(&s, flush);
        produced = (int64_t)s.total_out;
        if (ret == Z_STREAM_END) {
            *out_len = produced;
            deflateEnd(&s);
            return produced;
        }
        if (ret != Z_OK) {
            /* Z_BUF_ERROR with a full output buffer: not enough room, let the
             * caller grow it. */
            *out_len = produced;
            deflateEnd(&s);
            if (ret == Z_BUF_ERROR && s.avail_out == 0) return -1;
            return ret;
        }
        if (s.avail_out == 0 && remain - chunk > 0) {
            *out_len = produced;
            deflateEnd(&s);
            return -1;
        }
        p += chunk;
        remain -= chunk;
        if (remain == 0 && flush == Z_FINISH) {
            /* Output is exactly full and the stream cannot finish: grow, retry. */
            *out_len = produced;
            deflateEnd(&s);
            return -1;
        }
    }
}

/* Raw inflate. Returns Z_STREAM_END(1) = fully decoded; Z_OK(0) or
 * Z_BUF_ERROR(-5) with out_len == dst_cap = output buffer too small (the caller
 * grows it); any other negative value = error (truncated/corrupt). out_len
 * receives the bytes written and in_used the input bytes consumed (multi-member
 * gzip uses it to locate the next member). */
int64_t pa_gzip_inflate_raw(const void* src, int64_t src_len,
                            void* dst, int64_t dst_cap,
                            int64_t* out_len, int64_t* in_used) {
    z_stream s;
    memset(&s, 0, sizeof s);
    int ret = inflateInit2(&s, -MAX_WBITS);
    if (ret != Z_OK) return ret;
    const unsigned char* p = (const unsigned char*)src;
    int64_t remain = src_len;
    for (;;) {
        uInt chunk = remain > PA_CHUNK ? PA_CHUNK : (uInt)remain;
        s.next_in = (Bytef*)p;
        s.avail_in = chunk;
        s.next_out = (Bytef*)dst + s.total_out;
        s.avail_out = (uInt)(dst_cap - (int64_t)s.total_out);
        int flush = (remain - chunk == 0) ? Z_FINISH : Z_NO_FLUSH;
        ret = inflate(&s, flush);
        *out_len = (int64_t)s.total_out;
        *in_used = (int64_t)s.total_in;
        if (ret == Z_STREAM_END || ret == Z_OK) {
            inflateEnd(&s);
            return ret;
        }
        if (ret == Z_BUF_ERROR) {
            inflateEnd(&s);
            /* Output full -> grow signal; otherwise it is a real error
             * (truncated input). */
            return *out_len == dst_cap ? Z_OK : ret;
        }
        inflateEnd(&s);
        return ret;
    }
}

/* zlib-format (windowBits=MAX_WBITS) inflate: used by zlib.decompress.
   Return convention is the same as pa_gzip_inflate_raw: 1 done / 0 output full /
   negative error. A truncated stream returns Z_BUF_ERROR(-5), matching CPython's
   -5 message. */
int64_t pa_zlib_inflate(const void* src, int64_t src_len,
                        void* dst, int64_t dst_cap,
                        int64_t* out_len, int64_t* in_used) {
    z_stream s;
    memset(&s, 0, sizeof s);
    int ret = inflateInit2(&s, MAX_WBITS);
    if (ret != Z_OK) return ret;
    const unsigned char* p = (const unsigned char*)src;
    int64_t remain = src_len;
    for (;;) {
        uInt chunk = remain > PA_CHUNK ? PA_CHUNK : (uInt)remain;
        s.next_in = (Bytef*)p;
        s.avail_in = chunk;
        s.next_out = (Bytef*)dst + s.total_out;
        s.avail_out = (uInt)(dst_cap - (int64_t)s.total_out);
        int flush = (remain - chunk == 0) ? Z_FINISH : Z_NO_FLUSH;
        ret = inflate(&s, flush);
        *out_len = (int64_t)s.total_out;
        *in_used = (int64_t)s.total_in;
        if (ret == Z_STREAM_END || ret == Z_OK) {
            inflateEnd(&s);
            return ret;
        }
        if (ret == Z_BUF_ERROR) {
            inflateEnd(&s);
            return *out_len == dst_cap ? Z_OK : ret;
        }
        inflateEnd(&s);
        return ret;
    }
}
