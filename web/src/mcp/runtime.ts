// The MCP app's cloud transport, for the code both editors share: undefined
// outside an MCP app. The transport itself (cloudRuntime.ts) loads with the MCP
// entry only, so this file imports nothing but its type.
import type { McpCloudRuntime } from './cloudRuntime';

export type { McpCloudRuntime };

let activeRuntime: McpCloudRuntime | undefined;
export function getMcpRuntime(): McpCloudRuntime | undefined { return activeRuntime; }
export function installMcpRuntime(runtime: McpCloudRuntime | undefined): void { activeRuntime = runtime; }
