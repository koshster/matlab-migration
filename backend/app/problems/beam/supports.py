"""Support generation for 2D statically determinate beam problems.

Ports `supptPkg/generateSupports.m`, `genPinTypeSupports.m`, and `genWall.m`
from MATLAB Beam_v5.0.
"""

from dataclasses import dataclass
from typing import Literal

import numpy as np

SupportKind = Literal["wall", "pin", "roller"]


@dataclass(frozen=True)
class BeamSupport:
    """Single support attachment on the beam centerline (y = 0)."""

    kind: SupportKind
    x: int
    label: str
    rotation: int = 0


def generate_beam_supports(
    rng: np.random.Generator,
    span: int,
    support_case: int = 0,
) -> tuple[list[BeamSupport], set[int]]:
    """Generate statically determinate supports for a beam of length `span`.

    Args:
        rng: Deterministic NumPy RNG.
        span: Integer beam span length (>= 2).
        support_case: 0 = random (wall or pin+roller), 1 = fixed wall, 2 = pin+roller.

    Returns:
        Tuple of (supports, occupied_nodes).
    """
    chosen_case = int(rng.integers(1, 3)) if support_case == 0 else support_case

    if chosen_case == 1:
        # Wall attaches at an extremum (x = 0 or x = span).
        wall_x = 0 if rng.random() < 0.7 else span
        return [BeamSupport(kind="wall", x=wall_x, label="A")], {wall_x}

    # Pin + Roller at two distinct integer nodes on [0, span].
    nodes = np.arange(0, span + 1, dtype=int)
    chosen = rng.choice(nodes, size=2, replace=False)
    pin_x = int(chosen[0])
    roller_x = int(chosen[1])
    # Label left support A and right support B for consistent student expectations.
    if pin_x <= roller_x:
        supports = [
            BeamSupport(kind="pin", x=pin_x, label="A"),
            BeamSupport(kind="roller", x=roller_x, label="B"),
        ]
    else:
        supports = [
            BeamSupport(kind="pin", x=pin_x, label="B"),
            BeamSupport(kind="roller", x=roller_x, label="A"),
        ]
    return supports, {pin_x, roller_x}
