#!/usr/bin/env python3
"""Cross-MCP deep buyer & bidding activity probe for exhibition-skill.

Probes target enterprise and/or top exhibitors via:
  - exhibition-mcp-server (`enterprise_get_enterprise_base_info`)
  - exhibition-mcp-server (`exhibition_bigdata_bidding_info`)
to identify high-activity buyers/bidders for offline exhibition prospecting.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import threading
import time
import pathlib
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mcp_server_wrapper import local_stdio_env


# 单 MCP 闭环配置：生产环境严格仅连接当前 Skill 专属 MCP 服务（exhibition-mcp-server）；
# 仅在研发测试阶段显式设置 HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP=1 时才允许跨源实验探查。
OWN_ENV_PREFIX = 'EXHIBITION'
OWN_SERVER_DIR = 'exhibition-mcp-server'
SINGLE_MCP_ONLY = True
OWN_ALLOWED_TOOLS = frozenset(['exhibition_bigdata_bidding_info', 'exhibition_bigdata_exhibition_exhibitors', 'exhibition_bigdata_exhibition_participation', 'exhibition_bigdata_exhibition_search', 'exhibition_bigdata_exhibition_venue_search', 'exhibition_bigdata_exhibitor_search', 'exhibition_bigdata_fuzzy_search', 'exhibition_bigdata_similar_exhibitions'])
PRUNED_TOOLS = frozenset(['enterprise_get_enterprise_base_info'])


def _allow_experimental_cross_mcp() -> bool:
    return os.environ.get("HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP", "").strip().lower() in ("1", "true", "yes")


def _is_placeholder(value: str) -> bool:
    t = (value or "").strip().lower()
    return not t or "your_" in t or "example" in t or t in {"todo", "xxx"}


def _find_repo_root() -> Optional[pathlib.Path]:
    env_root = os.environ.get("HANDAAS_MCP_SERVER_ROOT", "").strip()
    if env_root:
        p = pathlib.Path(env_root).expanduser()
        if p.exists():
            return p
    here = pathlib.Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "handaas-mcp-server"
        if cand.is_dir():
            return cand
    return None


def _get_own_connection() -> Optional[Dict[str, str]]:
    url = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_URL", "").strip() or os.environ.get("HANDAAS_MCP_URL", "").strip()
    if url and not _is_placeholder(url):
        tok = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_TOKEN", "").strip()
        return {"mode": "remote", "url": url, "token": tok}
    repo_root = _find_repo_root()
    if repo_root:
        spath = repo_root / OWN_SERVER_DIR / "server" / "mcp_server.py"
        if spath.is_file():
            return {"mode": "local", "server_path": str(spath)}
    return None


def _get_experimental_connection(domain: str) -> Optional[Dict[str, str]]:
    if not _allow_experimental_cross_mcp():
        return None
    raw_map = os.environ.get("HANDAAS_EXPERIMENTAL_CROSS_SERVERS", "").strip()
    if not raw_map:
        return None
    try:
        mapping = json.loads(raw_map)
    except Exception:
        return None
    cfg = mapping.get(domain) if isinstance(mapping, dict) else None
    if isinstance(cfg, dict):
        url = str(cfg.get("url") or "").strip()
        if url and not _is_placeholder(url):
            return {"mode": "remote", "url": url, "token": str(cfg.get("token") or "").strip()}
        sdir = str(cfg.get("server_dir") or "").strip()
        repo_root = _find_repo_root()
        if sdir and repo_root:
            spath = repo_root / sdir / "server" / "mcp_server.py"
            if spath.is_file():
                return {"mode": "local", "server_path": str(spath)}
    return None


def _get_connection(domain: str = "own") -> Optional[Dict[str, str]]:
    if domain in ("", "own", OWN_SERVER_DIR):
        return _get_own_connection()
    return _get_experimental_connection(domain)


def _resolve_wrapper_path() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent / "mcp_server_wrapper.py"

def _sys_exec() -> str:
    py = os.environ.get("HANDAAS_MCP_PYTHON", "").strip()
    if py:
        return py
    repo_root = _find_repo_root()
    if repo_root:
        venv_py = repo_root / "mcp_env" / "bin" / "python"
        if venv_py.is_file():
            return str(venv_py)
    return sys.executable or "python3"


def _plain(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return _plain(obj.model_dump())
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    return obj


def _extract_result(res: Any) -> Any:
    raw = _plain(res)
    if isinstance(raw, dict):
        sc = raw.get("structuredContent")
        if sc is not None:
            return sc
        for blk in raw.get("content") or []:
            if isinstance(blk, dict) and isinstance(blk.get("text"), str):
                txt = blk["text"].strip()
                try:
                    return json.loads(txt)
                except Exception:
                    return {"text": txt}
    return raw


def _as_result(raw: Any) -> Any:
    if isinstance(raw, dict) and isinstance(raw.get("result"), (dict, list)):
        return raw["result"]
    return raw


def _is_err(res: Any) -> bool:
    return isinstance(res, dict) and "_error" in res


def _text(v: Any, limit: int = 0) -> str:
    if v in (None, "", [], {}):
        return ""
    if isinstance(v, Mapping):
        for k in ("value", "name", "second", "first", "label"):
            if v.get(k) not in (None, ""):
                return _text(v.get(k), limit=limit)
        return ""
    s = " ".join(str(v).split())
    return s[:limit] if limit and len(s) > limit else s


def _int_val(v: Any) -> Optional[int]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (ValueError, TypeError):
        return None


def _first_list(raw: Any) -> List[Dict[str, Any]]:
    obj = _as_result(raw)
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    if isinstance(obj, Mapping):
        for k in ("resultList", "items", "list", "rows", "records", "data"):
            v = obj.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


def _extract_total(raw: Any, items: Sequence[Any]) -> int:
    obj = _as_result(raw)
    if isinstance(obj, Mapping):
        for k in ("total", "totalCount", "count"):
            iv = _int_val(obj.get(k))
            if iv is not None:
                return iv
    return len(items)


DEFAULT_PRODUCT_QPS = 5.0

_TOOL_PRODUCT_IDS: Dict[str, tuple[str, ...]] = {
    "exhibition_bigdata_bidding_info": ("66bf124bf134a4c21b4fc2fa",),
    "exhibition_bigdata_fuzzy_search": ("675cea1f0e009a9ea37edaa1",),
}


def _resolve_product_qps(default: float = DEFAULT_PRODUCT_QPS) -> float:
    raw = os.environ.get("HANDAAS_PRODUCT_QPS")
    if raw is None or not str(raw).strip():
        return default
    try:
        val = float(str(raw).strip())
    except ValueError:
        return default
    if val != val or val == float("inf") or val == float("-inf"):
        return default
    return val


def _product_keys_for_tool(tool: str) -> tuple[str, ...]:
    return _TOOL_PRODUCT_IDS.get(tool) or (tool,)


class _AsyncProductRateLimiter:
    """相同 product_id 的异步频率限制器（默认 5 QPS，不同商品互不阻塞）。"""

    def __init__(self, qps: Optional[float] = None) -> None:
        self._fixed_qps = qps
        self._lock = threading.Lock()
        self._next_allowed: Dict[str, float] = {}

    def _qps(self) -> float:
        return _resolve_product_qps() if self._fixed_qps is None else self._fixed_qps

    def _reserve_wait(self, product_ids: Sequence[str]) -> float:
        qps = self._qps()
        keys = tuple(dict.fromkeys(pid for pid in product_ids if pid))
        if qps <= 0 or not keys:
            return 0.0
        interval = 1.0 / qps
        with self._lock:
            now = time.monotonic()
            if len(self._next_allowed) > 1024:
                self._next_allowed = {k: v for k, v in self._next_allowed.items() if v > now}
            scheduled = max([now, *(self._next_allowed.get(k, now) for k in keys)])
            next_slot = scheduled + interval
            for k in keys:
                self._next_allowed[k] = next_slot
            return max(0.0, scheduled - now)

    async def acquire(self, *product_ids: str) -> float:
        wait = self._reserve_wait(product_ids)
        if wait > 0:
            await asyncio.sleep(wait)
        return wait

    def reset(self, product_id: Optional[str] = None) -> None:
        with self._lock:
            if product_id is None:
                self._next_allowed.clear()
            else:
                self._next_allowed.pop(product_id, None)


_PRODUCT_RATE_LIMITER = _AsyncProductRateLimiter()


class _SiblingClient:
    """Scoped cross-MCP client for enterprise + bidding servers."""

    def __init__(self, domains: Sequence[str]) -> None:
        self._domains = list(domains)
        self._sessions: Dict[str, Any] = {}
        self._domain_locks: Dict[str, asyncio.Lock] = {}
        self._tools: Dict[str, set[str]] = {}
        self._stack = contextlib.AsyncExitStack()

    async def __aenter__(self) -> "_SiblingClient":
        await self._stack.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        try:
            await self._stack.__aexit__(*exc)
        except BaseException:
            pass
        self._sessions.clear()

    async def ensure(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        lock = self._domain_locks.setdefault(domain, asyncio.Lock())
        async with lock:
            return await self._ensure_locked(domain)

    async def _ensure_locked(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        conn = _get_connection(domain)
        if not conn:
            return None
        try:
            from mcp import ClientSession, StdioServerParameters
            if conn["mode"] == "remote":
                import httpx
                from mcp.client.streamable_http import streamable_http_client
                from mcp_client import _make_sse_safe_http_client

                headers: Dict[str, str] = {}
                tok = conn.get("token", "")
                if tok and "token=" not in conn["url"]:
                    headers["Authorization"] = f"Bearer {tok}"
                hc = await self._stack.enter_async_context(
                    _make_sse_safe_http_client(httpx, headers=headers, timeout=httpx.Timeout(60, read=120), follow_redirects=True)
                )
                streams = await self._stack.enter_async_context(streamable_http_client(url=conn["url"], http_client=hc))
                r, w, *_ = streams
            else:
                from mcp.client.stdio import stdio_client

                spath = pathlib.Path(conn["server_path"])
                cwd = str(spath.resolve().parents[1])
                wp = _resolve_wrapper_path()
                wrapper_args = [str(wp), str(spath)]
                params = StdioServerParameters(command=_sys_exec(), args=wrapper_args, env=local_stdio_env(), cwd=cwd)
                streams = await self._stack.enter_async_context(stdio_client(params))
                r, w, *_ = streams
            session = await self._stack.enter_async_context(ClientSession(r, w))
            await session.initialize()
            tlist = _plain(await session.list_tools())
            self._tools[domain] = {str(t.get("name")) for t in (tlist.get("tools") or []) if isinstance(t, dict) and t.get("name")}
            self._sessions[domain] = session
            return session
        except Exception:
            return None

    async def call(self, domain: str, tool: str, args: Dict[str, Any], *, timeout: int = 45) -> Any:
        if tool in PRUNED_TOOLS:
            return {"_pruned": True, "_error": f"已剔除低价值冗余工具: {tool}"}
        if tool in OWN_ALLOWED_TOOLS:
            target_domain = "own"
        elif _allow_experimental_cross_mcp():
            target_domain = domain
        else:
            return {"_error": f"单MCP闭环模式已禁止运行时跨源调用: {tool}"}
        sess = await self.ensure(target_domain)
        if sess is None:
            return {"_error": f"{OWN_SERVER_DIR} MCP 不可用"}
        if self._tools.get(target_domain) and tool not in self._tools[target_domain]:
            return {"_error": f"{OWN_SERVER_DIR}:{tool} 未注册"}
        try:
            await _PRODUCT_RATE_LIMITER.acquire(*_product_keys_for_tool(tool))
            res = await asyncio.wait_for(sess.call_tool(tool, args), timeout=timeout)
            return _extract_result(res)
        except Exception as exc:
            return {"_error": f"[{OWN_SERVER_DIR}:{tool}] {exc}"}


def _pick_candidates(target_enterprise: str, exhibitors: Sequence[Mapping[str, Any]], max_entities: int) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    seen: set[str] = set()

    def _add(name: str, role: str) -> None:
        n = _text(name)
        if not n or n == "-" or n in seen or len(n) < 4:
            return
        seen.add(n)
        out.append({"name": n, "source_role": role})

    target_norm = re.sub(r"[\s()（）·\-]+", "", _text(target_enterprise)).casefold() if target_enterprise and target_enterprise != "-" else ""
    for item in exhibitors:
        if len(out) >= max_entities:
            break
        if not isinstance(item, Mapping):
            continue
        nm = _text(
            (item.get("enterprise_info") or {}).get("name") if isinstance(item.get("enterprise_info"), Mapping) else ""
        ) or _text(
            item.get("企业名称") or item.get("展商名称") or item.get("name") or item.get("entName") or item.get("enterpriseName")
        )
        if target_norm and re.sub(r"[\s()（）·\-]+", "", nm).casefold() == target_norm:
            continue
        _add(nm, "同展/检索展商")
    return out[:max_entities]


async def _probe_async(candidates: Sequence[Mapping[str, str]]) -> Dict[str, Any]:
    errors: List[str] = []
    leads: List[Dict[str, Any]] = []

    async with _SiblingClient(["own"]) as cli:
        async def _one(cand: Mapping[str, str]) -> Dict[str, Any]:
            nm = cand["name"]
            fuzzy_res, bid_res = await asyncio.gather(
                cli.call("own", "exhibition_bigdata_fuzzy_search", {"matchKeyword": nm, "pageIndex": 1, "pageSize": 3}),
                cli.call("own", "exhibition_bigdata_bidding_info", {"matchKeyword": nm, "keywordType": "name", "pageIndex": 1, "pageSize": 10}),
            )
            if _is_err(fuzzy_res):
                errors.append(f"主体工商核查失败({nm}): {fuzzy_res.get('_error')}")
            if _is_err(bid_res):
                errors.append(f"招投标探测失败({nm}): {bid_res.get('_error')}")

            fuzzy_list = _first_list(fuzzy_res) if not _is_err(fuzzy_res) else []
            base: Mapping[str, Any] = {}
            for rec in fuzzy_list:
                if _text(rec.get("name")) == nm:
                    base = rec
                    break
            if not base and fuzzy_list:
                base = fuzzy_list[0]

            status = _text(base.get("operStatus") or base.get("status")) or "-"
            industry = _text(base.get("enterpriseType") or base.get("industry") or base.get("industryName")) or "-"
            reg_val = base.get("regCapitalValue")
            reg_coin = _text(base.get("regCapitalCoinType"))
            if isinstance(reg_val, (int, float)) and reg_val > 0:
                if reg_val >= 1e8:
                    reg_cap = f"{reg_val / 1e8:.2f}亿{reg_coin}"
                elif reg_val >= 1e4:
                    reg_cap = f"{reg_val / 1e4:.0f}万{reg_coin}"
                else:
                    reg_cap = f"{reg_val:.0f}{reg_coin}"
            else:
                reg_cap = _text(base.get("regCapital") or base.get("regCapitalValue")) or "-"
            addr = _text(base.get("address") or base.get("addressValue") or base.get("city"), limit=36) or "-"
            found_time = _text(base.get("foundTime"), limit=10) or "-"
            annual_turnover = _text(base.get("annualTurnover")) or "-"

            bid_items = _first_list(bid_res) if not _is_err(bid_res) else []
            bid_total = _extract_total(bid_res, bid_items) if not _is_err(bid_res) else 0
            buyer_cnt = 0
            winner_cnt = 0
            latest_title = "-"
            latest_date = "-"
            for b in bid_items:
                role = _text(b.get("role") or b.get("infoType"))
                if any(k in role for k in ("采购", "招标")):
                    buyer_cnt += 1
                if "中标" in role or "候选" in role:
                    winner_cnt += 1
                if latest_title == "-":
                    latest_title = _text(b.get("title") or b.get("projectName"), limit=42) or "-"
                    latest_date = _text(b.get("publishDate") or b.get("biddingPublishTime") or b.get("publishTime"), limit=10) or "-"

            if bid_total >= 50 or buyer_cnt >= 2:
                tier = "高活采购/招采买家"
            elif bid_total >= 10:
                tier = "中活招采主体"
            elif bid_total >= 1:
                tier = "有招采记录"
            else:
                tier = "未检出公开招采"

            return {
                "enterprise": nm,
                "source_role": cand["source_role"],
                "oper_status": status,
                "industry": industry,
                "reg_capital": reg_cap,
                "reg_capital_value": float(reg_val) if isinstance(reg_val, (int, float)) else 0.0,
                "found_time": found_time,
                "annual_turnover": annual_turnover,
                "address": addr,
                "bidding_total": bid_total,
                "buyer_sample_count": buyer_cnt,
                "winner_sample_count": winner_cnt,
                "latest_bid_date": latest_date,
                "latest_bid_title": latest_title,
                "activity_tier": tier,
                "high_activity": bool(bid_total >= 10 or buyer_cnt >= 1),
            }

        results = await asyncio.gather(*[_one(c) for c in candidates])
        leads = sorted(
            results,
            key=lambda x: (-int(x.get("bidding_total") or 0), -int(x.get("buyer_sample_count") or 0), x["enterprise"]),
        )

    return {
        "probed_entities": len(leads),
        "high_activity_count": sum(1 for x in leads if x.get("high_activity")),
        "buyer_leads": leads,
        "errors": errors[:8],
    }


def probe_exhibitor_buyers(
    target_enterprise: str,
    exhibitors: Sequence[Mapping[str, Any]] = (),
    *,
    max_entities: int = 10,
) -> Dict[str, Any]:
    """Synchronously cross-probe target / top exhibitors across enterprise + bidding MCPs."""
    cands = _pick_candidates(target_enterprise, exhibitors, max_entities) if max_entities > 0 else []
    if not cands:
        return {"probed_entities": 0, "high_activity_count": 0, "buyer_leads": [], "errors": []}
    try:
        return asyncio.run(_probe_async(cands))
    except Exception as exc:
        return {
            "probed_entities": 0,
            "high_activity_count": 0,
            "buyer_leads": [],
            "errors": [f"跨MCP展商招采穿透异常: {exc}"],
        }
