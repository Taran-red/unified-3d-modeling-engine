"""python -m blender_mcp.mcp_server: starts unified_3d_modeling_engine.mcp_server."""
import runpy

if __name__ == "__main__":
    runpy.run_module("unified_3d_modeling_engine.mcp_server", run_name="__main__", alter_sys=True)
