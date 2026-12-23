// runtime/win_shim/ws2_lazy.h —— 懒加载 ws2_32.dll。
// 运行期大量对象都会经由 builtins 表被链接进每个可执行文件；若直接引用
// Winsock 符号，PE 导入表会静态带上 WS2_32.dll（空程序启动成本 +2.4M cycles）。
// 这里只在首次真正用到网络/等待 socket 时 LoadLibraryW + GetProcAddress，
// 调用点通过 pa_wsa_* 薄封装进入函数表。
#pragma once

#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>

typedef struct PaWs2Api {
    int loaded;
    int failed;
    HMODULE hmod;

    int (WSAAPI *WSAStartup_fn)(WORD, LPWSADATA);
    int (WSAAPI *WSAGetLastError_fn)(void);
    SOCKET (WSAAPI *socket_fn)(int, int, int);
    int (WSAAPI *closesocket_fn)(SOCKET);
    int (WSAAPI *bind_fn)(SOCKET, const struct sockaddr*, int);
    int (WSAAPI *listen_fn)(SOCKET, int);
    SOCKET (WSAAPI *accept_fn)(SOCKET, struct sockaddr*, int*);
    int (WSAAPI *connect_fn)(SOCKET, const struct sockaddr*, int);
    int (WSAAPI *send_fn)(SOCKET, const char*, int, int);
    int (WSAAPI *recv_fn)(SOCKET, char*, int, int);
    int (WSAAPI *sendto_fn)(SOCKET, const char*, int, int, const struct sockaddr*, int);
    int (WSAAPI *recvfrom_fn)(SOCKET, char*, int, int, struct sockaddr*, int*);
    int (WSAAPI *setsockopt_fn)(SOCKET, int, int, const char*, int);
    int (WSAAPI *getsockopt_fn)(SOCKET, int, int, char*, int*);
    int (WSAAPI *ioctlsocket_fn)(SOCKET, long, u_long*);
    int (WSAAPI *shutdown_fn)(SOCKET, int);
    int (WSAAPI *getsockname_fn)(SOCKET, struct sockaddr*, int*);
    int (WSAAPI *getpeername_fn)(SOCKET, struct sockaddr*, int*);
    int (WSAAPI *gethostname_fn)(char*, int);
    int (WSAAPI *getaddrinfo_fn)(const char*, const char*, const struct addrinfo*,
                                 struct addrinfo**);
    void (WSAAPI *freeaddrinfo_fn)(struct addrinfo*);
    int (WSAAPI *inet_pton_fn)(int, const char*, void*);
    const char* (WSAAPI *inet_ntop_fn)(int, const void*, char*, size_t);
    u_short (WSAAPI *htons_fn)(u_short);
    u_short (WSAAPI *ntohs_fn)(u_short);
    u_long (WSAAPI *htonl_fn)(u_long);
    int (WSAAPI *WSAPoll_fn)(LPWSAPOLLFD, ULONG, INT);
} PaWs2Api;

extern PaWs2Api pa_ws2;
int pa_ws2_load_slow(void);

static inline int pa_ws2_ensure(void) {
    if (pa_ws2.loaded) return 1;
    return pa_ws2_load_slow();
}

static inline int pa_wsa_WSAStartup(WORD ver, LPWSADATA wd) {
    return pa_ws2_ensure() ? pa_ws2.WSAStartup_fn(ver, wd) : WSANOTINITIALISED;
}
static inline int pa_wsa_WSAGetLastError(void) {
    return pa_ws2_ensure() ? pa_ws2.WSAGetLastError_fn() : WSANOTINITIALISED;
}
static inline SOCKET pa_wsa_socket(int af, int type, int proto) {
    return pa_ws2_ensure() ? pa_ws2.socket_fn(af, type, proto) : INVALID_SOCKET;
}
static inline int pa_wsa_closesocket(SOCKET s) {
    return pa_ws2_ensure() ? pa_ws2.closesocket_fn(s) : SOCKET_ERROR;
}
static inline int pa_wsa_bind(SOCKET s, const struct sockaddr* a, int n) {
    return pa_ws2_ensure() ? pa_ws2.bind_fn(s, a, n) : SOCKET_ERROR;
}
static inline int pa_wsa_listen(SOCKET s, int backlog) {
    return pa_ws2_ensure() ? pa_ws2.listen_fn(s, backlog) : SOCKET_ERROR;
}
static inline SOCKET pa_wsa_accept(SOCKET s, struct sockaddr* a, int* n) {
    return pa_ws2_ensure() ? pa_ws2.accept_fn(s, a, n) : INVALID_SOCKET;
}
static inline int pa_wsa_connect(SOCKET s, const struct sockaddr* a, int n) {
    return pa_ws2_ensure() ? pa_ws2.connect_fn(s, a, n) : SOCKET_ERROR;
}
static inline int pa_wsa_send(SOCKET s, const char* b, int n, int f) {
    return pa_ws2_ensure() ? pa_ws2.send_fn(s, b, n, f) : SOCKET_ERROR;
}
static inline int pa_wsa_recv(SOCKET s, char* b, int n, int f) {
    return pa_ws2_ensure() ? pa_ws2.recv_fn(s, b, n, f) : SOCKET_ERROR;
}
static inline int pa_wsa_sendto(SOCKET s, const char* b, int n, int f,
                                const struct sockaddr* a, int al) {
    return pa_ws2_ensure() ? pa_ws2.sendto_fn(s, b, n, f, a, al) : SOCKET_ERROR;
}
static inline int pa_wsa_recvfrom(SOCKET s, char* b, int n, int f, struct sockaddr* a, int* al) {
    return pa_ws2_ensure() ? pa_ws2.recvfrom_fn(s, b, n, f, a, al) : SOCKET_ERROR;
}
static inline int pa_wsa_setsockopt(SOCKET s, int lv, int opt, const char* v, int n) {
    return pa_ws2_ensure() ? pa_ws2.setsockopt_fn(s, lv, opt, v, n) : SOCKET_ERROR;
}
static inline int pa_wsa_getsockopt(SOCKET s, int lv, int opt, char* v, int* n) {
    return pa_ws2_ensure() ? pa_ws2.getsockopt_fn(s, lv, opt, v, n) : SOCKET_ERROR;
}
static inline int pa_wsa_ioctlsocket(SOCKET s, long cmd, u_long* argp) {
    return pa_ws2_ensure() ? pa_ws2.ioctlsocket_fn(s, cmd, argp) : SOCKET_ERROR;
}
static inline int pa_wsa_shutdown(SOCKET s, int how) {
    return pa_ws2_ensure() ? pa_ws2.shutdown_fn(s, how) : SOCKET_ERROR;
}
static inline int pa_wsa_getsockname(SOCKET s, struct sockaddr* a, int* n) {
    return pa_ws2_ensure() ? pa_ws2.getsockname_fn(s, a, n) : SOCKET_ERROR;
}
static inline int pa_wsa_getpeername(SOCKET s, struct sockaddr* a, int* n) {
    return pa_ws2_ensure() ? pa_ws2.getpeername_fn(s, a, n) : SOCKET_ERROR;
}
static inline int pa_wsa_gethostname(char* b, int n) {
    return pa_ws2_ensure() ? pa_ws2.gethostname_fn(b, n) : SOCKET_ERROR;
}
static inline int pa_wsa_getaddrinfo(const char* node, const char* svc,
                                     const struct addrinfo* hints, struct addrinfo** res) {
    return pa_ws2_ensure() ? pa_ws2.getaddrinfo_fn(node, svc, hints, res) : WSAHOST_NOT_FOUND;
}
static inline void pa_wsa_freeaddrinfo(struct addrinfo* res) {
    if (pa_ws2_ensure()) pa_ws2.freeaddrinfo_fn(res);
}
static inline int pa_wsa_inet_pton(int af, const char* src, void* dst) {
    return pa_ws2_ensure() ? pa_ws2.inet_pton_fn(af, src, dst) : 0;
}
static inline const char* pa_wsa_inet_ntop(int af, const void* src, char* dst, size_t sz) {
    return pa_ws2_ensure() ? pa_ws2.inet_ntop_fn(af, src, dst, sz) : NULL;
}
static inline u_short pa_wsa_htons(u_short v) { return pa_ws2_ensure() ? pa_ws2.htons_fn(v) : 0; }
static inline u_short pa_wsa_ntohs(u_short v) { return pa_ws2_ensure() ? pa_ws2.ntohs_fn(v) : 0; }
static inline u_long pa_wsa_htonl(u_long v) { return pa_ws2_ensure() ? pa_ws2.htonl_fn(v) : 0; }
static inline int pa_wsa_WSAPoll(LPWSAPOLLFD fds, ULONG n, INT tmo) {
    return pa_ws2_ensure() ? pa_ws2.WSAPoll_fn(fds, n, tmo) : SOCKET_ERROR;
}