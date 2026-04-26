"""Color grading filter graph builder.

Output is a string suitable for use inside an ffmpeg `-vf`/filter_complex
chain. Kept as a pure function for unit testing.
"""

from __future__ import annotations

import dataclasses


@dataclasses.dataclass
class GradeOptions:
    """Knobs for the color grade. Defaults give a gentle 'cinematic' look."""
    contrast: float = 1.06
    saturation: float = 1.05
    brightness: float = 0.0
    gamma: float = 1.00

    # colorbalance: per-channel (R, G, B) * (shadows, midtones, highlights)
    rs: float = 0.04   # warm shadows
    gs: float = -0.02
    bs: float = -0.04
    rm: float = 0.00
    gm: float = 0.00
    bm: float = 0.00
    rh: float = -0.02  # cool highlights
    gh: float = -0.01
    bh: float = 0.04


PRESETS: dict[str, GradeOptions] = {
    "off": GradeOptions(contrast=1.0, saturation=1.0, brightness=0.0, gamma=1.0,
                        rs=0, gs=0, bs=0, rm=0, gm=0, bm=0, rh=0, gh=0, bh=0),
    "cinematic": GradeOptions(),  # the default values above
    "punchy": GradeOptions(contrast=1.12, saturation=1.18, gamma=0.97,
                           rs=0.06, gs=-0.03, bs=-0.06, rh=-0.03, gh=-0.01, bh=0.06),
    "muted": GradeOptions(contrast=1.02, saturation=0.92, gamma=1.02,
                          rs=0.02, gs=0.0, bs=-0.02, rh=-0.01, gh=0.0, bh=0.02),
}


def build_grade_filter(opts: GradeOptions) -> str:
    """Return an ffmpeg filter chain string for color grading.

    Format: 'eq=...,colorbalance=...'. Empty string if nothing to do.
    """
    eq_parts = []
    if opts.contrast != 1.0:
        eq_parts.append(f"contrast={opts.contrast:g}")
    if opts.saturation != 1.0:
        eq_parts.append(f"saturation={opts.saturation:g}")
    if opts.brightness != 0.0:
        eq_parts.append(f"brightness={opts.brightness:g}")
    if opts.gamma != 1.0:
        eq_parts.append(f"gamma={opts.gamma:g}")

    cb_parts = []
    for name, val in (("rs", opts.rs), ("gs", opts.gs), ("bs", opts.bs),
                      ("rm", opts.rm), ("gm", opts.gm), ("bm", opts.bm),
                      ("rh", opts.rh), ("gh", opts.gh), ("bh", opts.bh)):
        if val != 0.0:
            cb_parts.append(f"{name}={val:g}")

    chain: list[str] = []
    if eq_parts:
        chain.append("eq=" + ":".join(eq_parts))
    if cb_parts:
        chain.append("colorbalance=" + ":".join(cb_parts))
    return ",".join(chain)


def resolve_preset(name: str) -> GradeOptions:
    name = (name or "cinematic").lower()
    if name not in PRESETS:
        raise KeyError(f"unknown grade preset: {name!r}; "
                       f"choose from {sorted(PRESETS)}")
    return PRESETS[name]
