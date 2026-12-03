"""QR code encoder (ISO/IEC 18004): byte mode, error correction level M, versions 1-6.
Enough for a link of up to 100 bytes, which is what a notice needs. Standard library only.
Structure follows Project Nayuki's reference QR generator (MIT)."""

MAX_BYTES = 100
ECC_PER_BLOCK = (None, 10, 16, 26, 18, 24, 16)  # level M, by version
NUM_BLOCKS = (None, 1, 1, 1, 2, 2, 4)
FORMAT_ECL_M = 0  # format-bit value of level M


def _gf_mul(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def rs_remainder(data, degree):
    """Reed-Solomon error correction codewords for data."""
    divisor = _rs_divisor(degree)
    result = [0] * degree
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


def _raw_codewords(ver):
    modules = (16 * ver + 128) * ver + 64
    if ver >= 2:
        n = ver // 7 + 2
        modules -= (25 * n - 10) * n - 55
    return modules // 8


def _data_capacity(ver):
    return _raw_codewords(ver) - ECC_PER_BLOCK[ver] * NUM_BLOCKS[ver]


def format_bits(mask):
    data = (FORMAT_ECL_M << 3) | mask
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return ((data << 10) | rem) ^ 0x5412


def _alignment_positions(ver, size):
    if ver == 1:
        return []
    n = ver // 7 + 2
    step = (ver * 8 + n * 3 + 5) // (n * 4 - 4) * 2
    return list(reversed([size - 7 - i * step for i in range(n - 1)] + [6]))


MASKS = (
    lambda x, y: (x + y) % 2 == 0,
    lambda x, y: y % 2 == 0,
    lambda x, y: x % 3 == 0,
    lambda x, y: (x + y) % 3 == 0,
    lambda x, y: (x // 3 + y // 2) % 2 == 0,
    lambda x, y: x * y % 2 + x * y % 3 == 0,
    lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
)


def _codewords(payload, ver):
    """Header + data + padding, then error correction, interleaved by block."""
    bits = [0, 1, 0, 0] + [(len(payload) >> i) & 1 for i in range(7, -1, -1)]  # byte mode, 8-bit count (v1-9)
    for b in payload:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    cap = _data_capacity(ver) * 8
    bits += [0] * min(4, cap - len(bits))
    bits += [0] * (-len(bits) % 8)
    data = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = 0xEC
    while len(data) < cap // 8:
        data.append(pad)
        pad ^= 0xEC ^ 0x11

    nblocks, ecclen, raw = NUM_BLOCKS[ver], ECC_PER_BLOCK[ver], _raw_codewords(ver)
    nshort = nblocks - raw % nblocks
    shortlen = raw // nblocks
    blocks, k = [], 0
    for i in range(nblocks):
        dat = data[k:k + shortlen - ecclen + (0 if i < nshort else 1)]
        k += len(dat)
        ecc = rs_remainder(dat, ecclen)
        if i < nshort:
            dat = dat + [0]
        blocks.append(dat + ecc)
    out = []
    for i in range(len(blocks[0])):
        for j, blk in enumerate(blocks):
            if i != shortlen - ecclen or j >= nshort:
                out.append(blk[i])
    return out


def _penalty(m):
    size = len(m)
    score = 0
    lines = [row for row in m] + [[m[y][x] for y in range(size)] for x in range(size)]
    for line in lines:  # runs of 5+ and finder-like patterns
        run, prev = 0, None
        for v in line:
            if v == prev:
                run += 1
            else:
                if run >= 5:
                    score += run - 2
                run, prev = 1, v
        if run >= 5:
            score += run - 2
        s = "".join("1" if v else "0" for v in line)
        score += 40 * (s.count("10111010000") + s.count("00001011101"))
    for y in range(size - 1):  # 2x2 blocks
        for x in range(size - 1):
            if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                score += 3
    dark = sum(sum(row) for row in m)
    score += 10 * (abs(dark * 20 - size * size * 10) // (size * size))
    return score


def encode(text):
    """Module matrix (list of rows of bools, True = dark) for text. ValueError if it is too long."""
    payload = text.encode("utf-8")
    ver = next((v for v in range(1, 7) if 12 + len(payload) * 8 <= _data_capacity(v) * 8), None)
    if ver is None or len(payload) > MAX_BYTES:
        raise ValueError(f"Link too long for a QR code (max {MAX_BYTES} characters). Use a shorter link.")
    size = ver * 4 + 17
    m = [[False] * size for _ in range(size)]
    fn = [[False] * size for _ in range(size)]

    def put(x, y, dark):
        m[y][x] = dark
        fn[y][x] = True

    for i in range(size):  # timing patterns
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):  # finders with separators
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                x, y = cx + dx, cy + dy
                if 0 <= x < size and 0 <= y < size:
                    put(x, y, max(abs(dx), abs(dy)) not in (2, 4))
    pos = _alignment_positions(ver, size)
    last = len(pos) - 1
    for i, ax in enumerate(pos):
        for j, ay in enumerate(pos):
            if (i, j) in ((0, 0), (0, last), (last, 0)):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    put(ax + dx, ay + dy, max(abs(dx), abs(dy)) != 1)

    def draw_format(mat, mask):
        bits = format_bits(mask)
        cells = [(8, i) for i in range(6)] + [(8, 7), (8, 8), (7, 8)] + [(14 - i, 8) for i in range(9, 15)]
        cells2 = [(size - 1 - i, 8) for i in range(8)] + [(8, size - 15 + i) for i in range(8, 15)]
        for i, (x, y) in enumerate(cells):
            mat[y][x] = (bits >> i) & 1 == 1
            fn[y][x] = True
        for i, (x, y) in enumerate(cells2):
            mat[y][x] = (bits >> i) & 1 == 1
            fn[y][x] = True
        mat[size - 8][8] = fn[size - 8][8] = True  # always-dark module

    draw_format(m, 0)  # reserve the format areas before placing data

    data = _codewords(payload, ver)
    i, right = 0, size - 1
    while right >= 1:  # zig-zag placement, two columns at a time
        if right == 6:
            right = 5
        for vert in range(size):
            for j in range(2):
                x = right - j
                y = size - 1 - vert if ((right + 1) & 2) == 0 else vert
                if not fn[y][x] and i < len(data) * 8:
                    m[y][x] = (data[i >> 3] >> (7 - (i & 7))) & 1 == 1
                    i += 1
        right -= 2

    best = None
    for mask, rule in enumerate(MASKS):
        cand = [[m[y][x] != (rule(x, y) and not fn[y][x]) for x in range(size)] for y in range(size)]
        draw_format(cand, mask)
        score = _penalty(cand)
        if best is None or score < best[0]:
            best = (score, cand)
    return best[1]


def svg(text):
    """SVG image of the QR code for text, with the 4-module white margin scanners need."""
    m = encode(text)
    n = len(m) + 8
    rects = []
    for y, row in enumerate(m):
        x = 0
        while x < len(row):
            if row[x]:
                start = x
                while x < len(row) and row[x]:
                    x += 1
                rects.append(f"M{start + 4} {y + 4}h{x - start}v1h-{x - start}z")
            else:
                x += 1
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" shape-rendering="crispEdges">'
            f'<rect width="{n}" height="{n}" fill="#fff"/><path d="{"".join(rects)}" fill="#000"/></svg>')
