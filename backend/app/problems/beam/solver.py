"""2D Beam static equilibrium solver and Shear/Moment diagram evaluator.

Ports `solverPkg/solveForReactions.m`, `getActiveAndReactiveLoads.m`, and
`constructVMFunctions.m` from MATLAB Beam_v5.0 using NumPy.
"""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from app.problems.beam.loads import BeamLoads, alter_loads
from app.problems.beam.supports import BeamSupport


@dataclass(frozen=True)
class VMChoice:
    """Single multiple-choice Shear V(x) and Bending Moment M(x) diagram option."""

    choice_id: str
    x: list[float]
    v: list[float]
    m: list[float]


def solve_beam_reactions(supports: list[BeamSupport], loads: BeamLoads) -> dict[str, float]:
    """Solve 3x3 static equilibrium equations for beam support reactions.

    Returns a dictionary keyed by reaction name:
      - Pin + Roller: {"Ax": ..., "Ay": ..., "By": ...} (or B/A depending on labels)
      - Fixed Wall:   {"Ax": ..., "Ay": ..., "MA": ...}
    """
    sum_fx = 0.0
    sum_fy = sum(f.fy for f in loads.forces) + sum(df.resultant_fy for df in loads.dist_forces)
    sum_mz = (
        sum(f.fy * f.x for f in loads.forces)
        + sum(df.resultant_fy * df.centroid_x for df in loads.dist_forces)
        + sum(m.m for m in loads.moments)
    )

    b = np.array([-sum_fx, -sum_fy, -sum_mz], dtype=float)

    walls = [s for s in supports if s.kind == "wall"]
    pins = [s for s in supports if s.kind == "pin"]
    rollers = [s for s in supports if s.kind == "roller"]

    if len(walls) == 1:
        w = walls[0]
        rx = float(b[0]) + 0.0
        ry = float(b[1]) + 0.0
        # Moment about wall location w.x: sum_mz + M_wall + Ry * w.x = 0 -> M_wall = b[2] - ry * w.x
        m_wall = float(b[2] - ry * w.x) + 0.0
        return {f"{w.label}x": rx, f"{w.label}y": ry, f"M{w.label}": m_wall}

    if len(pins) == 1 and len(rollers) == 1:
        pin = pins[0]
        roller = rollers[0]
        mat_a = np.array(
            [
                [1.0, 0.0, 0.0],
                [0.0, 1.0, 1.0],
                [0.0, float(pin.x), float(roller.x)],
            ],
            dtype=float,
        )
        sol = np.linalg.solve(mat_a, b)
        return {
            f"{pin.label}x": float(sol[0]) + 0.0,
            f"{pin.label}y": float(sol[1]) + 0.0,
            f"{roller.label}y": float(sol[2]) + 0.0,
        }

    raise ValueError("Unsupported beam support configuration")


def evaluate_vm_diagrams(
    supports: list[BeamSupport],
    loads: BeamLoads,
    reactions: dict[str, float],
    span: int,
    num_points: int = 201,
) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64]]:
    """Evaluate exact piecewise Shear V(x) and Bending Moment M(x) on a grid."""
    eps = 1e-4
    x = np.linspace(0.0, float(span) - eps, num_points)

    # Combine active + reactive vertical forces and moments.
    all_forces: list[tuple[float, float]] = [(float(f.x), f.fy) for f in loads.forces]
    all_moments: list[tuple[float, float]] = [(float(m.x), m.m) for m in loads.moments]

    for s in supports:
        ry = reactions.get(f"{s.label}y", 0.0)
        all_forces.append((float(s.x), ry))
        if s.kind == "wall":
            m_wall = reactions.get(f"M{s.label}", 0.0)
            all_moments.append((float(s.x), m_wall))

    # V(x) = -int_0^x w(t) dt + sum(Fy_i * H(x - x_i))
    v = np.zeros_like(x)
    for df in loads.dist_forces:
        v = v - df.antiderivative(x)
    for fx_pos, fy in all_forces:
        v = v + fy * (x >= fx_pos)

    # M(x) = int_0^x V(t) dt - sum(M_j * H(x - x_j))
    m_vals = np.zeros_like(x)
    for df in loads.dist_forces:
        m_vals = m_vals - df.double_antiderivative(x)
    for fx_pos, fy in all_forces:
        m_vals = m_vals + fy * np.maximum(0.0, x - fx_pos)
    for mx_pos, m_val in all_moments:
        m_vals = m_vals - m_val * (x >= mx_pos)

    return x, v, m_vals


def generate_vm_choices(
    rng: np.random.Generator,
    supports: list[BeamSupport],
    loads: BeamLoads,
    reactions: dict[str, float],
    span: int,
    num_choices: int = 4,
) -> tuple[list[VMChoice], str]:
    """Generate 1 true (V, M) diagram and `num_choices - 1` distinct distractors."""
    x_grid, v_true, m_true = evaluate_vm_diagrams(supports, loads, reactions, span)
    candidates: list[tuple[NDArray[np.float64], NDArray[np.float64]]] = [(v_true, m_true)]

    attempts = 0
    while len(candidates) < num_choices and attempts < 80:
        attempts += 1
        alt = alter_loads(rng, span, loads)
        alt_reactions = solve_beam_reactions(supports, alt)
        _, v_alt, m_alt = evaluate_vm_diagrams(supports, alt, alt_reactions, span)

        is_dup = any(
            float(np.max(np.abs(v_alt - v_c))) < 0.05 and float(np.max(np.abs(m_alt - m_c))) < 0.05
            for v_c, m_c in candidates
        )
        if not is_dup:
            candidates.append((v_alt, m_alt))

    # Fallback deterministic sign/scale perturbations if alter_loads collided.
    scale_fallbacks = [-1.0, 2.0, 0.5, -2.0, -0.5]
    fb_idx = 0
    while len(candidates) < num_choices and fb_idx < len(scale_fallbacks):
        s = scale_fallbacks[fb_idx]
        fb_idx += 1
        candidates.append((v_true * s, m_true * s))

    order = rng.permutation(len(candidates))
    labels = [chr(ord("A") + i) for i in range(len(candidates))]
    x_list = [round(float(val), 4) for val in x_grid]

    choices: list[VMChoice] = []
    correct_label = "A"
    for idx_out, orig_idx in enumerate(order):
        label = labels[idx_out]
        if int(orig_idx) == 0:
            correct_label = label
        v_arr, m_arr = candidates[int(orig_idx)]
        choices.append(
            VMChoice(
                choice_id=label,
                x=x_list,
                v=[round(float(val), 4) + 0.0 for val in v_arr],
                m=[round(float(val), 4) + 0.0 for val in m_arr],
            )
        )

    return choices, correct_label
