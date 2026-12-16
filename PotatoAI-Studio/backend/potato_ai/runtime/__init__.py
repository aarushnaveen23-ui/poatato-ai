"""Local inference runtime package for Potato AI.

Keep ``manager`` as the real submodule name so callers and tests can patch
``potato_ai.runtime.manager`` members in the usual Python way.
"""
from .base import GenerationError, GenParams, LoadError, RuntimeError_, StreamDelta
from .manager import Loaded, ModelManager

__all__ = ["GenerationError", "GenParams", "LoadError", "Loaded", "ModelManager", "RuntimeError_", "StreamDelta"]
