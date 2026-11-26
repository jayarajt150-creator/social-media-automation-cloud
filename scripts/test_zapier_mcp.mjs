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

  // Print the exact read-only discovery/inspection tool schemas before requesting action fields.
  for (const name of ["discover_zapier_actions", "inspect_zapier_actions"]) {
    const tool = (result.tools ?? []).find((item) => item.name === name);
    if (!tool) throw new Error(`${name} is unavailable.`);
    console.log(`\\n--- Input schema for ${name} ---`);
    console.log(JSON.stringify(tool.inputSchema, null, 2));
  }

  // Print the generic Zapier execution schemas before any action can be executed.
  for (const name of ["execute_zapier_read_action", "execute_zapier_write_action"]) {
    const tool = (result.tools ?? []).find((item) => item.name === name);
    if (!tool) throw new Error(`${name} is unavailable.`);
    console.log(`\\n--- Input schema for ${name} ---`);
    console.log(JSON.stringify(tool.inputSchema, null, 2));
  }

  // Inspect exact action schemas using collision-safe tool_name filters. Read-only.
  for (const [selected_api, tool_name, label] of [
    ["LinkedInCLIAPI", "linkedin_create_share_update", "LinkedIn personal profile share"],
    ["InstagramBusinessCLIAPI", "instagram_for_business_publish_photo_s", "Instagram carousel publishing"],
  ]) {
    const response = await client.callTool({
      name: "inspect_zapier_actions",
      arguments: { selected_api, tool_name },
    });
    printToolText(response, `Input fields for ${label}`);
  }

  // Resolve the Instagram account dropdown options without executing the publishing action.
  const accountOptions = await client.callTool({
    name: "inspect_zapier_actions",
    arguments: {
      selected_api: "InstagramBusinessCLIAPI",
      tool_name: "instagram_for_business_publish_photo_s",
      enum_property: "instagramPageId",
    },
  });
  printToolText(accountOptions, "Available Instagram Business account options");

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
