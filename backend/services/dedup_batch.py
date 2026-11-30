from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from .model_config import chat_endpoint

BATCH_SIZE = 8
MAX_CONCURRENCY = 16
RULE_VERSION = 'pair-batch-v1'
RELATIONS = {'same_event', 'updated_event', 'related_topic', 'different'}


def parse_batch_response(content: str, expected: set[str]) -> dict[str, dict]:
    text = (content or '').strip()
    if text.startswith('```'):
        text = text.split('\n', 1)[-1].rsplit('```', 1)[0]
    obj = json.loads(text)
    rows = obj.get('results') if isinstance(obj, dict) else None
    if not isinstance(rows, list):
        raise ValueError('模型未返回结果列表')
    parsed: dict[str, dict] = {}
    seen: set[str] = set()
    invalid: set[str] = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get('pair_id'), str):
            continue
        key = row['pair_id']
        if key not in expected:
            continue
        if key in seen:
            invalid.add(key)
            parsed.pop(key, None)
            continue
        seen.add(key)
        confidence = row.get('confidence')
        if (row.get('relation') not in RELATIONS or isinstance(confidence, bool)
                or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1):
            invalid.add(key)
            continue
        parsed[key] = row
    for key in invalid:
        parsed.pop(key, None)
    return parsed


async def review_batches(records: dict[int, dict], pairs: list[dict], configs: list[Any],
                         deadline: float, progress=None) -> tuple[dict[str, dict], str]:
    """Review immutable snapshots; unreturned or invalid pairs remain unresolved."""
    loop = asyncio.get_running_loop()
    pending = [pairs[i:i + BATCH_SIZE] for i in range(0, len(pairs), BATCH_SIZE)]
    results: dict[str, dict] = {}
    errors: list[str] = []
    semaphore = asyncio.Semaphore(MAX_CONCURRENCY)
    system = ('逐对判断科学动态是否同一事件。relation仅可为same_event、updated_event、related_topic、different。'
              '仅同机构、模型系列或研究方向不代表同一事件。返回JSON对象：'
              '{"results":[{"pair_id":"原样返回","relation":"different","confidence":0.9,'
              '"preferred_record_id":1,"preferred_category":"栏目名","reason":"理由","evidence_codes":[]}]}。'
              '每个pair_id恰好返回一次；preferred_record_id必须是该对中的记录ID。')
    async with httpx.AsyncClient(trust_env=False) as client:
        async def one(batch: list[dict]) -> None:
            async with semaphore:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    return
                ids = {x['left'] for x in batch} | {x['right'] for x in batch}
                payload = {'messages': [{'role':'system','content':system}, {'role':'user','content':json.dumps(
                    {'records':[records[i] for i in sorted(ids)], 'pairs':batch},ensure_ascii=False)}],
                    'stream':False,'temperature':0,'max_tokens':2500,
                    'chat_template_kwargs':{'enable_thinking':False}}
                expected = {x['pair_id'] for x in batch}
                for cfg in configs:
                    remaining = deadline - loop.time()
                    if remaining <= 0:
                        return
                    request = dict(payload, model=cfg.model)
                    try:
                        response = await client.post(chat_endpoint(cfg.base_url),
                            headers={'Authorization':f'Bearer {cfg.api_key}'} if cfg.api_key else {},
                            json=request, timeout=min(remaining, 30.0))
                        response.raise_for_status()
                        body = response.json()['choices'][0]['message']['content']
                        accepted = parse_batch_response(body, expected)
                        for value in accepted.values():
                            value['_model'] = cfg.model
                            value['_slot'] = cfg.slot
                        results.update(accepted)
                        if len(accepted) != len(expected): errors.append('模型返回不完整或无效')
                        return
                    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
                        continue
                errors.append('模型请求失败')
        tasks = [asyncio.create_task(one(batch)) for batch in pending]
        try:
            while tasks:
                remaining = deadline - loop.time()
                if remaining <= 0: break
                done, waiting = await asyncio.wait(tasks, timeout=remaining, return_when=asyncio.FIRST_COMPLETED)
                if not done: break
                tasks = list(waiting)
                if progress: progress(len(results), len(pairs))
        finally:
            for task in tasks: task.cancel()
            if tasks: await asyncio.gather(*tasks, return_exceptions=True)
    return results, '；'.join(sorted(set(errors)))
