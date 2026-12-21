from dataclasses import dataclass

from app.core.exceptions import CommerceError
from app.core.logging import correlation_id, logger


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    category: str
    error_code: str | None = None
    safe_message: str = ""
    required_action: str | None = None
    details: tuple[tuple[str, int | str | None], ...] = ()
    status: int = 409

    @property
    def allowed(self) -> bool:
        return self.error_code is None

    def enforce(self, operation: str) -> None:
        logger.info(
            "policy_decision",
            extra={
                "request_id": correlation_id.get(),
                "operation": operation,
                "policy_category": self.category,
                "decision": "allow" if self.allowed else "deny",
                "error_code": self.error_code,
            },
        )
        if self.error_code is not None:
            raise CommerceError(
                self.status,
                self.error_code,
                self.safe_message,
                required_action=self.required_action,
                details=dict(self.details),
                policy_category=self.category,
            )
