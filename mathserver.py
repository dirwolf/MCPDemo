from mcp.server.fastmcp import FastMCP
mcp=FastMCP("Math")

@mcp.tool()
def add(a:int,b:int)->int:
    """
    Sum the two numbers
    """
    return a+b

@mcp.tool()
def multiply(a:int,b:int)->int:
    """Multiply two numbers
    """
    return a*b

# Uses standard input/output to recieve and responf to tool function calls

if __name__ == "__main__":
    mcp.run(transport="stdio")