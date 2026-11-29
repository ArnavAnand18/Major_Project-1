"""Enums shared by database models and future request schemas."""

from enum import Enum


class ActorRole(str, Enum):
    MANUFACTURER = "manufacturer"
    DISTRIBUTOR = "distributor"
    VACCINATION_CENTRE = "vaccination_centre"
    ADMINISTRATOR = "administrator"


class CheckpointStage(str, Enum):
    MANUFACTURER_RELEASE = "manufacturer_release"
    DISTRIBUTOR_RECEIPT = "distributor_receipt"
    DISTRIBUTOR_DISPATCH = "distributor_dispatch"
    CENTRE_RECEIPT = "centre_receipt"


class CheckpointStatus(str, Enum):
    IN_RANGE = "in_range"
    OUT_OF_RANGE = "out_of_range"
    NOT_RECORDED = "not_recorded"


class ModelKind(str, Enum):
    ANOMALY_DETECTION = "anomaly_detection"
    DEMAND_FORECAST = "demand_forecast"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ReviewStatus(str, Enum):
    PENDING = "pending"
    REVIEWED = "reviewed"
    DISMISSED = "dismissed"


class RecommendationStatus(str, Enum):
    PROPOSED = "proposed"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class RecommendationDecision(str, Enum):
    APPROVED = "approved"
    REJECTED = "rejected"


class ExecutionMode(str, Enum):
    SERIAL = "serial"
    PARALLEL = "parallel"


class BenchmarkResult(str, Enum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
