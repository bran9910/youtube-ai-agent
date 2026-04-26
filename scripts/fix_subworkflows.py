#!/usr/bin/env python3
"""
Fix sub-workflows: add Parse Input node + update references.
The issue: toolWorkflow DynamicTool passes args as JSON string, need to parse them.
"""
import json
import subprocess
import re
import time

N8N_URL = "http://localhost:5678"
API_KEY = "${N8N_API_KEY}"

# Sub-workflow IDs from previous run
SUB_WF_IDS = {
    "tool_list_videos": "bHzJAvwLhMMfWXmm",
    "tool_search_videos": "uz5P4UwFL2GRIB5H",
    "tool_get_raw_transcript": "tbyhRjqTblisn7mS",
    "tool_get_summary": "Ml2Ek4dxIlX1xHtx",
    "tool_compare_videos": "OS4g6fjx16qgwVpU",
    "tool_ingest_video": "bLo7JTkXILSEEZx0",
    "tool_analyze_frames": "DyPtAWlLXMnauRFX",
}

PARSE_CODE = """const raw = $('When Executed by Another Workflow').first().json.query;
const q = typeof raw === 'string' ? JSON.parse(raw || '{}') : (raw || {});
return [{ json: q }];"""

def api_get(path):
    cmd = ["curl", "-s", f"{N8N_URL}/api/v1{path}",
           "-H", f"X-N8N-API-KEY: {API_KEY}"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except:
        print(f"API GET error ({path}): {r.stdout[:300]}")
        return {}

def api_put(path, data):
    cmd = ["curl", "-s", "-X", "PUT", f"{N8N_URL}/api/v1{path}",
           "-H", f"X-N8N-API-KEY: {API_KEY}",
           "-H", "Content-Type: application/json",
           "-d", json.dumps(data)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    try:
        return json.loads(r.stdout)
    except:
        print(f"API PUT error ({path}): {r.stdout[:300]}")
        return {}

def psql_publish(wf_id):
    """Set activeVersionId after update."""
    result = subprocess.run(
        ["docker", "exec", "n8n-postgres", "psql", "-U", "n8n", "-d", "n8n",
         "-c", f"UPDATE workflow_entity SET \"activeVersionId\" = \"versionId\" WHERE id = '{wf_id}';"],
        capture_output=True, text=True
    )

def fix_references_in_str(s, from_ref, to_ref):
    return s.replace(from_ref, to_ref)

def fix_references(obj, replacements):
    """Apply all replacements recursively in obj."""
    if isinstance(obj, str):
        for old, new in replacements:
            obj = obj.replace(old, new)
        return obj
    elif isinstance(obj, dict):
        return {k: fix_references(v, replacements) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [fix_references(item, replacements) for item in obj]
    return obj

def fix_subworkflow(wf_name, wf_id):
    print(f"\nFixing {wf_name} ({wf_id})...")

    # Get workflow via API
    wf = api_get(f"/workflows/{wf_id}")
    if not wf or "nodes" not in wf:
        print(f"  ERROR: Could not load workflow: {wf}")
        return

    nodes = wf["nodes"]
    conns = wf.get("connections", {})

    # Check if already fixed
    if any(n.get("name") == "Parse Input" for n in nodes):
        print(f"  Already has Parse Input node - skipping")
        return

    # Find trigger
    trigger_node = next((n for n in nodes if n.get("type") == "n8n-nodes-base.executeWorkflowTrigger"), None)
    if not trigger_node:
        print(f"  No executeWorkflowTrigger found!")
        return
    trigger_name = trigger_node["name"]

    # What trigger connects to
    trigger_outputs = conns.get(trigger_name, {}).get("main", [[]])[0]
    first_after_trigger = trigger_outputs[0]["node"] if trigger_outputs else None
    print(f"  First after trigger: {first_after_trigger}")

    # Shift all non-trigger nodes right by 200
    for n in nodes:
        if n["name"] != trigger_name:
            n["position"] = [n["position"][0] + 200, n["position"][1]]

    # Create Parse Input node
    parse_node = {
        "id": "parse-input-node",
        "name": "Parse Input",
        "type": "n8n-nodes-base.code",
        "typeVersion": 2,
        "position": [trigger_node["position"][0] + 200, trigger_node["position"][1]],
        "parameters": {"jsCode": PARSE_CODE}
    }
    nodes.append(parse_node)

    # Define replacements
    replacements = [
        ("$('When Executed by Another Workflow').first().json.query.", "$('Parse Input').first().json."),
        ("$('When Executed by Another Workflow').first().json.query", "$('Parse Input').first().json"),
        ("$json.query.", "$('Parse Input').first().json."),
    ]

    # Fix all non-trigger, non-parse nodes
    fixed_nodes = []
    for n in nodes:
        if n["name"] not in [trigger_name, "Parse Input"]:
            n = fix_references(n, replacements)
        fixed_nodes.append(n)

    # Fix postgres typeVersion 2.5 → 2
    for n in fixed_nodes:
        if n.get("type") == "n8n-nodes-base.postgres" and n.get("typeVersion") == 2.5:
            n["typeVersion"] = 2

    # Update connections
    new_conns = {}
    for src, src_data in conns.items():
        if src == trigger_name:
            # Redirect trigger → Parse Input
            new_conns[trigger_name] = {"main": [[{"node": "Parse Input", "type": "main", "index": 0}]]}
        else:
            new_conns[src] = src_data

    # Parse Input → what trigger used to go to
    if first_after_trigger:
        new_conns["Parse Input"] = {"main": [[{"node": first_after_trigger, "type": "main", "index": 0}]]}

    # Build update payload (versionId is read-only, strip it)
    update_payload = {
        "name": wf["name"],
        "nodes": fixed_nodes,
        "connections": new_conns,
        "settings": wf.get("settings", {}),
        "staticData": wf.get("staticData"),
    }

    result = api_put(f"/workflows/{wf_id}", update_payload)
    if result.get("id"):
        print(f"  Updated successfully")
        psql_publish(wf_id)
    else:
        print(f"  Update failed: {result}")

def main():
    print("=== Fixing Sub-Workflow Input Parsing ===\n")

    for wf_name, wf_id in SUB_WF_IDS.items():
        fix_subworkflow(wf_name, wf_id)

    # Restart n8n
    print("\n=== Restarting n8n ===")
    subprocess.run(["docker", "compose", "-f", "/home/bran9910/n8n/docker-compose.yml", "restart", "n8n"],
                   capture_output=True)
    time.sleep(20)
    print("n8n restarted")

    # Test list_videos
    print("\n=== Testing list_videos ===")
    init = subprocess.run([
        "curl", "-si", "-X", "POST",
        "https://diney-n8n.duckdns.org/mcp/youtube-agent",
        "-H", "Authorization: Bearer ${N8N_MCP_TOKEN}",
        "-H", "Content-Type: application/json",
        "-H", "Accept: application/json, text/event-stream",
        "-d", '{"jsonrpc":"2.0","method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"test","version":"1.0"}},"id":1}'
    ], capture_output=True, text=True)

    session = None
    for line in init.stdout.split('\n'):
        if 'mcp-session-id' in line.lower():
            session = line.split(':', 1)[1].strip()

    if session:
        result = subprocess.run([
            "curl", "-s", "-X", "POST",
            "https://diney-n8n.duckdns.org/mcp/youtube-agent",
            "-H", "Authorization: Bearer ${N8N_MCP_TOKEN}",
            "-H", "Content-Type: application/json",
            "-H", "Accept: application/json, text/event-stream",
            "-H", f"mcp-session-id: {session}",
            "-d", '{"jsonrpc":"2.0","method":"tools/call","params":{"name":"list_videos","arguments":{"limit":5}},"id":3}'
        ], capture_output=True, text=True, timeout=30)
        print(f"Session: {session}")
        print(f"Result: {result.stdout[:1000]}")

if __name__ == "__main__":
    main()
