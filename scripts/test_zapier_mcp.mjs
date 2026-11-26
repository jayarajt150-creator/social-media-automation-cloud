import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StreamableHTTPClientTransport } from "@modelcontextprotocol/sdk/client/streamableHttp.js";

const token = process.env.ZAPIER_MCP_TOKEN;

if (!token) {
  console.error("Missing required secret: ZAPIER_MCP_TOKEN");
  process.exit(1);
}

const endpoint = new URL("https://mcp.zapier.com/api/v1/connect");
endpoint.searchParams.set("token", token);

const client = new Client({
  name: "github-actions-connection-test",
  version: "1.0.0",
});

try {
  const transport = new StreamableHTTPClientTransport(endpoint);
  await client.connect(transport);

  const result = await client.listTools();
  const toolNames = (result.tools ?? []).map((tool) => tool.name);

  console.log("Zapier MCP connection and authentication succeeded.");
  console.log(`Available tools: ${toolNames.length}`);
  for (const name of toolNames) {
    console.log(`- ${name}`);
  }

  console.log("Safety check: no publishing actions were executed.");
} catch (error) {
  // Do not print request URLs or raw transport details: they may contain credentials.
  const message = String(error?.message ?? error)
    .split(token).join("[REDACTED]")
    .replace(/https:\/\/mcp\.zapier\.com\/[^\s]*/g, "[Zapier MCP endpoint redacted]");
  console.error("Zapier MCP connection test failed:", message);
  process.exitCode = 1;
} finally {
  await client.close().catch(() => {});
}
