"use client";

import { Eye, EyeOff } from "lucide-react";
import { useState } from "react";
import { API } from "@/lib/api";
import { CopyButton, Dialog, ghostButton, inputClass } from "./ui";

const TABS = ["MCP Inspector", "Cursor", "Claude Desktop"] as const;

function config(tab: (typeof TABS)[number], url: string, token: string): string {
  if (tab === "MCP Inspector")
    return `npx @modelcontextprotocol/inspector

Transport: Streamable HTTP
URL: ${url}
Header: Authorization: Bearer ${token}`;
  if (tab === "Cursor")
    return JSON.stringify(
      { mcpServers: { "twiggy-genie": { url, headers: { Authorization: `Bearer ${token}` } } } },
      null,
      2,
    );
  const insecure = url.startsWith("http://") ? ["--allow-http"] : [];
  return JSON.stringify(
    {
      mcpServers: {
        "twiggy-genie": {
          command: "npx",
          args: ["-y", "mcp-remote", url, "--header", "Authorization:${AUTH_HEADER}", ...insecure],
          env: { AUTH_HEADER: `Bearer ${token}` },
        },
      },
    },
    null,
    2,
  );
}

export default function McpModal({ token, onClose }: { token: string; onClose: () => void }) {
  const [reveal, setReveal] = useState(false);
  const [tab, setTab] = useState<(typeof TABS)[number]>("MCP Inspector");
  const url = `${API}/mcp`;
  const masked = `${token.slice(0, 6)}••••••••${token.slice(-4)}`;
  const shown = reveal ? token : masked;

  return (
    <Dialog title="Connect MCP" onClose={onClose}>
      <div className="space-y-4">
        <div>
          <p className="mb-1 text-xs text-slate-400">MCP server URL (Streamable HTTP)</p>
          <div className="flex gap-2">
            <input readOnly className={inputClass} value={url} aria-label="MCP server URL" />
            <CopyButton text={url} />
          </div>
        </div>
        <div>
          <p className="mb-1 text-xs text-slate-400">Your bearer token</p>
          <div className="flex gap-2">
            <input readOnly className={`${inputClass} font-mono`} value={shown} aria-label="Bearer token" />
            <button onClick={() => setReveal(!reveal)} className={ghostButton} aria-label={reveal ? "Hide token" : "Reveal token"}>
              {reveal ? <EyeOff size={14} /> : <Eye size={14} />}
            </button>
            <CopyButton text={token} />
          </div>
          <p className="mt-1 text-xs text-amber-300/80">
            This token lets a client order as you. Do not share it or show it on screen.
          </p>
        </div>
        <div>
          <div className="mb-2 flex gap-1">
            {TABS.map((t) => (
              <button
                key={t}
                onClick={() => setTab(t)}
                className={`rounded-lg px-3 py-1.5 text-xs ${tab === t ? "bg-[#FF5722] text-white" : "text-slate-400 hover:bg-slate-800"}`}
              >
                {t === "Cursor" ? "Cursor (.cursor/mcp.json)" : t}
              </button>
            ))}
          </div>
          <pre className="max-h-56 overflow-auto rounded-lg bg-slate-950 p-3 text-xs whitespace-pre-wrap break-all text-slate-300">
            {config(tab, url, shown)}
          </pre>
          <div className="mt-2">
            <CopyButton text={config(tab, url, token)} label="Copy config with token" />
          </div>
        </div>
      </div>
    </Dialog>
  );
}
