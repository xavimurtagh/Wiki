"""Versioned prompt loader.

Prompts live as plain text files under prompts/ so they diff cleanly in git.
We compute a hash of the rendered prompt (template + inputs) for every run so
historical reproducibility is exact even after the template changes.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

PROMPTS_DIR = Path("prompts")
DEFAULT_VERSION = "v1"


@dataclass
class RenderedPrompt:
    text: str
    version: str
    prompt_hash: str


def render(
    *,
    title: str,
    editor: str,
    org: str | None,
    editor_history: str,
    edit_comment: str,
    removed_text: str,
    added_text: str,
    version: str = DEFAULT_VERSION,
) -> RenderedPrompt:
    template_path = PROMPTS_DIR / f"classify_removal_{version}.txt"
    template = template_path.read_text(encoding="utf-8")
    org_suffix = f" (organization tag: {org})" if org else ""
    text = template.format(
        title=title,
        editor=editor,
        org_suffix=org_suffix,
        editor_history=editor_history,
        edit_comment=edit_comment or "(empty)",
        removed_text=_clip(removed_text, 2000),
        added_text=_clip(added_text, 800),
    )
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return RenderedPrompt(text=text, version=version, prompt_hash=digest)


def _clip(s: str, max_chars: int) -> str:
    if len(s) <= max_chars:
        return s
    return s[:max_chars] + "\n[...truncated...]"
