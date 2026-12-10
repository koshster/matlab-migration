"""Load generation and distractor alteration for 2D beam problems.

Ports `loadPkg/generateLoads.m` and `loadPkg/alterLoads.m` from MATLAB Beam_v5.0.
"""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


@dataclass(frozen=True)
class PointForce:
    """Concentrated vertical force applied at node `x` (fy > 0 is upward)."""

    x: int
    fy: float


@dataclass(frozen=True)
class PointMoment:
    """Concentrated couple moment applied at node `x` (m > 0 is CCW)."""

    x: int
    m: float


@dataclass(frozen=True)
class DistributedForce:
    """Piecewise-linear distributed load over [x1, x2].

    `w_signed > 0` indicates a downward load (matching Beam_v5.0 `pol = 1`
    for 'down'), so its net vertical force is negative (`-resultant_mag`).
    `order = 0` is rectangular (uniform `w_signed`), `order = 1` is triangular
    with `slope = 1` (0 at `x1`, `w_signed` at `x2`) or `slope = -1`
    (`w_signed` at `x1`, 0 at `x2`).
    """

    x1: int
    x2: int
    w_signed: float
    order: int  # 0 = rectangular, 1 = triangular
    slope: int  # 0 for rectangular, +1 or -1 for triangular

    @property
    def resultant_fy(self) -> float:
        length = float(self.x2 - self.x1)
        if self.order == 0:
            return -self.w_signed * length
        return -0.5 * self.w_signed * length

    @property
    def centroid_x(self) -> float:
        length = float(self.x2 - self.x1)
        if self.order == 0:
            return self.x1 + 0.5 * length
        if self.slope > 0:
            return self.x1 + (2.0 / 3.0) * length
        return self.x1 + (1.0 / 3.0) * length

    def eval_w(self, x: NDArray[np.float64]) -> NDArray[np.float64]:
        """Evaluate load intensity w(x) (positive = downward) on grid `x`."""
        in_box = (x >= self.x1) & (x <= self.x2)
        length = float(self.x2 - self.x1)
        if self.order == 0:
            return np.asarray(np.where(in_box, self.w_signed, 0.0), dtype=np.float64)
        if self.slope > 0:
            return np.asarray(
                np.where(in_box, self.w_signed * (x - self.x1) / length, 0.0),
                dtype=np.float64,
            )
        return np.asarray(
            np.where(in_box, self.w_signed * (self.x2 - x) / length, 0.0),
            dtype=np.float64,
        )

    def antiderivative(self, x: NDArray[np.float64]) -> NDArray[np.float64]:
        """Exact integral int_0^x w(t) dt for piecewise-linear w(t)."""
        length = float(self.x2 - self.x1)
        u = np.clip(x - self.x1, 0.0, length)
        if self.order == 0:
            return np.asarray(self.w_signed * u, dtype=np.float64)
        if self.slope > 0:
            return np.asarray(self.w_signed * (u**2) / (2.0 * length), dtype=np.float64)
        return np.asarray(self.w_signed * (u - (u**2) / (2.0 * length)), dtype=np.float64)

    def double_antiderivative(self, x: NDArray[np.float64]) -> NDArray[np.float64]:
        """Exact double integral int_0^x (int_0^t w(s) ds) dt."""
        length = float(self.x2 - self.x1)
        u = np.clip(x - self.x1, 0.0, length)
        past = np.maximum(0.0, x - (self.x1 + length))
        total_area = -self.resultant_fy  # positive when downward

        if self.order == 0:
            in_seg = 0.5 * self.w_signed * (u**2)
        elif self.slope > 0:
            in_seg = self.w_signed * (u**3) / (6.0 * length)
        else:
            in_seg = self.w_signed * (0.5 * (u**2) - (u**3) / (6.0 * length))

        return np.asarray(in_seg + total_area * past, dtype=np.float64)


@dataclass(frozen=True)
class BeamLoads:
    """Container for all active loads applied to a beam."""

    forces: list[PointForce]
    moments: list[PointMoment]
    dist_forces: list[DistributedForce]


def _pick_dist_range(
    rng: np.random.Generator,
    span: int,
    occupied_dist: set[int],
    remaining_dist: int,
) -> tuple[int, int] | None:
    """Select a non-overlapping integer interval [x1, x2] for a distributed load."""
    free = [x for x in range(0, span + 1) if x not in occupied_dist]
    if len(free) < 2:
        return None

    # Group contiguous free nodes.
    groups: list[list[int]] = []
    cur: list[int] = [free[0]]
    for x in free[1:]:
        if x == cur[-1] + 1:
            cur.append(x)
        else:
            groups.append(cur)
            cur = [x]
    groups.append(cur)

    max_len = max(1, len(free) - 2 * remaining_dist)
    candidates: list[tuple[int, int]] = []
    for g in groups:
        for i in range(len(g)):
            for j in range(i + 1, len(g)):
                if g[j] - g[i] <= max_len:
                    candidates.append((g[i], g[j]))

    if not candidates:
        return None
    idx = int(rng.integers(0, len(candidates)))
    return candidates[idx]


def generate_beam_loads(
    rng: np.random.Generator,
    span: int,
    occupied_supports: set[int],
    num_forces: int,
    num_moments: int,
    num_dist_forces: int,
    order_dist_forces: int = 99,
) -> BeamLoads:
    """Generate random distributed forces, concentrated forces, and couples."""
    dist_forces: list[DistributedForce] = []
    occupied_dist: set[int] = set()

    for i in range(num_dist_forces):
        rng_range = _pick_dist_range(rng, span, occupied_dist, num_dist_forces - 1 - i)
        if rng_range is None:
            break
        x1, x2 = rng_range
        occupied_dist.update(range(x1, x2 + 1))

        if order_dist_forces == 0:
            order, slope = 0, 0
        elif order_dist_forces == 1:
            order = 1
            slope = 1 if rng.random() < 0.5 else -1
        else:
            if rng.random() < 0.65:
                order, slope = 0, 0
            else:
                order = 1
                slope = 1 if rng.random() < 0.5 else -1

        w0 = 1.0 if i == 0 else float(rng.choice([1.0, 2.0]))
        pol = 1.0 if rng.random() < 0.65 else -1.0  # 65% downward
        dist_forces.append(
            DistributedForce(x1=x1, x2=x2, w_signed=pol * w0, order=order, slope=slope)
        )

    free_nodes = [x for x in range(0, span + 1) if x not in occupied_supports]
    if not free_nodes:
        free_nodes = list(range(0, span + 1))

    # Concentrated forces (prefer non-support nodes, distinct positions when possible).
    forces: list[PointForce] = []
    avail_f = list(free_nodes)
    rng.shuffle(avail_f)
    possible_fs = [-2.0, -1.0, 1.0, 2.0]
    for _ in range(num_forces):
        if not avail_f:
            avail_f = list(free_nodes)
            rng.shuffle(avail_f)
        px = avail_f.pop()
        fy = float(rng.choice(possible_fs))
        forces.append(PointForce(x=px, fy=fy))

    # Concentrated moments (prefer nodes outside distributed loads to avoid visual overlap).
    moments: list[PointMoment] = []
    non_dist_nodes = [x for x in free_nodes if x not in occupied_dist]
    avail_m = list(non_dist_nodes) if non_dist_nodes else list(free_nodes)
    rng.shuffle(avail_m)
    possible_ms = [-2.0, -1.0, 1.0, 2.0]
    for _ in range(num_moments):
        if not avail_m:
            avail_m = list(non_dist_nodes) if non_dist_nodes else list(free_nodes)
            rng.shuffle(avail_m)
        mx = avail_m.pop()
        m_val = float(rng.choice(possible_ms))
        moments.append(PointMoment(x=mx, m=m_val))

    return BeamLoads(forces=forces, moments=moments, dist_forces=dist_forces)


def alter_loads(rng: np.random.Generator, span: int, loads: BeamLoads) -> BeamLoads:
    """Create a non-equivalent distractor load set for V&M multiple-choice options."""
    new_forces: list[PointForce] = []
    new_moments: list[PointMoment] = []
    new_dists: list[DistributedForce] = []

    for df in loads.dist_forces:
        mode = int(rng.choice([0, 1, 2, 3], p=[0.35, 0.25, 0.25, 0.15]))
        if mode == 0:
            new_dists.append(df)
        elif mode == 1:
            scale = float(rng.choice([-2.0, -1.0, -0.5, 0.5, 2.0]))
            new_dists.append(
                DistributedForce(
                    x1=df.x1,
                    x2=df.x2,
                    w_signed=df.w_signed * scale,
                    order=df.order,
                    slope=df.slope,
                )
            )
        elif mode == 2:
            # Flip between rectangular and triangular, or flip triangular slope.
            new_order = 1 if df.order == 0 else 0
            new_slope = (1 if rng.random() < 0.5 else -1) if new_order == 1 else 0
            new_dists.append(
                DistributedForce(
                    x1=df.x1,
                    x2=df.x2,
                    w_signed=df.w_signed,
                    order=new_order,
                    slope=new_slope,
                )
            )
        else:
            # Replace distributed load with concentrated forces at endpoints.
            s1 = float(rng.choice([-1.0, -0.5, 0.5, 1.0]))
            new_forces.append(PointForce(x=df.x1, fy=s1 * df.resultant_fy))
            new_forces.append(PointForce(x=df.x2, fy=-s1 * df.resultant_fy))

    for f in loads.forces:
        mode = int(rng.choice([0, 1, 2], p=[0.3, 0.4, 0.3]))
        if mode == 0:
            new_forces.append(f)
        elif mode == 1:
            scale = float(rng.choice([-2.0, -1.0, 2.0]))
            new_forces.append(PointForce(x=f.x, fy=f.fy * scale))
        else:
            shift = int(rng.choice([-1, 1]))
            nx = min(max(0, f.x + shift), span)
            new_forces.append(PointForce(x=nx, fy=f.fy))

    for m in loads.moments:
        mode = int(rng.choice([0, 1, 2], p=[0.3, 0.4, 0.3]))
        if mode == 0:
            new_moments.append(m)
        elif mode == 1:
            scale = float(rng.choice([-2.0, -1.0, 2.0]))
            new_moments.append(PointMoment(x=m.x, m=m.m * scale))
        else:
            shift = int(rng.choice([-1, 1]))
            nx = min(max(0, m.x + shift), span)
            new_moments.append(PointMoment(x=nx, m=m.m))

    return BeamLoads(forces=new_forces, moments=new_moments, dist_forces=new_dists)
