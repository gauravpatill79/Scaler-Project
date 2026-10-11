from __future__ import annotations

from dataclasses import dataclass

from app.domain.exceptions import TemplateRenderError


@dataclass(frozen=True)
class EmailTemplate:
    subject: str
    body: str
    sensitive: bool = False

    def render(self, context: dict) -> tuple[str, str]:
        try:
            return self.subject.format(**context), self.body.format(**context)
        except KeyError as exc:
            raise TemplateRenderError(str(exc.args[0])) from exc
