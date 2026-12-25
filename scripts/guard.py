#!/usr/bin/python3 -I
"""The skill's PreToolUse hook: every deletion goes through a confirmation shown by Claude Code.

A safety net, not a boundary: it recognizes common commands, not every possible form.
"""
import json
import re
import sys

APPLY = re.compile(r"maccare\.py['\"]?\s+(apply|reset)\b(.*)", re.S)
DANGER = re.compile(
    r"(?:^|[\s;&|(`'\"/])(?:rm|rmdir|unlink|srm|shred|trash|sudo|doas)(?=\s|$)"
    r"|\s-delete\b|rmtree|os\.(?:remove|unlink)|\.Trash\b"
    r"|\bdiskutil\b.*\b(?:erase\w*|delete\w*|partitionDisk|resize\w*)"
    r"|\btmutil\s+(?:delete|thin)\w*"
    r"|\bbrew\s+(?:uninstall|remove|cleanup|autoremove)\b"
    r"|\b(?:docker|podman)\b.*\b(?:prune|rmi)\b"
    r"|\bsimctl\b.*\b(?:delete|erase)\b"
    r"|\b(?:npm|yarn|pnpm|bun|uv|pip3?|go|pod|composer|conda|dotnet)\b.*\b(?:prune|clean|clear|clear-cache|purge|--clear)\b"
    r"|\bollama\s+rm\b|\blaunchctl\s+(?:bootout|remove|unload|disable)\b|\bdefaults\s+delete\b"
    r"|\bosascript\b.*\b(?:delete|empty|trash)\b", re.S)


def reason(command):
    m = APPLY.search(command)
    if m:
        return (f"mac-care: run '{m[1]}' on{re.sub(r' *--token +[^ ]+', '', m[2]).rstrip()[:600]}? "
                "Decline if you have not just been shown this exact plan.")
    if DANGER.search(command):
        return "mac-care: deletion or administration command outside the controlled engine. Allow it?"
    return None


if __name__ == "__main__":
    why = reason(json.load(sys.stdin).get("tool_input", {}).get("command", ""))
    if why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                                 "permissionDecisionReason": why}}))
