# ipaddress: IPv4/IPv6 addresses, networks, interfaces, properties, summarize/collapse
import ipaddress

v4 = ipaddress.IPv4Address("192.0.2.1")
print(v4, repr(v4), v4.version, v4.max_prefixlen, v4.__int__())
print(v4.reverse_pointer)
print(len(v4.packed), v4.packed[0], v4.packed[3])
print(v4 + 1, v4 - 1)
print(v4.is_private, v4.is_global, v4.is_multicast, v4.is_loopback, v4.is_link_local, v4.is_reserved, v4.is_unspecified)

# Python 3.14 exceptions & CGNAT
print(ipaddress.IPv4Address("192.0.0.9").is_private, ipaddress.IPv4Address("192.0.0.9").is_global)
print(ipaddress.IPv4Address("100.64.0.1").is_private, ipaddress.IPv4Address("100.64.0.1").is_global)
print(ipaddress.IPv4Address("127.0.0.1").is_loopback, ipaddress.IPv4Address("169.254.1.1").is_link_local)
print(ipaddress.IPv4Address("224.0.0.1").is_multicast, ipaddress.IPv4Address("240.0.0.1").is_reserved, ipaddress.IPv4Address("0.0.0.0").is_unspecified)
print(ipaddress.IPv4Address("8.8.8.8").is_private, ipaddress.IPv4Address("8.8.8.8").is_global)

# IPv6 compression (RFC 5952), exploded, scope, embedded v4
v6 = ipaddress.IPv6Address("2001:0db8:0000:0000:0000:ff00:0042:8329")
print(v6, v6.exploded, repr(v6))
print(ipaddress.IPv6Address("2001:db8:0:1:1:1:1:1").compressed)
print(ipaddress.IPv6Address("2001:0:0:1:0:0:0:1").compressed)
print(ipaddress.IPv6Address("::1").is_loopback, ipaddress.IPv6Address("::").is_unspecified)
sc = ipaddress.IPv6Address("fe80::1%eth0")
print(sc, sc.scope_id, sc.exploded, sc.is_link_local)
mp = ipaddress.IPv6Address("::ffff:192.0.2.1")
print(mp, mp.ipv4_mapped)
sf = ipaddress.IPv6Address("2002:c000:0201::1")
print(sf.sixtofour)
print(ipaddress.IPv6Address("3fff::1").is_private, ipaddress.IPv6Address("3fff::1").is_global)
print(ipaddress.IPv6Address("2001:4860:4860::8888").is_private, ipaddress.IPv6Address("2001:4860:4860::8888").is_global)
print(ipaddress.IPv6Address("2001:1::2").is_private, ipaddress.IPv6Address("2001:1::2").is_global)
print(ipaddress.IPv6Address("ff02::1").is_multicast, ipaddress.IPv6Address("fec0::1").is_site_local)
print(ipaddress.IPv6Address("2001:db8::1").reverse_pointer)

# Networks
n4 = ipaddress.IPv4Network("192.0.2.0/24")
print(n4, n4.with_netmask, n4.with_hostmask, n4.broadcast_address, n4.num_addresses)
print(ipaddress.IPv4Network("192.0.2.5/24", strict=False))
print(ipaddress.IPv4Network("192.0.2.0/255.255.255.0"))
print(ipaddress.IPv4Network("192.0.2.0/0.0.0.255"))
print(v4 in n4, ipaddress.IPv4Address("192.0.3.1") in n4)
s4 = ipaddress.IPv4Network("192.0.2.0/30")
print(s4.hosts())
print(s4.subnets(prefixlen_diff=1))
print(s4.supernet(prefixlen_diff=2))
print(ipaddress.IPv4Network("192.0.2.0/25").subnet_of(n4), n4.supernet_of(ipaddress.IPv4Network("192.0.2.0/25")))
print(n4.address_exclude(ipaddress.IPv4Network("192.0.2.0/26")))

n6 = ipaddress.IPv6Network("2001:db8::/32")
print(n6, n6.num_addresses, ipaddress.IPv6Address("2001:db8::42") in n6)
print(n6.subnets(prefixlen_diff=1))
print(n6.supernet(prefixlen_diff=1))

# Interfaces
i4 = ipaddress.IPv4Interface("192.0.2.5/24")
print(i4, i4.ip, i4.network, i4.with_netmask)
i6 = ipaddress.IPv6Interface("fe80::1%eth0/64")
print(i6, i6.ip, i6.network)

# summarize / collapse
print(ipaddress.summarize_address_range_v4(ipaddress.IPv4Address("192.0.2.0"), ipaddress.IPv4Address("192.0.2.130")))
print(ipaddress.collapse_addresses_v4([
    ipaddress.IPv4Network("192.0.2.0/25"),
    ipaddress.IPv4Network("192.0.2.128/25"),
    ipaddress.IPv4Network("192.0.2.10/32"),
]))

# Error checks
bad_v4: list[str] = ["", "01.2.3.4", "256.0.0.1", "1.2.3", "1.2.3.4.5", "1.2.3.a"]
e4 = 0
for b in bad_v4:
    try:
        ipaddress.IPv4Address(b)
        print("UNEXPECTED V4:", b)
    except ipaddress.AddressValueError:
        e4 += 1

bad_v6: list[str] = ["", "1::2::3", "2001:db8:::1", "2001:db8::gggg", "fe80::1%", "1:2:3:4:5:6:7"]
e6 = 0
for b in bad_v6:
    try:
        ipaddress.IPv6Address(b)
        print("UNEXPECTED V6:", b)
    except ipaddress.AddressValueError:
        e6 += 1

print("bad_v4:", e4 == len(bad_v4), "bad_v6:", e6 == len(bad_v6))
try:
    ipaddress.IPv4Network("192.0.2.1/24", strict=True)
    print("UNEXPECTED STRICT")
except ValueError:
    print("strict_ok")
print(ipaddress.IPv4Address("1.2.3.4") == ipaddress.IPv6Address("1::4"))

# --- expect ---
# 192.0.2.1 IPv4Address('192.0.2.1') 4 32 3221225985
# 1.2.0.192.in-addr.arpa
# 4 192 1
# 192.0.2.2 192.0.2.0
# True False False False False False False
# False True
# False False
# True True
# True True True
# False True
# 2001:db8::ff00:42:8329 2001:0db8:0000:0000:0000:ff00:0042:8329 IPv6Address('2001:db8::ff00:42:8329')
# 2001:db8:0:1:1:1:1:1
# 2001:0:0:1::1
# True True
# fe80::1%eth0 eth0 fe80:0000:0000:0000:0000:0000:0000:0001%eth0 True
# ::ffff:c000:201 192.0.2.1
# 192.0.2.1
# True False
# False True
# False True
# True True
# 1.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.8.b.d.0.1.0.0.2.ip6.arpa
# 192.0.2.0/24 192.0.2.0/255.255.255.0 192.0.2.0/0.0.0.255 192.0.2.255 256
# 192.0.2.0/24
# 192.0.2.0/24
# 192.0.2.0/24
# True False
# [IPv4Address('192.0.2.1'), IPv4Address('192.0.2.2')]
# [IPv4Network('192.0.2.0/31'), IPv4Network('192.0.2.2/31')]
# 192.0.2.0/28
# True True
# [IPv4Network('192.0.2.128/25'), IPv4Network('192.0.2.64/26')]
# 2001:db8::/32 79228162514264337593543950336 True
# [IPv6Network('2001:db8::/33'), IPv6Network('2001:db8:8000::/33')]
# 2001:db8::/31
# 192.0.2.5/24 192.0.2.5 192.0.2.0/24 192.0.2.5/255.255.255.0
# fe80::1%eth0/64 fe80::1%eth0 fe80::/64
# [IPv4Network('192.0.2.0/25'), IPv4Network('192.0.2.128/31'), IPv4Network('192.0.2.130/32')]
# [IPv4Network('192.0.2.0/24')]
# bad_v4: True bad_v6: True
# strict_ok
# False
