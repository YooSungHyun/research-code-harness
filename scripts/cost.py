#!/usr/bin/env python3
"""Where the money of a harness run went.

    scripts/cost.py <session id | session log (.jsonl)> [...]

A session's log in a run's .harness/.runs/ gives only the total. Claude Code keeps a
transcript of every session and of every agent it started, with the final
token counts of each call; this reads those and prints, per kind of actor
(the session itself, each kind of agent), what was spent and on what:

    output   what was written, at the highest price; part of it is thinking
    write    context put into the prompt cache: every token that enters a
             conversation is written there once
    read     the conversation so far, read back from the cache on every call

Standard library only. Prices are per million tokens and are kept here for
the models they were checked against a real bill for; for any other model the
tokens are printed without dollars.
"""

from __future__ import annotations

import collections
import json
import os
import sys
from pathlib import Path

# $ per million tokens: input, output, cache read, cache write (5 minutes), cache write (1 hour).
# Checked on 2026-11-30 against the totals two sessions reported ($94.93 and $221.68, both within 0.5%).
PRICES = {
    "claude-fable-5-2": (8.00, 40.00, 0.20, 10.00, 16.00),
    "claude-mythos-5-2": (8.00, 40.00, 0.20, 10.00, 16.00),
}
KEYS = ("input", "output", "read", "write5", "write1")


def config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude").expanduser()


def events(path: Path):
    with open(path, encoding="utf-8", errors="replace") as stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                yield event


def session_of(argument: str) -> str:
    """A session id as given, or the one a session log (.harness/.runs/*.jsonl) carries."""
    path = Path(argument)
    if not path.is_file():
        return argument
    for event in events(path):
        if isinstance(event.get("session_id"), str):
            return event["session_id"]
    return argument


def transcripts(session: str) -> list[tuple[str, Path]]:
    """(kind of actor, transcript) for a session and the agents it started."""
    found = sorted((config_dir() / "projects").glob(f"*/{session}.jsonl"))
    if not found:
        return []
    out = [("main", found[0])]
    for path in sorted((found[0].with_suffix("") / "subagents").glob("*.jsonl")):
        kind = "agent"
        try:
            meta = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8"))
            kind = str(meta.get("agentType") or kind)
        except (OSError, ValueError, AttributeError):
            pass
        out.append((kind, path))
    return out


def calls(path: Path) -> list[dict]:
    """One record per call to the model. A transcript repeats a call once per
    block of its answer; the last one carries the final counts."""
    seen: dict[str, dict] = {}
    for event in events(path):
        message = event.get("message")
        if event.get("type") != "assistant" or not isinstance(message, dict):
            continue
        usage, ident = message.get("usage"), message.get("id")
        if not isinstance(usage, dict) or not ident or message.get("model") == "<synthetic>":
            continue
        split = usage.get("cache_creation") if isinstance(usage.get("cache_creation"), dict) else {}
        details = usage.get("output_tokens_details") if isinstance(usage.get("output_tokens_details"), dict) else {}
        write5 = split.get("ephemeral_5m_input_tokens") or 0
        write1 = split.get("ephemeral_1h_input_tokens") or 0
        if not split:
            write5 = usage.get("cache_creation_input_tokens") or 0
        call = seen.setdefault(ident, {"tools": set(), "output": 0, "thinking": 0})
        call.update(model=str(message.get("model") or "?"), input=usage.get("input_tokens") or 0,
                    read=usage.get("cache_read_input_tokens") or 0, write5=write5, write1=write1)
        call["output"] = max(call["output"], usage.get("output_tokens") or 0)
        call["thinking"] = max(call["thinking"], details.get("thinking_tokens") or 0)
        for block in message.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                call["tools"].add(block.get("id"))
    return list(seen.values())


def dollars(tokens: collections.Counter, model: str) -> float | None:
    price = PRICES.get(model)
    if price is None:
        return None
    return sum(tokens[key] * rate for key, rate in zip(KEYS, price)) / 1e6


def gather(sessions: list[str]):
    """Per kind of actor: tokens per model, calls, agents, the largest context."""
    kinds: dict[str, dict] = {}
    missing = []
    for session in sessions:
        found = transcripts(session)
        if not found:
            missing.append(session)
        for kind, path in found:
            made = calls(path)
            if not made:
                continue
            row = kinds.setdefault(kind, {"actors": 0, "calls": 0, "single": 0, "largest": 0,
                                           "thinking": collections.Counter(),
                                           "tokens": collections.defaultdict(collections.Counter)})
            row["actors"] += 1
            for call in made:
                row["calls"] += 1
                row["single"] += len(call["tools"]) == 1
                row["largest"] = max(row["largest"], call["input"] + call["read"] + call["write5"] + call["write1"])
                row["thinking"][call["model"]] += call["thinking"]
                for key in KEYS:
                    row["tokens"][call["model"]][key] += call[key]
    return kinds, missing


def report(sessions: list[str]) -> list[str]:
    """The lines to print. Never raises for a transcript that is not there."""
    kinds, missing = gather(sessions)
    lines = [f"no transcript found for session {name} under {config_dir() / 'projects'}" for name in missing]
    if not kinds:
        return lines
    unpriced: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    table, total, priced = [], collections.Counter(), False
    for kind, row in kinds.items():
        tokens, money, starred = collections.Counter(), collections.Counter(), False
        for model, counted in row["tokens"].items():
            tokens.update(counted)
            price = PRICES.get(model)
            if price is None:
                starred = True
                unpriced[model].update(counted)
                continue
            priced = True
            money["output"] += counted["output"] * price[1] / 1e6
            money["thinking"] += row["thinking"][model] * price[1] / 1e6
            money["read"] += counted["read"] * price[2] / 1e6
            money["write"] += (counted["write5"] * price[3] + counted["write1"] * price[4]) / 1e6
            money["all"] += dollars(counted, model)
        total.update(money)
        table.append((money["all"], sum(tokens.values()), kind + ("*" if starred else ""), row, tokens, money))
    table.sort(key=lambda entry: (-entry[0], -entry[1], entry[2]))
    if not priced:
        lines.append("no price known here for " + ", ".join(sorted(unpriced)) + ": tokens, not dollars")
        lines.append(f"  {'kind':<17} {'agents':>6} {'calls':>6} {'output':>11} {'thinking':>11} "
                     f"{'cache write':>12} {'cache read':>13} {'largest context':>16}")
        for _, _, kind, row, tokens, _ in table:
            lines.append(f"  {kind.rstrip('*'):<17} {row['actors']:>6} {row['calls']:>6} {tokens['output']:>11,} "
                         f"{sum(row['thinking'].values()):>11,} {tokens['write5'] + tokens['write1']:>12,} "
                         f"{tokens['read']:>13,} {row['largest']:>16,}")
    else:
        lines.append(f"${total['all']:.2f} in {len(sessions) - len(missing)} session(s): written ${total['output']:.2f} "
                     f"(of it thinking ${total['thinking']:.2f}), context written to the cache ${total['write']:.2f}, "
                     f"context read back ${total['read']:.2f}")
        lines.append(f"  {'kind':<17} {'agents':>6} {'calls':>6} {'$ total':>8} {'share':>6} {'written':>8} "
                     f"{'thinking':>9} {'cache write':>12} {'cache read':>11} {'largest context':>16}")
        for money_all, _, kind, row, _, money in table:
            share = 100 * money_all / total["all"] if total["all"] else 0
            lines.append(f"  {kind:<17} {row['actors']:>6} {row['calls']:>6} {money_all:>8.2f} {share:>5.0f}% "
                         f"{money['output']:>8.2f} {money['thinking']:>9.2f} {money['write']:>12.2f} "
                         f"{money['read']:>11.2f} {row['largest']:>16,}")
        for model, counted in sorted(unpriced.items()):
            lines.append(f"  * not in the dollars above, no price known here for {model}: {counted['output']:,} tokens "
                         f"written, {counted['write5'] + counted['write1']:,} put into the cache, {counted['read']:,} read back")
    made = sum(row["calls"] for row in kinds.values())
    single = sum(row["single"] for row in kinds.values())
    lines.append(f"  calls that carried exactly one tool call: {single} of {made}")
    return lines


def main(argv: list[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0 if argv else 2
    sessions = list(dict.fromkeys(session_of(argument) for argument in argv))
    lines = report(sessions)
    print("\n".join(lines))
    return 0 if any(not line.startswith("no transcript") for line in lines) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
