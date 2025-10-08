class SubscriptionError(RuntimeError):
    """Base error raised by subscription component."""


class SubscriptionFetchError(SubscriptionError):
    """Raised when pulling remote subscription content fails."""


class SubscriptionParseError(SubscriptionError):
    """Raised when parsing subscription payload fails."""


class SelectionError(RuntimeError):
    """Raised when selecting desired nodes fails."""
