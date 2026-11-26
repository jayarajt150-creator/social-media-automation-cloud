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
  version: "1.1.0",
});

function printToolText(response, label) {
  console.log(`\\n--- ${label} ---`);
  for (const item of (response.content ?? [])) {
    if (item.type === "text") console.log(item.text);
    else console.log(JSON.stringify({ type: item.type }));
  }
  if (response.isError) throw new Error(`Read-only inspection failed: ${label}`);
}

try {
  const transport = new StreamableHTTPClientTransport(endpoint);
  await client.connect(transport);

  const result = await client.listTools();
  const toolNames = (result.tools ?? []).map((tool) => tool.name);

  console.log("Zapier MCP connection and authentication succeeded.");
  console.log(`Available tools: ${toolNames.length}`);

  // Inspect only the connected app action catalogues and schemas. No action is enabled or executed.
  const inspectTool = (result.tools ?? []).find((tool) => tool.name === "inspect_zapier_actions");
  if (!inspectTool) throw new Error("inspect_zapier_actions is unavailable.");

  for (const selected_api of ["LinkedInCLIAPI", "InstagramBusinessCLIAPI"]) {
    const response = await client.callTool({
      name: "inspect_zapier_actions",
      arguments: { selected_api },
    });
    printToolText(response, `Action catalogue for ${selected_api === "LinkedInCLIAPI" ? "LinkedIn" : "Instagram for Business"}`);
  }

  // Inspect input fields for the two intended publishing actions. These calls are read-only.
  for (const [selected_api, action_key, label] of [
    ["LinkedInCLIAPI", "share", "LinkedIn personal profile share"],
    ["InstagramBusinessCLIAPI", "publish_media_v2", "Instagram carousel publishing"],
  ]) {
    const response = await client.callTool({
      name: "inspect_zapier_actions",
      arguments: { selected_api, action_key },
    });
    printToolText(response, `Required fields for ${label}`);
  }

  console.log("\\nSafety check: read-only action inspection only; no actions were enabled or executed.");
} catch (error) {
  // Do not print request URLs or raw transport details: they may contain credentials.
  const message = String(error?.message ?? error)
    .split(token).join("[REDACTED]")
    .replaceAll("https://mcp.zapier.com/", "[Zapier MCP endpoint redacted]/");
  console.error("Zapier MCP inspection failed:", message);
  process.exitCode = 1;
} finally {
  await client.close().catch(() => {});
}
