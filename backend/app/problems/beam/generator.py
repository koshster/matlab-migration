"""2D Beam equilibrium & Shear/Moment diagram problem generator."""

from typing import Any

import numpy as np

from app.problems.base import (
    AnswerFieldSpec,
    AnswerSubmission,
    FieldResult,
    GradingResult,
    ParamFieldSpec,
    ParamOption,
    ProblemDisplayData,
    VisualElementSchema,
)
from app.problems.beam.loads import BeamLoads, generate_beam_loads
from app.problems.beam.solver import VMChoice, generate_vm_choices, solve_beam_reactions
from app.problems.beam.supports import BeamSupport, generate_beam_supports
from app.problems.registry import problem_registry

MODE_REACTIONS_ONLY = 1
MODE_VM_CHOICE = 2
MODE_TWO_PART = 3


class BeamGenerator:
    """Simply supported and cantilever beam problem generator and grader."""

    @property
    def problem_type(self) -> str:
        """Domain identifier string."""
        return "beam"

    @property
    def display_name(self) -> str:
        """Human readable name for UI assignment builder."""
        return "Beam Reactions & V/M Diagrams"

    @property
    def params_schema(self) -> list[ParamFieldSpec]:
        """Configurable difficulty knobs for beam problems."""
        return [
            ParamFieldSpec(
                name="question_mode",
                label="Question Mode",
                value_type="integer",
                default=MODE_REACTIONS_ONLY,
                minimum=MODE_REACTIONS_ONLY,
                maximum=MODE_TWO_PART,
                step=1,
                help_text="What students must solve for in this problem slot.",
                options=[
                    ParamOption(value=MODE_REACTIONS_ONLY, label="Reactions only"),
                    ParamOption(value=MODE_VM_CHOICE, label="V & M Diagram (Multiple Choice)"),
                    ParamOption(value=MODE_TWO_PART, label="Two-Part (Reactions + V & M Diagram)"),
                ],
            ),
            ParamFieldSpec(
                name="support_case",
                label="Support Configuration",
                value_type="integer",
                default=0,
                minimum=0,
                maximum=2,
                step=1,
                help_text="Boundary conditions supporting the beam.",
                options=[
                    ParamOption(value=0, label="Random (Wall or Pin + Roller)"),
                    ParamOption(value=1, label="Fixed Wall (Cantilever)"),
                    ParamOption(value=2, label="Pin + Roller"),
                ],
            ),
            ParamFieldSpec(
                name="num_forces",
                label="Concentrated Forces",
                value_type="integer",
                default=1,
                minimum=0,
                maximum=3,
                step=1,
                help_text="Number of vertical point loads applied to the beam.",
            ),
            ParamFieldSpec(
                name="num_moments",
                label="Concentrated Moments",
                value_type="integer",
                default=1,
                minimum=0,
                maximum=2,
                step=1,
                help_text="Number of concentrated couple moments applied to the beam.",
            ),
            ParamFieldSpec(
                name="num_dist_forces",
                label="Distributed Loads",
                value_type="integer",
                default=1,
                minimum=0,
                maximum=2,
                step=1,
                help_text="Number of distributed loads (uniform or triangular).",
            ),
            ParamFieldSpec(
                name="order_dist_forces",
                label="Distributed Load Shape",
                value_type="integer",
                default=99,
                minimum=0,
                maximum=99,
                step=1,
                help_text="Shape of distributed loads when present.",
                options=[
                    ParamOption(value=99, label="Random (Uniform or Triangular)"),
                    ParamOption(value=0, label="Uniform (Rectangular)"),
                    ParamOption(value=1, label="Linear (Triangular)"),
                ],
            ),
            ParamFieldSpec(
                name="num_choices",
                label="V & M Diagram Choices",
                value_type="integer",
                default=4,
                minimum=2,
                maximum=6,
                step=1,
                help_text="Number of multiple-choice V & M diagram options (Modes 2 and 3).",
            ),
        ]

    @staticmethod
    def _parse_params(params: dict[str, Any] | None) -> dict[str, int]:
        p = params or {}
        question_mode = int(p.get("question_mode", MODE_REACTIONS_ONLY))
        if question_mode not in (MODE_REACTIONS_ONLY, MODE_VM_CHOICE, MODE_TWO_PART):
            question_mode = MODE_REACTIONS_ONLY

        support_case = int(p.get("support_case", 0))
        if support_case not in (0, 1, 2):
            support_case = 0

        num_forces = max(0, min(3, int(p.get("num_forces", 1))))
        num_moments = max(0, min(2, int(p.get("num_moments", 1))))
        num_dist_forces = max(0, min(2, int(p.get("num_dist_forces", 1))))
        if num_forces + num_moments + num_dist_forces == 0:
            num_forces = 1

        order_dist_forces = int(p.get("order_dist_forces", 99))
        if order_dist_forces not in (0, 1, 99):
            order_dist_forces = 99

        num_choices = max(2, min(6, int(p.get("num_choices", 4))))

        return {
            "question_mode": question_mode,
            "support_case": support_case,
            "num_forces": num_forces,
            "num_moments": num_moments,
            "num_dist_forces": num_dist_forces,
            "order_dist_forces": order_dist_forces,
            "num_choices": num_choices,
        }

    def _synthesize(
        self, seed: int, params: dict[str, Any] | None
    ) -> tuple[
        dict[str, int],
        int,
        list[BeamSupport],
        BeamLoads,
        dict[str, float],
        list[VMChoice],
        str | None,
    ]:
        cfg = self._parse_params(params)
        rng = np.random.default_rng(seed)

        span_min = max(
            3,
            max(0, cfg["num_dist_forces"] - 1) + cfg["num_forces"] + cfg["num_moments"] + 2,
        )
        span = int(rng.integers(span_min, span_min + 4))

        supports, occupied_supports = generate_beam_supports(
            rng, span, support_case=cfg["support_case"]
        )
        loads = generate_beam_loads(
            rng=rng,
            span=span,
            occupied_supports=occupied_supports,
            num_forces=cfg["num_forces"],
            num_moments=cfg["num_moments"],
            num_dist_forces=cfg["num_dist_forces"],
            order_dist_forces=cfg["order_dist_forces"],
        )
        reactions = solve_beam_reactions(supports, loads)

        choices: list[VMChoice] = []
        correct_choice: str | None = None
        if cfg["question_mode"] in (MODE_VM_CHOICE, MODE_TWO_PART):
            choices, correct_choice = generate_vm_choices(
                rng=rng,
                supports=supports,
                loads=loads,
                reactions=reactions,
                span=span,
                num_choices=cfg["num_choices"],
            )

        return cfg, span, supports, loads, reactions, choices, correct_choice

    @staticmethod
    def _reaction_fields(supports: list[BeamSupport]) -> list[AnswerFieldSpec]:
        fields: list[AnswerFieldSpec] = []
        for s in sorted(supports, key=lambda sup: sup.label):
            if s.kind == "wall":
                fields.extend(
                    [
                        AnswerFieldSpec(
                            field_id=f"reaction_{s.label}x",
                            label=f"{s.label}x (kN)",
                            unit="kN",
                            value_type="numeric",
                        ),
                        AnswerFieldSpec(
                            field_id=f"reaction_{s.label}y",
                            label=f"{s.label}y (kN)",
                            unit="kN",
                            value_type="numeric",
                        ),
                        AnswerFieldSpec(
                            field_id=f"reaction_M{s.label}",
                            label=f"M{s.label} (kN·m)",
                            unit="kN·m",
                            value_type="numeric",
                        ),
                    ]
                )
            elif s.kind == "pin":
                fields.extend(
                    [
                        AnswerFieldSpec(
                            field_id=f"reaction_{s.label}x",
                            label=f"{s.label}x (kN)",
                            unit="kN",
                            value_type="numeric",
                        ),
                        AnswerFieldSpec(
                            field_id=f"reaction_{s.label}y",
                            label=f"{s.label}y (kN)",
                            unit="kN",
                            value_type="numeric",
                        ),
                    ]
                )
            else:
                fields.append(
                    AnswerFieldSpec(
                        field_id=f"reaction_{s.label}y",
                        label=f"{s.label}y (kN)",
                        unit="kN",
                        value_type="numeric",
                    )
                )
        return fields

    def generate(self, seed: int, params: dict[str, Any] | None = None) -> ProblemDisplayData:
        """Synthesize beam geometry, loading, and answer schema (no solutions)."""
        cfg, span, supports, loads, _, choices, _ = self._synthesize(seed, params)
        mode = cfg["question_mode"]

        visual: list[VisualElementSchema] = [
            VisualElementSchema(
                element_type="beam_span",
                properties={"xMin": 0.0, "xMax": float(span), "span": span},
            )
        ]
        for s in supports:
            el_type = "fixed_wall" if s.kind == "wall" else s.kind
            visual.append(
                VisualElementSchema(
                    element_type=el_type,
                    properties={
                        "x": float(s.x),
                        "y": 0.0,
                        "label": s.label,
                        "rotation": s.rotation,
                    },
                )
            )
        for f in loads.forces:
            visual.append(
                VisualElementSchema(
                    element_type="point_load",
                    properties={
                        "x": float(f.x),
                        "y": 0.0,
                        "fx": 0.0,
                        "fy": f.fy,
                        "label": f"{abs(f.fy):g} kN",
                    },
                )
            )
        for m in loads.moments:
            visual.append(
                VisualElementSchema(
                    element_type="moment",
                    properties={
                        "x": float(m.x),
                        "y": 0.0,
                        "magnitude": abs(m.m),
                        "direction": "CCW" if m.m >= 0 else "CW",
                        "label": f"{abs(m.m):g} kN·m",
                    },
                )
            )
        for df in loads.dist_forces:
            visual.append(
                VisualElementSchema(
                    element_type="distributed_load",
                    properties={
                        "x1": float(df.x1),
                        "x2": float(df.x2),
                        "w": abs(df.w_signed),
                        "wSigned": df.w_signed,
                        "order": df.order,
                        "slope": df.slope,
                        "direction": "down" if df.w_signed >= 0 else "up",
                        "label": f"{abs(df.w_signed):g} kN/m",
                    },
                )
            )

        if choices:
            visual.append(
                VisualElementSchema(
                    element_type="vm_choices",
                    properties={
                        "choices": [
                            {"id": c.choice_id, "x": c.x, "v": c.v, "m": c.m} for c in choices
                        ]
                    },
                )
            )

        answer_schema: list[AnswerFieldSpec] = []
        if mode in (MODE_REACTIONS_ONLY, MODE_TWO_PART):
            answer_schema.extend(self._reaction_fields(supports))
        if mode in (MODE_VM_CHOICE, MODE_TWO_PART):
            answer_schema.append(
                AnswerFieldSpec(
                    field_id="vm_choice",
                    label="Shear & Moment Diagram",
                    unit="",
                    value_type="enum",
                    options=[c.choice_id for c in choices],
                )
            )

        if mode == MODE_REACTIONS_ONLY:
            title = "Beam Support Reactions"
            instructions = (
                "Determine the support reactions for the beam shown. "
                "Positive forces act upward/rightward and positive moments act counter-clockwise."
            )
        elif mode == MODE_VM_CHOICE:
            title = "Beam Shear & Bending Moment Diagrams"
            instructions = (
                "Select the Shear V(x) and Bending Moment M(x) diagram pair (A–"
                f"{choices[-1].choice_id}) that corresponds to the loaded beam."
            )
        else:
            title = "Beam Reactions & Shear/Moment Diagrams"
            instructions = (
                "Part 1: Determine the support reactions (positive up/right, CCW). "
                "Part 2: Select the matching Shear V(x) and Bending Moment M(x) diagram."
            )

        return ProblemDisplayData(
            problem_type=self.problem_type,
            seed=seed,
            title=title,
            instructions=instructions,
            visual_schema=visual,
            answer_schema=answer_schema,
        )

    def solve(self, seed: int, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Compute ground-truth support reactions and V/M diagram choice."""
        cfg, _, _, _, reactions, _, correct_choice = self._synthesize(seed, params)
        out: dict[str, Any] = {"reactions": reactions}
        if cfg["question_mode"] in (MODE_VM_CHOICE, MODE_TWO_PART) and correct_choice is not None:
            out["vm_choice"] = correct_choice
        return out

    def check(
        self,
        seed: int,
        submission: AnswerSubmission,
        tolerance: float = 0.02,
        params: dict[str, Any] | None = None,
    ) -> GradingResult:
        """Grade student reactions and/or V/M multiple-choice selection."""
        display = self.generate(seed=seed, params=params)
        truth = self.solve(seed=seed, params=params)
        reactions: dict[str, float] = truth["reactions"]
        correct_choice: str | None = truth.get("vm_choice")

        field_results: dict[str, FieldResult] = {}
        correct_count = 0

        for spec in display.answer_schema:
            fid = spec.field_id
            raw_sub = submission.answers.get(fid)
            if raw_sub is None:
                raw_sub = submission.answers.get(fid.removeprefix("reaction_"))

            if spec.value_type == "enum":
                sub_str = str(raw_sub).strip().upper() if raw_sub is not None else None
                is_ok = bool(sub_str and correct_choice and sub_str == correct_choice)
                if is_ok:
                    correct_count += 1
                field_results[fid] = FieldResult(
                    is_correct=is_ok,
                    submitted=raw_sub,
                    delta=None,
                    message=None if is_ok else "Incorrect diagram selection.",
                )
            else:
                r_key = fid.removeprefix("reaction_")
                true_val = float(reactions[r_key])
                if raw_sub is None:
                    field_results[fid] = FieldResult(
                        is_correct=False,
                        submitted=None,
                        delta=None,
                        message="No answer submitted.",
                    )
                    continue
                try:
                    sub_val = float(raw_sub)
                except (TypeError, ValueError):
                    field_results[fid] = FieldResult(
                        is_correct=False,
                        submitted=raw_sub,
                        delta=None,
                        message="Invalid numeric value.",
                    )
                    continue

                delta = abs(sub_val - true_val)
                allowed = tolerance * max(abs(true_val), 1.0)
                is_ok = delta <= allowed
                if is_ok:
                    correct_count += 1
                field_results[fid] = FieldResult(
                    is_correct=is_ok,
                    submitted=sub_val,
                    delta=round(delta, 4),
                    message=None if is_ok else "Value outside tolerance.",
                )

        total = len(display.answer_schema)
        score = (correct_count / total) if total > 0 else 1.0
        return GradingResult(
            is_passed=(correct_count == total),
            score=score,
            field_results=field_results,
        )


problem_registry.register(BeamGenerator())
