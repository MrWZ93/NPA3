#!/usr/bin/env python3
"""Launcher for NPA's MCP adapter, for AI clients that start a server by file path.

    <NPA venv>/bin/python /path/to/NPA3/npa_mcp.py

Works from any working directory. Same as `python -m api.mcp_adapter` run inside the NPA folder.
Needs the `mcp` package (pip install -r requirements-mcp.txt).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from api.mcp_adapter import main  # noqa: E402

if __name__ == "__main__":
    main()
