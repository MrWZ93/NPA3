"""变压后电容瞬变的长度（第 1 期设计文档 7.6）。"""
import numpy as np
import pytest

from core.analysis import settle

RATE = 50_000.0


def segment(n=1_500_000, level=20.0, sigma=1.4, sign=1.0, fast=(100.0, 2.0), slow=(15.0, 15.0), seed=1,
            saturate=10_500.0):
    """A voltage segment starting at the step: saturation, two exponentials, then noise around `level`."""
    rng = np.random.default_rng(seed)
    t_ms = np.arange(n) * 1000.0 / RATE
    values = level + rng.normal(0, sigma, n)
    values += sign * (fast[0] * np.exp(-t_ms / fast[1]) + slow[0] * np.exp(-t_ms / slow[1]))
    if saturate:
        values[:10] = sign * saturate
    return values


def measure(values):
    n = len(values)
    tail = settle.tail_length(n, RATE)
    return settle.settle_samples(values[:settle.head_length(RATE)], values[n - tail:], RATE, n)


@pytest.mark.parametrize("sign", [1.0, -1.0])
def test_transient_is_left_out_until_the_slope_is_gone(sign):
    values = segment(sign=sign, level=20.0 * sign)
    skipped = measure(values)
    block = int(settle.BLOCK_MS * RATE / 1000)
    assert skipped % block == 0 and 30 <= skipped * 1000 / RATE <= 70       # 慢成分 15 ms：约 40 ms 后斜率够小
    level, sigma = settle.robust_sigma(values[len(values) // 2:])
    after = np.median(values[skipped:skipped + 5 * block])
    assert abs(after - level) < 3 * sigma                                    # 剩下的偏移已经在噪声量级
    assert abs(values[:skipped]).max() > 10_000 and abs(values[skipped:]).max() < 60


def test_longer_transient_gives_a_longer_skip():
    short = measure(segment(slow=(15.0, 8.0)))
    long = measure(segment(slow=(15.0, 40.0)))
    assert settle.MIN_MS * RATE / 1000 <= short < long


def test_no_transient_means_nothing_is_left_out():
    rng = np.random.default_rng(3)
    assert measure(20.0 + rng.normal(0, 1.4, 500_000)) == 0


def test_short_or_flat_segments_are_left_whole():
    assert measure(segment(n=2_000)) == 0                                    # 40 ms：不够判断
    assert measure(np.full(100_000, 5.0)) == 0                               # 没有噪声可比
    assert settle.settle_samples(np.array([]), np.array([]), RATE) == 0


def test_never_settling_is_capped():
    rng = np.random.default_rng(4)
    n = 200_000
    ramp = np.linspace(500.0, 0.0, n) + rng.normal(0, 1.0, n)
    ramp[-20_000:] = rng.normal(0, 1.0, 20_000)
    skipped = settle.settle_samples(ramp[:settle.head_length(RATE)], ramp[-20_000:], RATE, n)
    assert skipped == int(settle.MAX_MS * RATE / 1000)
    assert settle.settle_samples(ramp[:settle.head_length(RATE)], ramp[-20_000:], RATE, 30_000) == 15_000   # 不超过半段


def test_epoch_settles_reads_only_the_start_and_end_of_each_epoch():
    values = np.concatenate([np.random.default_rng(5).normal(0, 1.4, 100_000), segment(seed=6),
                             segment(seed=7, sign=-1.0, level=-15.0, n=3_500_000)])
    epochs = [(0, 100_000, 0.0), (100_000, 1_600_000, 160.0), (1_600_000, 5_100_000, -120.0)]
    reads = []

    def read(a, b):
        reads.append((a, b))
        return values[a:b]

    result = settle.epoch_settles(epochs, read, RATE)
    assert result[0] == 0 and all(1_000 <= s <= 5_000 for s in result[1:])   # 第一段前面没有变压
    assert len(reads) == 4 and sum(b - a for a, b in reads) < 300_000        # 没有把整段读进来
    assert reads[0][0] == 100_000 and reads[1] == (1_500_000, 1_600_000)
