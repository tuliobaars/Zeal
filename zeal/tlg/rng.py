# SPDX-License-Identifier: MIT
"""R's random numbers: set.seed() and sample(), bit for bit.

Some templates simulate a column (``set.seed(1); sample(c(...), n(), replace
= TRUE)``); with R's generator (Mersenne-Twister, R's seeding scramble) and
R's sampling (rejection sampling, R >= 3.6.0) the Python run draws the same
values as R does.
"""
from __future__ import annotations

import math

N, M = 624, 397
MATRIX_A, UPPER, LOWER = 0x9908B0DF, 0x80000000, 0x7FFFFFFF
I2_32M1 = 2.328306437080797e-10


class RRandom:
    def __init__(self, seed: int | None = None):
        self.mt = [0] * N
        self.mti = N + 1
        if seed is not None:
            self.set_seed(seed)
        else:
            self.set_seed(42)

    def set_seed(self, seed: int):
        s = seed & 0xFFFFFFFF
        for _ in range(50):
            s = (69069 * s + 1) & 0xFFFFFFFF
        seeds = []
        for _ in range(N + 1):
            s = (69069 * s + 1) & 0xFFFFFFFF
            seeds.append(s)
        # FixupSeeds: dummy[0] = mti = N
        self.mti = N
        self.mt = seeds[1:]

    def _genrand(self) -> float:
        mt = self.mt
        if self.mti >= N:
            for kk in range(N - M):
                y = (mt[kk] & UPPER) | (mt[kk + 1] & LOWER)
                mt[kk] = mt[kk + M] ^ (y >> 1) ^ (MATRIX_A if y & 1 else 0)
            for kk in range(N - M, N - 1):
                y = (mt[kk] & UPPER) | (mt[kk + 1] & LOWER)
                mt[kk] = mt[kk + (M - N)] ^ (y >> 1) ^ (MATRIX_A if y & 1 else 0)
            y = (mt[N - 1] & UPPER) | (mt[0] & LOWER)
            mt[N - 1] = mt[M - 1] ^ (y >> 1) ^ (MATRIX_A if y & 1 else 0)
            self.mti = 0
        y = mt[self.mti]
        self.mti += 1
        y ^= y >> 11
        y ^= (y << 7) & 0x9D2C5680
        y ^= (y << 15) & 0xEFC60000
        y ^= y >> 18
        return (y & 0xFFFFFFFF) * 2.3283064365386963e-10

    def unif_rand(self) -> float:
        x = self._genrand()
        if x <= 0.0:
            return 0.5 * I2_32M1
        if 1.0 - x <= 0.0:
            return 1.0 - 0.5 * I2_32M1
        return x

    def _rbits(self, bits: int) -> int:
        v = 0
        n = 0
        while n <= bits:
            v1 = int(math.floor(self.unif_rand() * 65536))
            v = 65536 * v + v1
            n += 16
        return v & ((1 << bits) - 1)

    def unif_index(self, dn: float) -> int:
        if dn <= 0:
            return 0
        bits = int(math.ceil(math.log2(dn)))
        while True:
            dv = self._rbits(bits)
            if dn > dv:
                return dv

    def sample(self, n: int, size: int, replace: bool = False) -> list[int]:
        """sample.int(n, size, replace): 1-based indices."""
        if replace or size < 2:
            return [self.unif_index(n) + 1 for _ in range(size)]
        if size > n:
            raise ValueError("cannot take a sample larger than the population when 'replace = FALSE'")
        x = list(range(n))
        out = []
        nn = n
        for _ in range(size):
            j = self.unif_index(nn)
            out.append(x[j] + 1)
            nn -= 1
            x[j] = x[nn]
        return out

    def runif(self, n: int, lo=0.0, hi=1.0) -> list[float]:
        return [lo + (hi - lo) * self.unif_rand() for _ in range(n)]
