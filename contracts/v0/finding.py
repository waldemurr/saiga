"""Compatibility shim: Finding/Span models mirroring contracts/v0/finding.schema.json."""

from pydantic import BaseModel, Field

from contracts.types import Finding  # re-export for callers


class Span(BaseModel):
    """Character-offset locator into the original text part."""

    start: int = Field(ge=0)
    end: int = Field(ge=0)


__all__ = ["Finding", "Span"]
