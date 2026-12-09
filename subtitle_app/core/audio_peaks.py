"""多级 min/max 峰值。放大时直接读样本，缩小时只用对应那一级。"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class PeakLevel:
    bins: int
    mins: np.ndarray
    maxs: np.ndarray
    rms: np.ndarray


class PeakPyramid:
    def __init__(self, levels: list[PeakLevel]) -> None:
        self.levels = levels

    @staticmethod
    def build(samples: np.ndarray) -> PeakPyramid:
        data = np.ascontiguousarray(samples, dtype=np.float32)
        if data.ndim == 1:
            data = data[:, None]
        count, channels = data.shape
        if count <= 0:
            return PeakPyramid([])
        levels: list[PeakLevel] = []
        mins = data
        maxs = data
        squares = data.astype(np.float64) ** 2
        bins = 1
        while mins.shape[0] > 4:
            step = 64 if mins.shape[0] >= 128 else 2
            usable = mins.shape[0] - mins.shape[0] % step
            if usable < step:
                break
            folded_min = mins[:usable].reshape(-1, step, channels).min(axis=1)
            folded_max = maxs[:usable].reshape(-1, step, channels).max(axis=1)
            folded_sq = squares[:usable].reshape(-1, step, channels).mean(axis=1)
            bins *= step
            levels.append(
                PeakLevel(
                    bins=bins,
                    mins=folded_min.astype(np.float32),
                    maxs=folded_max.astype(np.float32),
                    rms=np.sqrt(folded_sq).astype(np.float32),
                )
            )
            mins, maxs, squares = folded_min, folded_max, folded_sq
        return PeakPyramid(levels)

    def columns(
        self,
        samples: np.ndarray,
        start: int,
        end: int,
        count: int,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """返回 (mins, maxs, rms)，形状都是 (count, channels)。"""
        data = samples
        if data.ndim == 1:
            data = data[:, None]
        channels = int(data.shape[1])
        frames = int(data.shape[0])
        count = max(1, int(count))
        start = max(0, min(int(start), frames))
        end = max(start + 1, min(int(end), frames))
        span = end - start
        per_column = span / count
        if per_column <= 128 or not self.levels:
            return _direct_columns(data, start, end, count)
        level = self.levels[0]
        for candidate in self.levels:
            if candidate.bins <= per_column:
                level = candidate
            else:
                break
        mins = np.zeros((count, channels), dtype=np.float32)
        maxs = np.zeros((count, channels), dtype=np.float32)
        rms = np.zeros((count, channels), dtype=np.float32)
        last = level.mins.shape[0] - 1
        for index in range(count):
            left = start + index * per_column
            right = left + per_column
            i0 = min(last, max(0, int(left / level.bins)))
            i1 = min(last + 1, max(i0 + 1, int(np.ceil(right / level.bins))))
            mins[index] = level.mins[i0:i1].min(axis=0)
            maxs[index] = level.maxs[i0:i1].max(axis=0)
            rms[index] = level.rms[i0:i1].mean(axis=0)
        return mins, maxs, rms


def _direct_columns(
    data: np.ndarray,
    start: int,
    end: int,
    count: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    channels = int(data.shape[1])
    edges = np.linspace(start, end, count + 1).astype(np.int64)
    mins = np.zeros((count, channels), dtype=np.float32)
    maxs = np.zeros((count, channels), dtype=np.float32)
    rms = np.zeros((count, channels), dtype=np.float32)
    for index in range(count):
        left = int(edges[index])
        right = max(left + 1, int(edges[index + 1]))
        piece = data[left:right]
        if piece.size == 0:
            continue
        mins[index] = piece.min(axis=0)
        maxs[index] = piece.max(axis=0)
        rms[index] = np.sqrt(np.mean(piece.astype(np.float64) ** 2, axis=0)).astype(np.float32)
    return mins, maxs, rms
