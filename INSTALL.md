# Adding the Teams tools to leave-assistant

1. Copy the folders into the project root, keeping the layout:
   `leave_assistant/` (4 new files, replaces your root-level `teams_store.py`), `sample_exports/`, `tests/test_teams_assistant.py`, `flows/`, `docs/`, `.vscode/mcp.json`, `.env.example`.
2. Delete the old root-level `teams_store.py` (it has the pasted-chat bug).
3. Add the two lines in `requirements-teams.txt` to `requirements.txt`, and the lines in `gitignore-additions.txt` to `.gitignore`.
4. Pick one:
   - Stand-alone: use `.vscode/mcp.json` as it is. It starts `leave_assistant/teams_server.py`.
   - Inside your existing server: in `leave_assistant/server.py` add
     `from leave_assistant.teams_tools import register` and `register(mcp)` (use `register(mcp, prefix="teams_")` if tool names clash).
5. Run the tests: `python -m unittest tests.test_teams_assistant`
6. Fix the folder name: VS Code reads `.vscode/mcp.json`, not `vscode/mcp.json`.
