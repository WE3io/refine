"""Jinja2 template loading and rendering for prompt templates.

Each profile contains Markdown files with {{ variable }} placeholders.
This module loads them once and renders them with the appropriate context
at each phase of the loop.
"""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, TemplateNotFound

from refine.errors import ProfileError


def create_template_env(profile_dir: Path) -> Environment:
    """Create a Jinja2 environment for a profile's template directory.

    Uses StrictUndefined so missing variables produce clear errors
    rather than silent empty strings.
    """
    return Environment(
        loader=FileSystemLoader(str(profile_dir)),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def render_template(
    env: Environment,
    template_name: str,
    profile_name: str,
    **variables: str,
) -> str:
    """Render a profile template with the given variables.

    Raises ProfileError with actionable detail if the template is missing
    or a required variable is not provided.
    """
    try:
        template = env.get_template(template_name)
    except TemplateNotFound:
        raise ProfileError(
            profile_name,
            f"Template file '{template_name}' not found in profile directory",
        )

    try:
        return template.render(**variables)
    except Exception as e:
        raise ProfileError(
            profile_name,
            f"Error rendering template '{template_name}': {e}",
        )
