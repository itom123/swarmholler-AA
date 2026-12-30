from __future__ import annotations

from typing import NamedTuple

MiB = 1024 ** 2
GiB = 1024 ** 3


class Number(NamedTuple):
    key: str
    least: int
    most: int
    times: int = 1


NUMBERS = {
    "maxFileMiB": Number("upload_max_bytes", 1, 10240, MiB),
    "quotaGiB": Number("user_quota_bytes", 1, 10240, GiB),
    "inviteDays": Number("invite_ttl_hours", 1, 365, 24),
    "resetMinutes": Number("reset_ttl_minutes", 5, 10080),
    "softDeleteDays": Number("delete_grace_days", 0, 365),
    "rejectCooldownDays": Number("reject_cooldown_days", 0, 365),
    "workerConcurrency": Number("worker_concurrency", 1, 4),
}
SWITCHES = {"registrationOpen": "registration_open", "emailVerification": "email_verification", "llmEnabled": "llm_enabled"}


def checked(asked: dict) -> dict[str, int | bool]:
    changes: dict[str, int | bool] = {}
    for name, value in asked.items():
        if name in SWITCHES:
            if not isinstance(value, bool):
                raise ValueError("A switch is on or off.")
            changes[SWITCHES[name]] = value
        elif name in NUMBERS:
            number = NUMBERS[name]
            if isinstance(value, bool) or not isinstance(value, int) or not number.least <= value <= number.most:
                raise ValueError(f"Enter a number from {number.least} to {number.most}.")
            changes[number.key] = value * number.times
        else:
            raise ValueError("This setting is not known.")
    if not changes:
        raise ValueError("No settings were supplied.")
    return changes
