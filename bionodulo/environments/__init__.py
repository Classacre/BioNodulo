"""BioNodulo environment management package.

Provides manifest-based per-workflow environment generation
using pixi for reproducible, isolated bioinformatics tool environments.
"""
from bionodulo.environments.manifest import (
    WorkflowEnvironmentPlan,
    get_environment_plan_id,
    get_env_dir,
    get_env_id,
    is_env_ready,
    workflow_to_environment_plan,
    workflow_to_packages,
)

__all__ = [
    "WorkflowEnvironmentPlan",
    "get_environment_plan_id",
    "get_env_dir",
    "get_env_id",
    "is_env_ready",
    "workflow_to_environment_plan",
    "workflow_to_packages",
]
