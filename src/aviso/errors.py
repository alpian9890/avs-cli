"""Safe, user-facing application errors."""


class AvsError(Exception):
    exit_code = 1


class ConfigError(AvsError):
    exit_code = 2


class AuthenticationRequired(AvsError):
    exit_code = 3


class SessionExpired(AuthenticationRequired):
    """A missing/expired session that may be renewed before starting a task."""


class VerificationRequired(AvsError):
    exit_code = 4


class UnexpectedResponse(AvsError):
    pass


class NetworkError(AvsError):
    pass
