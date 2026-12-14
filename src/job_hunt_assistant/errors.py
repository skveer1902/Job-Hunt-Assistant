"""Exceptions raised by the job hunt tools.

Every error a user (or Claude) can act on is a ``JobHuntError``. The MCP
server turns these into clear tool errors instead of stack traces.
"""


class JobHuntError(Exception):
    """Base class for expected, user-facing errors."""


class ConfigError(JobHuntError):
    """A setting is missing or invalid (for example no CV file or API key)."""


class InvalidInputError(JobHuntError):
    """A tool was called with arguments that make no sense."""


class FetchError(JobHuntError):
    """A job posting could not be downloaded or parsed."""


class NotFoundError(JobHuntError):
    """A record (application, draft) does not exist."""
