// Win64 无 iconv。只支持 UTF-8 到自身的校验与复制，保留分块、errors 处理。
#pragma once
#include <errno.h>
#include <string.h>

typedef int iconv_t;

static inline iconv_t iconv_open(const char* to, const char* from) {
    /* 调用方也会传去掉分隔符并大写的名字。 */
    return (!strcmp(to, "UTF-8") || !strcmp(to, "UTF8")) &&
           (!strcmp(from, "UTF-8") || !strcmp(from, "UTF8")) ? 1 : -1;
}

static inline void iconv_close(iconv_t cd) { (void)cd; }

static inline size_t iconv(iconv_t cd, char** in, size_t* left, char** out, size_t* space) {
    (void)cd;
    if (!in || !*in) return 0; /* UTF-8 无移位状态 */
    const unsigned char* p = (const unsigned char*)*in;
    size_t n = 0;
    int err = 0;
    while (n < *left) {
        unsigned char b = p[n];
        if (b >= 0x80 && (b < 0xc2 || b > 0xf4)) { err = EILSEQ; break; }
        size_t len = b < 0x80 ? 1 : b < 0xe0 ? 2 : b < 0xf0 ? 3 : 4;
        for (size_t i = 1; i < len; ++i) {
            if (n + i == *left) { err = EINVAL; break; }
            unsigned char c = p[n+i];
            /* 拒绝超长编码、UTF-16 代理项、超出 U+10FFFF 的码点。 */
            if ((c & 0xc0) != 0x80 || (i == 1 &&
                ((b == 0xe0 && c < 0xa0) || (b == 0xed && c >= 0xa0) ||
                 (b == 0xf0 && c < 0x90) || (b == 0xf4 && c >= 0x90)))) {
                err = EILSEQ;
                break;
            }
        }
        if (err) break;
        if (n + len > *space) { err = E2BIG; break; }
        n += len;
    }
    memcpy(*out, *in, n);
    *out += n;
    *space -= n;
    *in += n;
    *left -= n;
    if (!err) return 0;
    errno = err;
    return (size_t)-1;
}
