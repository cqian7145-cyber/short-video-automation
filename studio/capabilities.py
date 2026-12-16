"""Admit only exact combinations recorded by a local validation and seen in CLI discovery."""

from datetime import datetime, timezone
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

from .db import path

Token = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,95}$")]
MAX_BYTES = 128 * 1024


class Capability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: Token
    mode: Literal["t2i", "t2v", "i2v"]
    aspect: Literal["16:9", "9:16"]
    duration: Annotated[int, Field(strict=True, ge=1, le=30)] | None
    frames: Literal["none", "first", "first_last"]
    reference_images: Literal[0] = 0
    unit: Literal["image_quota", "video_credits"]
    source: Literal["local_contract_validation"]
    evidence_id: Token
    verified_at: AwareDatetime

    @model_validator(mode="after")
    def mode_consistency(self):
        if self.mode == "t2i":
            if self.duration is not None or self.frames != "none" or self.unit != "image_quota":
                raise ValueError("静帧仅使用图片额度，时长为空，且无视频首尾帧")
        elif self.duration is None or self.unit != "video_credits":
            raise ValueError("视频组合需要时长并使用视频积分")
        if self.mode == "t2v" and self.frames != "none":
            raise ValueError("文字生成视频不能指定首尾帧")
        if self.mode == "i2v" and self.frames == "none":
            raise ValueError("图生视频需要首帧")
        if self.verified_at > datetime.now(timezone.utc):
            raise ValueError("验证时间不能在未来")
        return self


class Registry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    version: Token
    host: Literal["flow.google.com", "labs.google"]
    profile: Token
    entries: list[Capability] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def unique_combinations(self):
        keys = [(x.model, x.mode, x.aspect, x.duration, x.frames) for x in self.entries]
        if len(keys) != len(set(keys)):
            raise ValueError("能力组合重复")
        return self


def load_matching(data):
    registry_path = path("flow-capabilities.json")
    try:
        with registry_path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            return "invalid", []
        record = Registry.model_validate_json(raw)
    except FileNotFoundError:
        return "missing", []
    except (OSError, ValidationError, ValueError):
        return "invalid", []

    if (record.version, record.host, record.profile) != (
        data.get("version"), data.get("host"), data.get("profile")
    ):
        return "mismatch", []
    modes = {mode["mode"]: mode for mode in data["modes"]}
    verified = []
    for entry in record.entries:
        mode = modes.get(entry.mode)
        if entry.model not in data["models"] or not mode:
            continue
        if entry.frames == "first_last" and not mode["end"]:
            continue
        verified.append(entry.model_dump(mode="json"))
    return ("ready" if verified else "no_matching_combination"), verified


def combination_for(payload, data):
    frames = {0: "none", 1: "first", 2: "first_last"}.get(len(payload["frames"]))
    duration = None if payload["mode"] == "t2i" else payload["duration"]
    return next((entry for entry in data.get("capabilities", [])
                 if (entry["model"], entry["mode"], entry["aspect"], entry["duration"], entry["frames"])
                 == (payload["model"], payload["mode"], payload["aspect"], duration, frames)), None)
