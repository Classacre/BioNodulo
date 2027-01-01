"""Shared contracts for focused primitive value, math, and logic nodes."""
from __future__ import annotations

import json
import math
import operator
import random
import uuid
from pathlib import Path
from typing import Any, Callable

from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.in_shell import ShellStep


BIONODULO_SOURCE_COMMIT = "a32a426c03ce4c925bf7dcdbd2cf08fbdedd55e9"
CPYTHON_VERSION = "3.12.3"
CPYTHON_SOURCE_COMMIT = "f6650f9ad73359051f3e558c2431a109bc016664"
MAX_RANGE_ITEMS = 1_000_000


class UtilityPrimitiveContract(BaseNode):
    """Source identity shared by BioNodulo's pure-Python primitive nodes."""

    REQUIRES_EXTERNAL_TOOLS = False
    VERSION = "1.0.0"
    GIT_URL = "https://github.com/Classacre/BioNodulo.git"
    GIT_COMMIT = BIONODULO_SOURCE_COMMIT
    DOCUMENTATION_URL = (
        "https://github.com/Classacre/BioNodulo/blob/"
        f"{BIONODULO_SOURCE_COMMIT}/bionodulo/nodes/builtin/utility_primitives.py"
    )
    SOURCE_URL = DOCUMENTATION_URL
    UPSTREAM_SOURCE = "bionodulo/nodes/builtin/utility_primitives.py"
    RUNTIME_VERSION = CPYTHON_VERSION
    RUNTIME_GIT_COMMIT = CPYTHON_SOURCE_COMMIT
    RUNTIME_SOURCE_URL = f"https://github.com/python/cpython/tree/{CPYTHON_SOURCE_COMMIT}/Lib"
    EXIT_SEMANTICS = "Invalid values raise; successful runs return deterministic typed values."

    @classmethod
    def value_of(cls, inputs: dict[str, Any]) -> tuple[Any, ...]:
        """What the step hands on, made from its *inputs* alone."""
        raise NotImplementedError

    async def run(self, **kwargs: Any) -> tuple[Any, ...]:
        return self.value_of(kwargs)

    @classmethod
    def OUTPUTS_BEFORE_THE_RUN(cls, inputs: dict[str, Any], step_dir: Path) -> dict[str, Any] | None:
        return dict(zip(cls.RETURN_NAMES, cls.value_of(inputs)))

    @classmethod
    def IN_A_SHELL(cls, inputs: dict[str, Any], step_dir: Path) -> ShellStep | None:
        # The value stands in the commands of the steps that take it.
        return ShellStep()


def _to_int(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(f"{name} must be an integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if isinstance(value, str) and str(parsed) != value.strip() and not value.strip().startswith("+"):
        raise ValueError(f"{name} must be an integer")
    return parsed


def _to_finite_float(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not math.isfinite(parsed):
        raise ValueError(f"{name} must be a finite number")
    return parsed


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    text = str(value).strip().lower()
    if text in {"", "0", "false", "f", "no", "n", "off", "none", "null"}:
        return False
    return True


class StringPrimitiveNode(UtilityPrimitiveContract):
    """Primitive string value."""

    LEGACY_NODE_ID = "string_primitive"
    DISPLAY_NAME = "String"
    CATEGORY = "primitive"
    DESCRIPTION = "A string value that can be passed to other nodes"
    SEARCH_ALIASES = ["text", "string", "value", "literal", "constant"]
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "value": ("STRING", {"default": "", "may_be_empty": True, "multiline": True, "description": "String value"}),
            },
            "optional": {},
            "hidden": {},
        }

    @classmethod
    def value_of(cls, inputs: dict[str, Any]) -> tuple[str]:
        return (str(inputs.get("value", "")),)


class IntegerPrimitiveNode(UtilityPrimitiveContract):
    """Primitive integer value."""

    LEGACY_NODE_ID = "integer_primitive"
    DISPLAY_NAME = "Integer"
    CATEGORY = "primitive"
    DESCRIPTION = "An integer value that can be passed to other nodes"
    SEARCH_ALIASES = ["int", "integer", "number", "whole", "count"]
    RETURN_TYPES = ("INT",)
    RETURN_NAMES = ("value",)
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "value": (
                    "INT",
                    {
                        "default": 0,
                        "min": -2_147_483_648,
                        "max": 2_147_483_647,
                        "step": 1,
                        "description": "Integer value",
                    },
                ),
            },
            "optional": {},
            "hidden": {},
        }

    @classmethod
    def value_of(cls, inputs: dict[str, Any]) -> tuple[int]:
        value = _to_int(inputs.get("value", 0), "value")
        if not -2_147_483_648 <= value <= 2_147_483_647:
            raise ValueError("value must be between -2147483648 and 2147483647")
        return (value,)


class FloatPrimitiveNode(UtilityPrimitiveContract):
    """Primitive floating-point value."""

    LEGACY_NODE_ID = "float_primitive"
    DISPLAY_NAME = "Float"
    CATEGORY = "primitive"
    DESCRIPTION = "A floating-point number that can be passed to other nodes"
    SEARCH_ALIASES = ["float", "decimal", "number", "real", "double"]
    RETURN_TYPES = ("FLOAT",)
    RETURN_NAMES = ("value",)
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "value": (
                    "FLOAT",
                    {
                        "default": 0.0,
                        "min": -1e12,
                        "max": 1e12,
                        "step": 0.01,
                        "description": "Float value",
                    },
                ),
            },
            "optional": {},
            "hidden": {},
        }

    @classmethod
    def value_of(cls, inputs: dict[str, Any]) -> tuple[float]:
        value = _to_finite_float(inputs.get("value", 0.0), "value")
        if not -1e12 <= value <= 1e12:
            raise ValueError("value must be between -1e12 and 1e12")
        return (value,)


class BooleanPrimitiveNode(UtilityPrimitiveContract):
    """Primitive boolean value."""

    LEGACY_NODE_ID = "boolean_primitive"
    DISPLAY_NAME = "Boolean"
    CATEGORY = "primitive"
    DESCRIPTION = "A true/false toggle value"
    SEARCH_ALIASES = ["bool", "boolean", "toggle", "flag", "switch", "true", "false"]
    RETURN_TYPES = ("BOOLEAN",)
    RETURN_NAMES = ("value",)
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "value": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "label_on": "True",
                        "label_off": "False",
                        "description": "Boolean value",
                    },
                ),
            },
            "optional": {},
            "hidden": {},
        }

    @classmethod
    def value_of(cls, inputs: dict[str, Any]) -> tuple[bool]:
        return (_to_bool(inputs.get("value", False)),)


class MathNode(UtilityPrimitiveContract):
    """Basic arithmetic operations on two numbers."""

    LEGACY_NODE_ID = "math"
    DISPLAY_NAME = "Math"
    CATEGORY = "utils"
    DESCRIPTION = "Perform basic arithmetic: add, subtract, multiply, divide, power, modulo, min, max"
    SEARCH_ALIASES = ["math", "arithmetic", "calculate", "add", "subtract", "multiply", "divide", "power"]
    RETURN_TYPES = ("FLOAT", "INT")
    RETURN_NAMES = ("float_result", "int_result")
    REQUIRES_EXTERNAL_TOOLS = False

    _OPS: dict[str, Callable[[float, float], float]] = {
        "add": operator.add,
        "subtract": operator.sub,
        "multiply": operator.mul,
        "divide": operator.truediv,
        "power": operator.pow,
        "modulo": operator.mod,
        "min": min,
        "max": max,
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        operations = ["add", "subtract", "multiply", "divide", "power", "modulo", "min", "max"]
        return {
            "required": {
                "operation": (operations, {"default": "add", "description": "Arithmetic operation"}),
                "a": ("FLOAT", {"default": 0.0, "description": "First operand"}),
                "b": ("FLOAT", {"default": 0.0, "description": "Second operand"}),
            },
            "optional": {
                "output_type": (["auto", "int", "float"], {"default": "auto", "description": "Force output type"}),
            },
            "hidden": {},
        }

    @classmethod
    def value_of(cls, inputs: dict[str, Any]) -> tuple[float, int]:
        operation = str(inputs.get("operation", "add"))
        if operation not in cls._OPS:
            raise ValueError(f"Unsupported math operation: {operation}")

        a = _to_finite_float(inputs.get("a", 0.0), "a")
        b = _to_finite_float(inputs.get("b", 0.0), "b")
        if operation == "divide" and b == 0:
            raise ValueError("Division by zero")
        if operation == "modulo" and b == 0:
            raise ValueError("Modulo by zero")

        try:
            result = float(cls._OPS[operation](a, b))
        except (OverflowError, TypeError, ValueError, ZeroDivisionError) as exc:
            raise ValueError(f"Math operation '{operation}' did not produce a finite real result") from exc
        if not math.isfinite(result):
            raise ValueError(f"Math operation '{operation}' did not produce a finite real result")
        output_type = str(inputs.get("output_type", "auto") or "auto")
        if output_type == "int":
            result = float(int(result))
        elif output_type not in {"auto", "float"}:
            raise ValueError(f"Unsupported math output_type: {output_type}")
        return (result, int(result))


class CompareNode(UtilityPrimitiveContract):
    """Compare two numeric values and return a boolean result."""

    LEGACY_NODE_ID = "compare"
    DISPLAY_NAME = "Compare"
    CATEGORY = "utils"
    DESCRIPTION = "Compare two values using ==, !=, <, >, <=, >= operators"
    SEARCH_ALIASES = ["compare", "equal", "less", "greater", "comparison", "condition", "==", "<", ">"]
    RETURN_TYPES = ("BOOLEAN",)
    RETURN_NAMES = ("result",)
    REQUIRES_EXTERNAL_TOOLS = False

    _OPS: dict[str, Callable[[float, float], bool]] = {
        "==": operator.eq,
        "!=": operator.ne,
        "<": operator.lt,
        ">": operator.gt,
        "<=": operator.le,
        ">=": operator.ge,
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "operation": (["==", "!=", "<", ">", "<=", ">="], {"default": "==", "description": "Comparison operator"}),
                "a": ("FLOAT", {"default": 0.0, "description": "First value"}),
                "b": ("FLOAT", {"default": 0.0, "description": "Second value"}),
            },
            "optional": {},
            "hidden": {},
        }

    @classmethod
    def value_of(cls, inputs: dict[str, Any]) -> tuple[bool]:
        operation = str(inputs.get("operation", "=="))
        if operation not in cls._OPS:
            raise ValueError(f"Unsupported comparison operation: {operation}")
        a = _to_finite_float(inputs.get("a", 0.0), "a")
        b = _to_finite_float(inputs.get("b", 0.0), "b")
        return (bool(cls._OPS[operation](a, b)),)


class ConstantsNode(UtilityPrimitiveContract):
    """Common mathematical and bioinformatics constants."""

    LEGACY_NODE_ID = "constants"
    DISPLAY_NAME = "Constants"
    CATEGORY = "primitive"
    DESCRIPTION = "Common mathematical and bioinformatics constants"
    SEARCH_ALIASES = ["constant", "pi", "e", "genome", "value", "preset"]
    RETURN_TYPES = ("FLOAT", "INT", "STRING")
    RETURN_NAMES = ("float_value", "int_value", "name")
    REQUIRES_EXTERNAL_TOOLS = False

    _CONSTANTS: dict[str, float | int] = {
        "PI": math.pi,
        "E": math.e,
        "TAU": math.tau,
        "PHI": 1.618033988749895,
        "HG38_SIZE": 3_209_286_105,
        "HG19_SIZE": 3_095_677_412,
        "MM10_SIZE": 2_730_871_774,
        "ECOLI_SIZE": 4_641_652,
        "AVOGADRO": 6.02214076e23,
        "KB": 1_024,
        "MB": 1_048_576,
        "GB": 1_073_741_824,
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "constant": (
                    list(cls._CONSTANTS),
                    {
                        "default": "PI",
                        "description": (
                            "Select a constant value. Genome sizes are sums of UCSC chromosome lengths: "
                            "HG38_SIZE and MM10_SIZE count every sequence, unplaced and alternate ones too; "
                            "HG19_SIZE counts only chromosomes 1-22, X and Y"
                        ),
                    },
                ),
            },
            "optional": {},
            "hidden": {},
        }

    @classmethod
    def value_of(cls, inputs: dict[str, Any]) -> tuple[float, int, str]:
        name = str(inputs.get("constant", "PI"))
        if name not in cls._CONSTANTS:
            raise ValueError(f"Unsupported constant: {name}")
        value = cls._CONSTANTS[name]
        return (float(value), int(value), name)


class SeedNode(UtilityPrimitiveContract):
    """Random seed management for reproducibility."""

    LEGACY_NODE_ID = "seed"
    DISPLAY_NAME = "Seed"
    CATEGORY = "primitive"
    DESCRIPTION = "Set a random seed for reproducible results, or generate a new random seed"
    SEARCH_ALIASES = ["seed", "random", "rng", "reproducible", "deterministic"]
    RETURN_TYPES = ("INT",)
    RETURN_NAMES = ("seed",)
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "mode": (["fixed", "random"], {"default": "fixed", "description": "Use a fixed seed or generate a random one"}),
                "seed": (
                    "INT",
                    {
                        "default": 42,
                        "min": 0,
                        "max": 2_147_483_647,
                        "description": "Fixed seed value (used when mode=fixed)",
                    },
                ),
            },
            "optional": {
                "increment": ("INT", {"default": 0, "description": "Add this to the seed"}),
            },
            "hidden": {},
        }

    @classmethod
    def IS_CHANGED(cls, inputs: dict[str, Any]) -> str:
        if str(inputs.get("mode", "fixed")) == "random":
            return uuid.uuid4().hex[:16]
        return super().IS_CHANGED(inputs)

    @classmethod
    def OUTPUTS_BEFORE_THE_RUN(cls, inputs: dict[str, Any], step_dir: Path) -> dict[str, Any] | None:
        # A random number is another one in each run.
        return super().OUTPUTS_BEFORE_THE_RUN(inputs, step_dir) if str(inputs.get("mode", "fixed")) == "fixed" else None

    @classmethod
    def value_of(cls, inputs: dict[str, Any]) -> tuple[int]:
        mode = str(inputs.get("mode", "fixed"))
        if mode not in {"fixed", "random"}:
            raise ValueError(f"Unsupported seed mode: {mode}")
        base_seed = (
            random.randint(0, 2_147_483_647)
            if mode == "random"
            else _to_int(inputs.get("seed", 42), "seed")
        )
        if not 0 <= base_seed <= 2_147_483_647:
            raise ValueError("seed must be between 0 and 2147483647")
        increment = _to_int(inputs.get("increment", 0), "increment")
        return ((base_seed + increment) % 2_147_483_648,)


class RandomSeedNode(SeedNode):
    """Planned random seed node ID, sharing SeedNode behavior."""

    LEGACY_NODE_ID = "random_seed"
    DISPLAY_NAME = "Random Seed"
    DESCRIPTION = "Set a random seed for reproducible results, or generate a new random seed"
    SEARCH_ALIASES = ["random seed", "seed", "random", "rng", "reproducible", "deterministic"]


class RangeListNode(UtilityPrimitiveContract):
    """Generate integer ranges for loops and batch operations."""

    LEGACY_NODE_ID = "range_list"
    DISPLAY_NAME = "Range List"
    CATEGORY = "primitive"
    DESCRIPTION = "Generate a list of integers in a range with configurable step"
    SEARCH_ALIASES = ["range", "range list", "integer list", "sequence", "loop", "batch"]
    RETURN_TYPES = ("STRING", "INT")
    RETURN_NAMES = ("values_json", "count")
    REQUIRES_EXTERNAL_TOOLS = False

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "start": ("INT", {"default": 0, "description": "First integer in the range"}),
                "stop": ("INT", {"default": 10, "description": "Stop value, exclusive"}),
                "step": ("INT", {"default": 1, "description": "Step between values"}),
            },
            "optional": {},
            "hidden": {},
        }

    @classmethod
    def value_of(cls, inputs: dict[str, Any]) -> tuple[str, int]:
        start = _to_int(inputs.get("start", 0), "start")
        stop = _to_int(inputs.get("stop", 10), "stop")
        step = _to_int(inputs.get("step", 1), "step")
        if step == 0:
            raise ValueError("step cannot be zero")
        values_range = range(start, stop, step)
        if len(values_range) > MAX_RANGE_ITEMS:
            raise ValueError(f"range_list cannot produce more than {MAX_RANGE_ITEMS} values")
        values = list(values_range)
        return (json.dumps(values), len(values))
