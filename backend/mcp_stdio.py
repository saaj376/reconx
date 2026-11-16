"""Absolute-path STDIO entry point for MCP hosts that do not support a working directory."""
from app.mcp_server.server import main

if __name__=='__main__':
    main()
