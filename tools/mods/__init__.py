#!/usr/bin/env python3
"""
Modular Patch Registry for SEGA SATURN《三國志孔明傳》TC Localization & Enhanced Edition.

Profiles:
  - vanilla  : Pure Traditional Chinese localization (0 gameplay/engine changes; matches v1.0.0)
  - bugfix   : Verified original ROM bug fixes (BUG-01..BUG-06); preserves all benign exploits
  - enhanced : Step 1 bugfix baseline + interactive New Game Mod Toggle Menu + all 6 Step 2
               enhanced modules (legendary_passives, horse_archer_t3, ally_stats, enemy_stats,
               fangshifu_drop, qol)
"""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from mods.bugfix import apply_bugfixes
from mods.fangshifu_drop import apply_fangshifu_drop
from mods.horse_archer_t3 import apply_horse_archer_t3, get_required_strings as _harcher_strings
from mods.legendary_passives import apply_legendary_passives, get_required_strings as _legendary_strings
from mods.newgame_menu import apply_newgame_menu, get_required_strings as _newgame_strings
from mods.qol import apply_qol, get_required_strings as _qol_strings
from mods.sh2_asm import (
    MOD_BIT_ALLY,
    MOD_BIT_ENEMY,
    MOD_BIT_FANGSHIFU,
    MOD_BIT_HARCHER3,
    MOD_BIT_LEGENDARY,
    MOD_BIT_QOL,
)
from mods.stat_presets import apply_ally_stats, apply_enemy_stats


@dataclass
class ModContext:
    patcher: Any  # APMainPatcher
    overrides: Dict[str, bytes]
    font_compiler: Any = None
    config: Dict[str, Any] = field(default_factory=dict)
    applied: List[Dict[str, Any]] = field(default_factory=list)


MOD_REGISTRY: Dict[str, Callable[[ModContext], Dict[str, Any]]] = {
    "bugfix":             apply_bugfixes,
    "newgame_menu":       apply_newgame_menu,
    "legendary_passives": apply_legendary_passives,
    "horse_archer_t3":    apply_horse_archer_t3,
    "ally_stats":         apply_ally_stats,
    "enemy_stats":        apply_enemy_stats,
    "fangshifu_drop":     apply_fangshifu_drop,
    "qol":                apply_qol,
}

MOD_FEATURE_BITS: Dict[str, int] = {
    "legendary_passives": MOD_BIT_LEGENDARY,
    "horse_archer_t3":    MOD_BIT_HARCHER3,
    "ally_stats":         MOD_BIT_ALLY,
    "enemy_stats":        MOD_BIT_ENEMY,
    "fangshifu_drop":     MOD_BIT_FANGSHIFU,
    "qol":                MOD_BIT_QOL,
}

MOD_STRING_PROVIDERS: Dict[str, Callable[[], List[str]]] = {
    "newgame_menu":       _newgame_strings,
    "legendary_passives": _legendary_strings,
    "horse_archer_t3":    _harcher_strings,
    "qol":                _qol_strings,
}

PROFILES: Dict[str, List[str]] = {
    "vanilla": [],
    "bugfix": ["bugfix"],
    "enhanced": [
        "bugfix",
        "newgame_menu",
        "legendary_passives",
        "horse_archer_t3",
        "ally_stats",
        "enemy_stats",
        "fangshifu_drop",
        "qol",
    ],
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
    # Any Step 2 toggleable feature requires `newgame_menu` (provides MOD_FLAGS_VA init & save/load)
    if any(m in MOD_FEATURE_BITS for m in ordered) and "newgame_menu" not in ordered:
        insert_pos = 1 if (ordered and ordered[0] == "bugfix") else 0
        ordered.insert(insert_pos, "newgame_menu")
    return ordered


def compute_available_mod_mask(mod_names: List[str]) -> int:
    mask = 0
    for m in mod_names:
        mask |= MOD_FEATURE_BITS.get(m, 0)
    return mask


def collect_mod_strings(profile: str = "vanilla", extra_mods: Optional[List[str]] = None) -> List[str]:
    """Return all extra TC UI/item strings required by the resolved mods so FontCompiler includes them."""
    mod_names = resolve_mods(profile=profile, extra_mods=extra_mods)
    strings: List[str] = []
    for m in mod_names:
        fn = MOD_STRING_PROVIDERS.get(m)
        if fn:
            strings.extend(fn())
    return strings


def apply_mods(
    ctx: ModContext,
    profile: str = "vanilla",
    extra_mods: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    mod_names = resolve_mods(profile=profile, extra_mods=extra_mods)
    if not mod_names:
        return []
    avail_mask = compute_available_mod_mask(mod_names)
    ctx.config.setdefault("available_mod_mask", avail_mask)
    ctx.config.setdefault("default_mod_flags", avail_mask)
    print(f"Applying modular patch profile={profile!r}, mods={mod_names} (avail_mask=0x{avail_mask:02X}):")
    for name in mod_names:
        res = MOD_REGISTRY[name](ctx)
        entry = {"mod": name, **(res or {})}
        ctx.applied.append(entry)
    return ctx.applied
