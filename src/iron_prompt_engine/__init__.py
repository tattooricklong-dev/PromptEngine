"""
Iron Prompt Engine - Deterministic, Reality-Grounded Middleware.
Zero external pip dependencies. Pure Python standard library.
"""

__version__ = "1.0.0"

from .compiler import (
    ExecutionCompiler,
    InputValidator,
    PipelineValidationError,
    ReviewFocus,
    SpecificationProfile,
    compiler,
)
from .telemetry import SysStalkerTelemetry
from .client import ModelInferenceClient
from .domain_base import BaseDomainGate, BaseDomainProbe, BaseDomainContract
from .sterile_supply_probe import SterileSupplyCompiler, SterileSupplyGate, SterileSupplyProbe
from .exporters import TableParser, PurchaseOrderExporter
from .sandbox import (
    ActiveProcessLimitPolicy,
    BoundaryBridgeError,
    CpuThrottlePolicy,
    JobConfiguration,
    JobPolicy,
    JobSupervisor,
    JobTelemetrySnapshot,
    JobTimeLimitPolicy,
    KillOnClosePolicy,
    MemoryLimitPolicy,
    NativeProcessContext,
    SafeJobHandle,
    SandboxedExecutionResult,
    StreamTarget,
    create_standard_sandbox,
)

__all__ = [
    "ExecutionCompiler",
    "InputValidator",
    "PipelineValidationError",
    "ReviewFocus",
    "SpecificationProfile",
    "compiler",
    "SysStalkerTelemetry",
    "ModelInferenceClient",
    "BaseDomainGate",
    "BaseDomainProbe",
    "BaseDomainContract",
    "SterileSupplyCompiler",
    "SterileSupplyGate",
    "SterileSupplyProbe",
    "TableParser",
    "PurchaseOrderExporter",
    "ActiveProcessLimitPolicy",
    "BoundaryBridgeError",
    "CpuThrottlePolicy",
    "JobConfiguration",
    "JobPolicy",
    "JobSupervisor",
    "JobTelemetrySnapshot",
    "JobTimeLimitPolicy",
    "KillOnClosePolicy",
    "MemoryLimitPolicy",
    "NativeProcessContext",
    "SafeJobHandle",
    "SandboxedExecutionResult",
    "StreamTarget",
    "create_standard_sandbox",
    # Consumer compiler and IPC auditing modules
    "ConsumerCompiler",
    "DomainCategory",
    "DomainScaffold",
    "RulesetState",
    "SchemaValidationError",
    "AuditSink",
    "AuditRecord",
]

from .consumer_compiler import (
    ConsumerCompiler,
    DomainCategory,
    DomainScaffold,
    RulesetState,
    SchemaValidationError,
)
from .audit_sink import AuditSink, AuditRecord
