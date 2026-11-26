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

  const inspectNames = new Set([
    "discover_zapier_actions",
    "inspect_zapier_actions",
    "enable_zapier_action",
    "execute_zapier_write_action",
  ]);
  for (const tool of (result.tools ?? []).filter((item) => inspectNames.has(item.name))) {
    console.log(`\\n--- Schema: ${tool.name} ---`);
    console.log(JSON.stringify({
      description: tool.description,
      inputSchema: tool.inputSchema,
    }, null, 2));
  }

  // Read-only discovery: inspect enabled apps, then search for the two target apps.
  for (const [toolName, args] of [
    ["inspect_zapier_actions", {}],
    ["discover_zapier_actions", { app: "LinkedIn" }],
    ["discover_zapier_actions", { app: "Instagram for Business" }],
  ]) {
    console.log(`\\n--- Read-only result: ${toolName} ${JSON.stringify(args)} ---`);
    const response = await client.callTool({ name: toolName, arguments: args });
    for (const item of (response.content ?? [])) {
      if (item.type === "text") console.log(item.text);
      else console.log(JSON.stringify({ type: item.type }));
    }
    if (response.isError) {
      console.error(`Read-only call failed: ${toolName}`);
      process.exitCode = 1;
      break;
    }
  }

  console.log("\\nSafety check: discovery only; no actions were enabled or executed.");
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
