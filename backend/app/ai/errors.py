"""Errors shared by all model providers."""


class LLMError(Exception):
    """The model provider is unreachable, misconfigured, or failed technically."""
