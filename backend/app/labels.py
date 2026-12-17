"""Human-friendly names for canonical skills and education levels (from config)."""

from app.config import load_json_config


def skill_label(skill: str) -> str:
    return load_json_config("skill_display_names.json").get(skill) or skill.title()


def education_level_label(level: str) -> str:
    return load_json_config("education_levels.json")["level_names"].get(level, level.title())
