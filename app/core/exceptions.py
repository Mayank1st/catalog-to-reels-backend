"""What can go wrong, in the app's own words. api/errors.py turns the first group into HTTP replies."""


class AppError(Exception):
    """A person asked for something that cannot be done. The message is shown to them."""


class LoginNeeded(AppError):
    pass


class NotFound(AppError):
    def __init__(self, message: str = "Not found"):
        super().__init__(message)


class Conflict(AppError):
    """Not now: something else is running, or this was already decided."""


class Invalid(AppError):
    """What was sent cannot be used."""


# ---------- AI calls ----------

class NotRun(Exception):
    """The provider refused before doing any work, so the units go back."""

    def __init__(self, message: str, retry_after: float | None = None, final: bool = False):
        super().__init__(message)
        self.retry_after = retry_after  # seconds, if the provider said how long to wait
        self.final = final  # True: trying again would not help


class BadResponse(Exception):
    """The provider answered, but not with something we can use. The units are spent."""


class CallFailed(Exception):
    """Every allowed attempt failed. The caller picks the visible fallback."""
