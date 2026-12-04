"""Evaluate the example delivery policy against normalized video metadata."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class PolicyOutcome:
    """The policy result used to save an intake decision."""

    ruleset: str
    status: Literal["ready", "needs_review"]
    reasons: tuple[str, ...]


def evaluate_delivery_policy(container: str, video_codec: str) -> PolicyOutcome:
    reasons = []
    if container != "mp4":
        reasons.append("Delivery requires an MP4 container.")
    if video_codec != "h264":
        reasons.append("Delivery requires H.264 video.")
    return PolicyOutcome(
        ruleset="web-delivery-v1",
        status="needs_review" if reasons else "ready",
        reasons=tuple(reasons),
    )
