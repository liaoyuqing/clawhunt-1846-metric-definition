from __future__ import annotations


class DomainError(Exception):
    """An error that maps to a documented API response."""

    status_code = 400
    code = "DOMAIN_ERROR"

    def __init__(self, message: str, *, code: str | None = None, extra: dict | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.extra = extra or {}

    def as_detail(self) -> dict:
        # "code" is always the error code; call-site context lives in "context"
        # so an extra such as {"code": <metric code>} can never shadow it.
        return {"code": self.code, "message": self.message, "context": dict(self.extra)}


class MetricNotFound(DomainError):
    status_code = 404
    code = "METRIC_NOT_FOUND"


class VersionNotFound(DomainError):
    status_code = 404
    code = "METRIC_VERSION_NOT_FOUND"


class CalcRefNotRegistered(DomainError):
    status_code = 422
    code = "CALC_REF_NOT_REGISTERED"


class CalcRefNotAllowed(DomainError):
    status_code = 422
    code = "CALC_REF_NOT_ALLOWED"


class ValidationFailed(DomainError):
    status_code = 422
    code = "METRIC_VALIDATION_FAILED"


class ChangeNoteRequired(DomainError):
    status_code = 422
    code = "CHANGE_NOTE_REQUIRED"


class AlreadyActive(DomainError):
    status_code = 409
    code = "ALREADY_ACTIVE"


class ActiveVersionConflict(DomainError):
    status_code = 409
    code = "ACTIVE_VERSION_CONFLICT"


class ScopeForbidden(DomainError):
    status_code = 403
    code = "DASH_SCOPE_FORBIDDEN"


class NotAuthenticated(DomainError):
    status_code = 401
    code = "NOT_AUTHENTICATED"


class PublishForbidden(DomainError):
    status_code = 403
    code = "METRIC_PUBLISH_FORBIDDEN"
