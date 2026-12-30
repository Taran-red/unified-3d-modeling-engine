"""Unified 3D Modeling Engine: verified IFC and STEP jobs in headless Blender + Bonsai, driven by an AI agent over MCP."""
import os

__version__ = "0.1.0"

for _k, _v in list(os.environ.items()):  # settings from before the project was renamed (2026-12-30)
    if _k.startswith("BLENDER_MCP_"):
        os.environ.setdefault("UNIFIED_3D_" + _k[len("BLENDER_MCP_"):], _v)
