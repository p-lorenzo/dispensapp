class ImportFailure(Exception):
    """Permanent failure for this link. The message is shown to the user, in Italian."""


class Unavailable(Exception):
    """A backing service is down: keep the job and try again later."""
