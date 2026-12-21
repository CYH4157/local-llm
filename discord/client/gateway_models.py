"""
gateway_models.py — 查模型服務（例如國網 NCHC gateway）目前上架的模型與能力，給聊天工具用。

• 清單每次都即時向 /v1/models 查；能力以 Hugging Face 同名模型的官方任務標示為準（快取 12 小時）
• 看圖另附實測結果（VISION_TESTED）：用兩張純色圖問顏色。新模型沒測過就標「未實測」
"""

import re
import time
from concurrent.futures import ThreadPoolExecutor

import requests

import llm_client

VISION_TESTED_ON = "2026-12-21"
VISION_TESTED = {
    2: "Ergo GLM-5.2 GLM-5.3 Gemma-3-TAIDE-12b-Chat-2602 Inkling-2-Mini Inkling-2-Small Inkling-Small Kimi-K3 "
       "Kimi-K3.1-Pro Llama-3.3-70B-Instruct Llama-4-Maverick-17B-128E-Instruct-FP8 Llama3-TAIDE-LX-70B-Chat Mene-M3 "
       "MiniMax-M3 MiniMax-M3.1-Flash Muse-Glimmer-30B Muse-Spark-Open-816B-A42B NVIDIA-Nemotron-3-Super-120B-A12B "
       "NVIDIA-Nemotron-3-Ultra-550B-A55B Qwen4-35B-A3B Voldemort-T1 gemma-4-26B-A4B-it gemma-4-31B-it gemma-4-E4B-it "
       "iLinda iLinda-o1 iLinda-o1-reference iLinda-trinity valkyrja-high",
    1: "Gemma-3-TAIDE-12b-Chat Mistral-Large-4-1T-A52B Voldemort-V4.1-Flash chandra-ocr-2",
    0: "Mistral-Large-3-675B-Instruct-2512 gpt-oss-120b gpt-oss-20b gpt-oss-safeguard-120b",
}
_SCORE = {name: n for n, names in VISION_TESTED.items() for name in names.split()}
_EFFORT = re.compile(r"-(low|high|xhigh|max)$")   # 同一模型的不同思考強度
_TASK = {"image-text-to-text": "圖文（可看圖）", "any-to-any": "多模態（可看圖）", "text-generation": "純文字",
         "automatic-speech-recognition": "語音辨識", "text-to-speech": "語音合成",
         "feature-extraction": "向量 embedding", "sentence-similarity": "向量 embedding",
         "text-ranking": "重新排序 rerank", "text-classification": "文字分類"}
_MODE = {"audio_transcription": "語音辨識", "audio_speech": "語音合成", "embedding": "向量 embedding",
         "rerank": "重新排序 rerank"}
_CACHE_SEC = 12 * 3600
_cache: dict[str, tuple[float, str | None]] = {}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _hf_task(name: str) -> str | None:
    """Hugging Face 同名模型的任務標示；查無同名或沒標示回 None，連線失敗回 '查詢失敗'（不快取）。"""
    hit = _cache.get(name)
    if hit and time.time() - hit[0] < _CACHE_SEC:
        return hit[1]
    wanted = re.sub(r"[-_](FP8|FP16|AWQ|GPTQ|INT4|INT8)$", "", name, flags=re.I)
    try:
        r = requests.get("https://huggingface.co/api/models", timeout=15,
                         params={"search": wanted, "limit": 50, "sort": "likes", "direction": -1})
        r.raise_for_status()
        same = [m for m in r.json() if _norm(m["id"].split("/")[-1]) == _norm(wanted)]
    except (requests.RequestException, ValueError):
        return "查詢失敗"
    task = max(same, key=lambda m: m.get("likes", 0)).get("pipeline_tag") if same else None
    _cache[name] = (time.time(), task)
    return task


def list_gateway_models() -> str:
    r = llm_client._request("GET", "/models", timeout=20)
    r.raise_for_status()
    models = {m["id"]: m for m in r.json().get("data", [])}
    variants: dict[str, list[str]] = {}
    for i in sorted(models, key=str.lower):
        base = _EFFORT.sub("", i)
        if base != i and base in models:
            variants.setdefault(base, []).append(i[len(base) + 1:])
        else:
            variants.setdefault(i, [])
    names = list(variants)
    with ThreadPoolExecutor(6) as pool:
        tasks = dict(zip(names, pool.map(
            lambda n: None if models[n].get("mode") in _MODE else _hf_task(n), names)))

    out = [f"目前上架 {len(models)} 個名稱，合併思考強度變體後 {len(names)} 個模型（即時查詢）：{llm_client.BASE_URL}"]
    for n in names:
        mode, task = _MODE.get(models[n].get("mode")), tasks[n]
        parts = [f"用途={mode}" if mode else f"官方標示={_TASK.get(task, task) or '查無'}"]
        if not mode:
            parts.append(f"看圖實測={_SCORE[n]}/2" if n in _SCORE else "看圖未實測")
        if models[n].get("max_input_tokens"):
            parts.append(f"輸入上限={models[n]['max_input_tokens']}")
        if variants[n]:
            parts.append("變體=" + "/".join(variants[n]))
        out.append(f"- {n}：" + "；".join(parts))
    out.append(
        f"\n判讀方式：看圖實測日期 {VISION_TESTED_ON}，用純色圖問顏色，只代表看不看得到圖，不代表能力好壞。"
        "回答哪些能看圖時分開列：(1) 官方標示可看圖且實測 2/2 = 確定可以；(2) 官方可看圖但實測不是 2/2 或未實測；"
        "(3) 官方是純文字或查無、但實測答對 = 不確定是模型自己看的，可能由平台代為處理；(4) 實測 0/2 = 不建議。"
        "標示查無或查詢失敗的，不要用名稱猜。以上資料已足夠，不需要再上網搜尋。")
    return "\n".join(out)


TOOL = {
    "list_gateway_models": (
        {"type": "function", "function": {
            "name": "list_gateway_models",
            "description": "即時列出國網中心（NCHC / 國網 / genai gateway，也就是本 bot 使用的模型服務）目前上架的所有模型，"
                           "以及每個模型的用途：能不能看圖、語音辨識、語音合成、embedding、輸入上限。"
                           "使用者問國網或 NCHC 有哪些模型、哪些模型可以看圖或做某件事時，一定先用這個，不要上網搜尋。",
            "parameters": {"type": "object", "properties": {}},
        }},
        list_gateway_models,
    ),
}
