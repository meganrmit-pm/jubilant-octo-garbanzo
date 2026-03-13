# MCP server setup

This project includes a preconfigured Cursor MCP file at `.cursor/mcp.json`
for:

- Amplitude (user data)
- Jira (tickets and sprints)
- Figma (designs and prototypes)
- Braze (requires API key + base URL)
- Knowledge (local docs in `Knowledge/`)

## One-time Braze setup

1. Install `uv` if needed:

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

2. In Braze, create a dedicated read-only API key and copy:
   - API key identifier
   - Workspace REST base URL (for example: `https://your-workspace.braze.com`)

3. Open `.cursor/mcp.json` and replace:
   - `BRAZE_API_KEY`
   - `BRAZE_BASE_URL`

4. Restart Cursor.

## Verify in Cursor

1. Open **Settings -> Tools and Integrations -> MCP Tools**.
2. Confirm all servers are connected.
3. Run a quick check prompt, for example:
   - "What are my available Braze functions?"
