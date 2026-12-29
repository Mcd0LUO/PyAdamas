import hashlib


def main() -> None:
    print(hashlib.sha256(b"").hexdigest())
    print(hashlib.sha256(b"abc").hexdigest())
    print(hashlib.sha256(b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq").hexdigest())
    print(hashlib.sha256(b"a" * 130).hexdigest())


main()
