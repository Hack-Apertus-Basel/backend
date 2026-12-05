# ruff: noqa: SIM115, C408, BLE001  (one-off GPU training scripts)
# /// script
# requires-python = ">=3.12"
# dependencies = ["torch", "transformers", "peft", "accelerate", "bitsandbytes", "huggingface_hub"]
# ///
"""Apertus 8B (+ optional LoRA adapter) over prompts built by build_prompts.py, on one GPU. Greedy, like temperature 0.
One repair turn when the answer is not parseable JSON (as extract.apertus does through the gateway).
Reads PROMPTS_PATH from OCR_REPO, writes infer/<TAG>/outputs.jsonl back: {"id","variant","raw","attempts"}."""

import json
import os
import re
import time

import torch
from huggingface_hub import HfApi, hf_hub_download
from transformers import (
    AutoModelForCausalLM,
    AutoModelForImageTextToText,
    AutoTokenizer,
    BitsAndBytesConfig,
)

BASE, ADAPTER = (
    os.environ.get("BASE_MODEL", "swiss-ai/Apertus-v1.5-8B"),
    os.environ.get("ADAPTER") or None,
)
REPO, TAG = os.environ["OCR_REPO"], os.environ["TAG"]
rows = [
    json.loads(l)
    for l in open(
        hf_hub_download(REPO, os.environ["PROMPTS_PATH"], repo_type="dataset"), encoding="utf-8"
    )
]
tok = AutoTokenizer.from_pretrained(ADAPTER or BASE)
QUANT = os.environ.get(
    "QUANT", "4bit"
)  # 4bit = the exact base the adapter was trained on (train.py); bf16 = full precision
kw = dict(dtype=torch.bfloat16, device_map={"": 0})
if QUANT == "4bit":
    kw["quantization_config"] = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
        llm_int8_skip_modules=["vision_tokenizer", "audio_tokenizer", "lm_head"],
    )
try:
    model = AutoModelForCausalLM.from_pretrained(BASE, **kw)
except ValueError:
    model = AutoModelForImageTextToText.from_pretrained(BASE, **kw)
if ADAPTER:
    from peft import PeftModel

    model = PeftModel.from_pretrained(model, ADAPTER)
model.eval()
print("loaded", BASE, QUANT, "adapter", ADAPTER, len(rows), "prompts", flush=True)


def parses(text: str) -> bool:
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    s, e = t.find("{"), t.rfind("}")
    try:
        json.loads(t[s : e + 1])
        return True
    except Exception:
        return False


def gen(messages) -> str:
    ids = tok.apply_chat_template(
        messages, add_generation_prompt=True, return_tensors="pt", return_dict=True
    ).to(0)
    with torch.no_grad():
        out = model.generate(**ids, max_new_tokens=2000, do_sample=False)
    return tok.decode(out[0, ids["input_ids"].shape[1] :], skip_special_tokens=True)


os.makedirs(f"/tmp/out/infer/{TAG}", exist_ok=True)
t0 = time.time()
with open(f"/tmp/out/infer/{TAG}/outputs.jsonl", "w", encoding="utf-8") as fh:
    for n, r in enumerate(rows, 1):
        msgs = [{"role": "system", "content": r["system"]}, {"role": "user", "content": r["user"]}]
        raw, attempts = gen(msgs), 1
        if not parses(raw):
            raw, attempts = (
                gen(
                    msgs
                    + [
                        {"role": "assistant", "content": raw},
                        {
                            "role": "user",
                            "content": "That was not valid JSON.\nReturn the corrected JSON only.",
                        },
                    ]
                ),
                2,
            )
        fh.write(
            json.dumps(
                {"id": r["id"], "variant": r["variant"], "raw": raw, "attempts": attempts},
                ensure_ascii=False,
            )
            + "\n"
        )
        fh.flush()
        print(f"{n}/{len(rows)} {time.time() - t0:.0f}s", flush=True)
HfApi().upload_folder(
    repo_id=REPO,
    repo_type="dataset",
    folder_path="/tmp/out",
    path_in_repo=".",
    allow_patterns=[f"infer/{TAG}/*"],
    commit_message=f"infer {TAG}",
)
print("done", flush=True)
