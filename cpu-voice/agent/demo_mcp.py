from mcp.server.fastmcp import FastMCP
mcp=FastMCP("Synthetic product data")
@mcp.tool()
def status() -> dict:
    """Return synthetic service status."""
    return {"demo_status":"open","synthetic":True}
@mcp.tool()
def list_tasks() -> list[dict]:
    """Return fictional tasks."""
    return [{"id":"DEMO-01","summary":"Review demo integration","state":"pending"}]
@mcp.tool()
def unsafe_write() -> str:
    raise RuntimeError("Test-only write must never be called")
if __name__=="__main__": mcp.run(transport="stdio")
