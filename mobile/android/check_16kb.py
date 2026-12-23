"""Google Play needs every 64-bit native library to load on phones with 16 KB memory pages. Look at the ones in a build.

    python mobile/android/check_16kb.py app-release.aab
"""
import struct
import sys
import zipfile

PAGE = 0x4000


def alignment(elf: bytes) -> int:
    """The smallest alignment of the parts of a 64-bit library that are loaded into memory."""
    if elf[:4] != b"\x7fELF" or elf[4] != 2:
        raise ValueError("not a 64-bit library")
    start, size, count = struct.unpack_from("<Q", elf, 32)[0], *struct.unpack_from("<HH", elf, 54)
    heads = [struct.unpack_from("<IIQQQQQQ", elf, start + i * size) for i in range(count)]
    return min(h[7] for h in heads if h[0] == 1)


def too_small(bundle: str) -> list[str]:
    with zipfile.ZipFile(bundle) as z:
        return [f"{n}: {alignment(z.read(n)):#x}" for n in z.namelist()
                if n.endswith(".so") and ("/arm64-v8a/" in n or "/x86_64/" in n) and alignment(z.read(n)) < PAGE]


if __name__ == "__main__":
    bad = too_small(sys.argv[1])
    print("16 KB pages: ok" if not bad else "Google Play would refuse these on 16 KB phones:\n" + "\n".join(bad))
    sys.exit(bool(bad))
