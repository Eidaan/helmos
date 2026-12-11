"""Helmos for AI assistants: an MCP server that reads through the API and proposes, never acts.

An assistant (Claude Desktop, Claude Code or any MCP client) signs in as a person and sees
what that person may see. Anything that would change the books becomes a proposal in that
person's inbox; it runs only when someone approves it there, and the usual approval rules
still apply on top.
"""
