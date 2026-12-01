"""Build mapping-only requests from bounded metadata, preserving the evaluated target roles."""

import json
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.advisory_worker import MODELS, request_digest

PROFILES = json.loads(Path(__file__).with_name("advisory_profiles.json").read_text(encoding="utf-8"))


class SourceField(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(pattern=r"^F[1-9][0-9]{0,3}$")
    label: str = Field(min_length=1, max_length=160)
    value: str = Field(min_length=1, max_length=1000)


class Row(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    fields: list[SourceField] = Field(min_length=1, max_length=48)
    targets: list[Annotated[str, Field(min_length=1, max_length=40)]] = Field(min_length=1, max_length=4)


class SuggestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model_profile: Literal["e4b", "26b"]
    profile: Literal["edm", "crm", "mods", "zenodo"]
    rows: list[Row] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def check_fields(self):
        allowed = PROFILES["profiles"][self.profile]["targets"]
        for row in self.rows:
            if len(set(row.targets)) != len(row.targets) or not all(k in allowed for k in row.targets):
                raise ValueError("Invalid target for this profile")
            if len({f.id for f in row.fields}) != len(row.fields):
                raise ValueError("Source IDs must be unique")
            if any(not f.label.strip() or not f.value.strip() for f in row.fields):
                raise ValueError("Evidence fields must be populated")
            if sum(len((f.value + f.label).encode("utf-8")) for f in row.fields) > 4096:
                raise ValueError("Source evidence exceeds the row budget")
        return self

    def requests(self):
        profile = PROFILES["profiles"][self.profile]
        instructions = PROFILES["instructions"]
        if self.model_profile == "26b":
            instructions += profile["26b_guidance"]
        result = []
        for row in self.rows:
            source = [{"source_id": f.id, "label": f.label, "value": f.value} for f in row.fields]
            targets = [{"target_id": t, "definition": profile["targets"][t]} for t in row.targets]
            data = {"profile": self.profile, "source_fields": source, "target_definitions": targets}
            options = [f.id for f in row.fields] + ["REVIEW"]
            schema = {
                "type": "object",
                "properties": {t: {"type": "string", "enum": options} for t in row.targets},
                "required": row.targets,
                "additionalProperties": False,
            }
            result.append(
                {
                    "messages": [
                        {"role": "system", "content": instructions},
                        {
                            "role": "user",
                            "content": json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                        },
                    ],
                    "temperature": 0,
                    "seed": 43,
                    "max_tokens": 128,
                    "cache_prompt": False,
                    "stream": False,
                    "chat_template_kwargs": {"enable_thinking": False},
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {"name": "crosswalk", "strict": True, "schema": schema},
                    },
                }
            )
        return result

    def results_match(self, results, bodies):
        if not isinstance(results, list) or len(results) != len(self.rows):
            return False
        for row, body, result in zip(self.rows, bodies, results):
            if not isinstance(result, dict) or set(result) != {
                "model_profile",
                "profile",
                "model_sha256",
                "runtime_sha256",
                "prompt_sha256",
                "selections",
            }:
                return False
            if (
                result.get("model_profile") != self.model_profile
                or result.get("profile") != self.profile
                or result.get("model_sha256") != MODELS[self.model_profile][1]
                or not isinstance(result.get("runtime_sha256"), str)
                or not re.fullmatch(r"[a-f0-9]{64}", result["runtime_sha256"])
                or result.get("prompt_sha256") != request_digest(body)
            ):
                return False
            selection = result.get("selections")
            values = [f.id for f in row.fields] + ["REVIEW"]
            if (
                not isinstance(selection, dict)
                or set(selection) != set(row.targets)
                or any(v not in values for v in selection.values())
            ):
                return False
        return True
