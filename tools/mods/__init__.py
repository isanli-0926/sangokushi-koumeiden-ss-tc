#!/usr/bin/env python3
"""
Modular Patch Registry for SEGA SATURN《三國志孔明傳》TC Localization & Enhanced Edition.

Profiles:
  - vanilla : Pure Traditional Chinese localization (0 gameplay/engine changes; matches v1.0.0)
  - bugfix  : Verified original ROM bug fixes (BUG-01..BUG-06); preserves all benign exploits
  - (Future Step 2 modules snap cleanly into MOD_REGISTRY!)
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from mods.bugfix import apply_bugfixes


@dataclass
class ModContext:
    patcher: Any  # APMainPatcher
    overrides: Dict[str, bytes]
    font_compiler: Any = None
    config: Dict[str, Any] = field(default_factory=dict)
    applied: List[Dict[str, Any]] = field(default_factory=list)


MOD_REGISTRY: Dict[str, Callable[[ModContext], Dict[str, Any]]] = {
    "bugfix": apply_bugfixes,
}

PROFILES: Dict[str, List[str]] = {
    "vanilla": [],
    "bugfix": ["bugfix"],
}


def resolve_mods(profile: str = "vanilla", extra_mods: Optional[List[str]] = None) -> List[str]:
    if profile not in PROFILES:
        raise ValueError(f"Unknown build profile {profile!r}; available: {sorted(PROFILES)}")
    ordered = list(PROFILES[profile])
    for m in (extra_mods or []):
        if m not in MOD_REGISTRY:
            raise ValueError(f"Unknown mod {m!r}; available: {sorted(MOD_REGISTRY)}")
        if m not in ordered:
            ordered.append(m)
    return ordered


def apply_mods(
    ctx: ModContext,
    profile: str = "vanilla",
    extra_mods: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    mod_names = resolve_mods(profile=profile, extra_mods=extra_mods)
    if not mod_names:
        return []
    print(f"Applying modular patch profile={profile!r}, mods={mod_names}:")
    for name in mod_names:
        res = MOD_REGISTRY[name](ctx)
        entry = {"mod": name, **(res or {})}
        ctx.applied.append(entry)
    return ctx.applied
