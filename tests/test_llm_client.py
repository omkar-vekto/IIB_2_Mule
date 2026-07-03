from __future__ import annotations

import json
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

from core.llm.llm_client import _completion_params, _extract_json_text
from core.llm.llm_config import LLMConfig


def test_extract_json_text_from_fenced_response() -> None:
    text = """```json
{"project": "BTM_RETAIL", "target_runtime": "Mule 4.x"}
```"""

    parsed = json.loads(_extract_json_text(text))
    assert parsed["project"] == "BTM_RETAIL"


def test_completion_params_omit_sampling_for_gemini_3() -> None:
    config = LLMConfig(model="gemini/gemini-3-flash-preview", temperature=0.1, top_p=0.9, top_k=40)

    params = _completion_params(config, "system", "user")

    assert "temperature" not in params
    assert "top_p" not in params
    assert "top_k" not in params


def test_completion_params_include_sampling_for_other_models() -> None:
    config = LLMConfig(model="gemini/gemini-2.5-flash", temperature=0.1, top_p=0.9, top_k=40)

    params = _completion_params(config, "system", "user")

    assert params["temperature"] == 0.1
    assert params["top_p"] == 0.9
    assert params["top_k"] == 40
