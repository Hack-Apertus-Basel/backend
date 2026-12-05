# ruff: noqa: SIM115, C408, PLW1508  (one-off GPU training scripts)
# /// script
# requires-python = ">=3.12"
# dependencies = ["torch", "transformers", "peft", "bitsandbytes", "accelerate", "huggingface_hub"]
# ///
"""QLoRA (4-bit NF4 base, bf16 LoRA) of Apertus 8B on ONE a10g-small (24 GB). UNTESTED on GPU: run --max-steps 5 first.
Reads sft/train.jsonl from OCR_REPO (dataset), trains on the assistant tokens only, pushes the adapter to OUT_REPO."""

import json
import os
import random
import sys

os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
import re

import torch
from huggingface_hub import HfApi, hf_hub_download
from peft import LoraConfig, get_peft_model
from transformers import (
    AutoModelForCausalLM,
    AutoModelForImageTextToText,
    AutoTokenizer,
    BitsAndBytesConfig,
    get_cosine_schedule_with_warmup,
)

BASE = os.environ.get("BASE_MODEL", "swiss-ai/Apertus-v1.5-8B")
REPO = os.environ["OCR_REPO"]
OUT_REPO = os.environ["OUT_REPO"]
MAXLEN, EPOCHS, ACC, LR = (
    int(os.environ.get("MAXLEN", 8192)),
    int(os.environ.get("EPOCHS", 2)),
    8,
    2e-4,
)
max_steps = int(sys.argv[sys.argv.index("--max-steps") + 1]) if "--max-steps" in sys.argv else 0

tok = AutoTokenizer.from_pretrained(BASE)
rows = [
    json.loads(l)
    for l in open(
        hf_hub_download(REPO, os.environ.get("SFT_PATH", "sft/train.jsonl"), repo_type="dataset"),
        encoding="utf-8",
    )
]
ex = []
for r in rows:
    prompt = tok.apply_chat_template(r["messages"][:-1], add_generation_prompt=True, tokenize=False)
    p_ids = tok(prompt, add_special_tokens=False)["input_ids"]
    enc = tok(
        r["messages"][-1]["content"] + (tok.eos_token or ""),
        add_special_tokens=False,
        return_offsets_mapping=True,
    )
    a_ids = enc["input_ids"]
    if len(p_ids) + len(a_ids) > MAXLEN:
        continue  # never train on a truncated answer
    spans = r.get("mask") or []  # values the readings do not show: no loss on them (build_sft.py)
    a_lab = [
        -100 if any(s < e1 and e0 < e for e0, e1 in [o] for s, e in spans) else t
        for t, o in zip(a_ids, enc["offset_mapping"])
    ]
    ex.append((p_ids + a_ids, [-100] * len(p_ids) + a_lab))
print(f"{len(ex)}/{len(rows)} examples fit {MAXLEN} tokens", flush=True)

kw = dict(
    device_map={"": 0},
    dtype=torch.bfloat16,
    quantization_config=BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_use_double_quant=True,
        bnb_4bit_compute_dtype=torch.bfloat16,
        llm_int8_skip_modules=["vision_tokenizer", "audio_tokenizer", "lm_head"],
    ),
)
try:
    model = AutoModelForCausalLM.from_pretrained(BASE, **kw)
except (
    ValueError
):  # Apertus v1.5 ships as Apertus1p5ForConditionalGeneration (text + vision/audio tokenizers)
    model = AutoModelForImageTextToText.from_pretrained(BASE, **kw)
print(
    "loaded",
    type(model).__name__,
    "text attention",
    getattr(getattr(model.config, "text_config", model.config), "_attn_implementation", "?"),
    f"{torch.cuda.memory_allocated() / 2**30:.1f}GB after load",
    flush=True,
)
# Not prepare_model_for_kbit_training: it upcasts every non-4-bit weight to fp32 (131k-vocab embeddings and
# head ~2 GB each, plus vision/audio tokenizers), which is what filled the 24 GB card. Keep them bf16.
for p_ in model.parameters():
    p_.requires_grad_(False)
# LoRA on the language model's linear layers only: never the vision/audio tokenizers or the output head.
SKIP = re.compile(r"vision|audio|lm_head|embed", re.IGNORECASE)
lin = [
    n
    for n, m in model.named_modules()
    if m.__class__.__name__ in ("Linear", "Linear4bit") and not SKIP.search(n)
]
suffixes = sorted({n.rsplit(".", 1)[-1] for n in lin})
print(f"LoRA targets: {len(lin)} layers, kinds {suffixes}", flush=True)
target = rf"^(?!.*(vision|audio|lm_head|embed)).*\.({'|'.join(map(re.escape, suffixes))})$"
model = get_peft_model(
    model,
    LoraConfig(
        r=16, lora_alpha=32, lora_dropout=0.05, target_modules=target, task_type="CAUSAL_LM"
    ),
)
model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
model.enable_input_require_grads()
model.config.use_cache = False
gc_on = [n for n, m in model.named_modules() if getattr(m, "gradient_checkpointing", False)]
print(f"gradient checkpointing active in {len(gc_on)} modules: {gc_on[:3]}", flush=True)
model.print_trainable_parameters()
print(f"{torch.cuda.memory_allocated() / 2**30:.1f}GB before training", flush=True)
opt = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=LR, weight_decay=0.0)
total = max_steps or (len(ex) * EPOCHS // ACC)
sch = get_cosine_schedule_with_warmup(opt, max(1, total // 20), total)
model.train()
step = 0
random.seed(0)
skipped = []
longest = 0
logits = None
for ep in range(EPOCHS):
    random.shuffle(ex)
    for i, (ids, lab) in enumerate(ex, 1):
        # Logits only where the loss is: the answer sits at the end, so keep the last k positions.
        # Full 8k x 131k-vocab logits in fp32 do not fit next to the model on 24 GB.
        first = next(j for j, t in enumerate(lab) if t != -100)
        k = len(ids) - first + 1
        try:
            logits = (
                model(input_ids=torch.tensor([ids]).cuda(), logits_to_keep=k).logits[0, :-1].float()
            )
            target = torch.tensor(lab[first:]).cuda()
            loss = torch.nn.functional.cross_entropy(logits, target, ignore_index=-100)
            (loss / ACC).backward()
            longest = max(longest, len(ids))
        except (
            torch.OutOfMemoryError
        ):  # count it, never die mid-run: the report states how many were skipped
            logits = loss = None
            skipped.append(len(ids))
            opt.zero_grad(set_to_none=False)
            torch.cuda.empty_cache()
            print(f"OOM: skipped one example of {len(ids)} tokens", flush=True)
            continue
        out = type("O", (), {"loss": loss})
        if i % ACC == 0:
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sch.step()
            opt.zero_grad()
            step += 1
            print(
                f"ep{ep} step {step}/{total} loss {out.loss.item():.4f} peak {torch.cuda.max_memory_allocated() / 2**30:.1f}GB longest {longest} tok skipped {len(skipped)}",
                flush=True,
            )
            if max_steps and step >= max_steps:
                break
    if max_steps and step >= max_steps:
        break
print(f"skipped (OOM) {len(skipped)} examples, lengths {sorted(skipped)}", flush=True)
model.save_pretrained("/tmp/adapter")
tok.save_pretrained("/tmp/adapter")
api = HfApi()
api.create_repo(OUT_REPO, repo_type="model", private=True, exist_ok=True)
api.upload_folder(
    repo_id=OUT_REPO,
    repo_type="model",
    folder_path="/tmp/adapter",
    commit_message=f"qlora {BASE} steps={step}",
)
print("adapter pushed", OUT_REPO, flush=True)
