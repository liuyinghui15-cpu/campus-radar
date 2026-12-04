class ExtractionUnavailableError(RuntimeError):
    """No configured model service or the service could not be reached."""


class ExtractionValidationError(ValueError):
    """The model response is malformed or fails evidence/business checks."""
