class ExtractionUnavailableError(RuntimeError):
    """No configured model service or the service could not be reached."""


class ExtractionTimeoutError(ExtractionUnavailableError):
    """The configured model service exceeded its network timeout."""


class ExtractionValidationError(ValueError):
    """The model response is malformed or fails evidence/business checks."""
