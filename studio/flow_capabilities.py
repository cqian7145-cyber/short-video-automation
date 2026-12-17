"""Build request capabilities from explicit CLI choices and catalogue metadata."""

import re
from datetime import date


def option(help_text, flag):
    return next((line for line in help_text.splitlines()
                 if re.match(r"^\s+(?:-[\w],\s+)?" + re.escape(flag) + r"(?:\s|$)", line)), "")


def choices(help_text, flag):
    match = re.search(r"\[([^\]]+)\]", option(help_text, flag))
    return set(match[1].split("|")) if match else set()


def build_mode(mode, help_text, catalogue, safe):
    group = catalogue.get("image" if mode in {"t2i", "i2i"} else "video", {})
    if not isinstance(group, dict) or not isinstance(group.get("models"), list):
        return {}
    allowed_models = choices(help_text, "--model")
    aspects = choices(help_text, "--aspect")
    if isinstance(group.get("aspects"), list):
        aspects &= {item.get("ratio") for item in group["aspects"]
                    if isinstance(item, dict) and isinstance(item.get("ratio"), str)}
    aspects &= {"16:9", "9:16"}
    durations = {int(value) for value in choices(help_text, "--duration")
                 if value.isascii() and value.isdigit() and len(value) <= 2}
    output = {}
    for item in group["models"]:
        if not isinstance(item, dict) or not aspects:
            continue
        if isinstance(item.get("retires_on"), str):
            try:
                if date.fromisoformat(item["retires_on"]) <= date.today():
                    continue
            except ValueError:
                continue
        if not isinstance(item.get("aliases"), list):
            continue
        model_durations = item.get("durations")
        supported_durations = sorted(durations.intersection(
            value for value in model_durations if type(value) is int
        )) if isinstance(model_durations, list) else []
        if mode in {"t2v", "i2v", "r2v"} and not supported_durations:
            continue
        ref_cap = item.get("ref_cap")
        ref_cap = ref_cap if type(ref_cap) is int and 0 < ref_cap <= 16 and option(help_text, "--ref") else 0
        if mode in {"i2i", "r2v"} and not ref_cap:
            continue
        for alias in [item.get("name"), *item["aliases"]]:
            if not isinstance(alias, str) or not safe.fullmatch(alias) or alias not in allowed_models:
                continue
            end_durations = []
            if mode == "i2v" and option(help_text, "--end-frame"):
                # The generic end-frame switch does not prove per-model support.
                description = " ".join(help_text.split())
                if alias == "omni-flash" and "omni-flash supports both --initial-frame and --end-frame" in description:
                    end_durations = supported_durations
                limit = re.search(r"omni-1\.2-flash takes any --duration.*?at most (\d+) with --end-\s*frame", description)
                if alias in {"omni-1.2", "omni-1.2-flash"} and limit:
                    end_durations = [seconds for seconds in supported_durations if seconds <= int(limit[1])]
            output[alias] = dict(aspects=sorted(aspects), durations=supported_durations,
                                 end_durations=end_durations, reference_limit=ref_cap,
                                 source="cli_help+models_list", account="unverified")
    return output
