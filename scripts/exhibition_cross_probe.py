#!/usr/bin/env python3
"""Cross-MCP deep buyer & bidding activity probe for exhibition-skill.

Probes target enterprise and/or top exhibitors via:
  - enterprise-mcp-server (`enterprise_get_enterprise_base_info`)
  - bidding-mcp-server (`bid_bigdata_bidding_info`)
to identify high-activity buyers/bidders for offline exhibition prospecting.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import pathlib
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence


_SERVER_MAP = {
    "enterprise": ("ENTERPRISE", "enterprise-mcp-server"),
    "bidding": ("BIDDING", "bidding-mcp-server"),
}


def _find_repo_root() -> Optional[pathlib.Path]:
    env_root = os.environ.get("HANDAAS_MCP_SERVER_ROOT")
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


def _get_connection(domain: str) -> Optional[Dict[str, str]]:
    prefix, server_dir = _SERVER_MAP[domain]
    url = os.environ.get(f"{prefix}_MCP_URL", "").strip()
    tok = os.environ.get(f"{prefix}_MCP_TOKEN", "").strip()
    if url:
        return {"mode": "remote", "url": url, "token": tok}
    repo_root = _find_repo_root()
    if repo_root:
        spath = repo_root / server_dir / "server" / "mcp_server.py"
        if spath.is_file():
            return {"mode": "local", "server_path": str(spath)}
    return None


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


class _SiblingClient:
    """Scoped cross-MCP client for enterprise + bidding servers."""

    def __init__(self, domains: Sequence[str]) -> None:
        self._domains = list(domains)
        self._sessions: Dict[str, Any] = {}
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
        conn = _get_connection(domain)
        if not conn:
            return None
        try:
            from mcp import ClientSession, StdioServerParameters
            if conn["mode"] == "remote":
                import httpx
                from mcp.client.streamable_http import streamable_http_client

                headers: Dict[str, str] = {}
                tok = conn.get("token", "")
                if tok and "token=" not in conn["url"]:
                    headers["Authorization"] = f"Bearer {tok}"
                hc = await self._stack.enter_async_context(
                    httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(60, read=120), follow_redirects=True)
                )
                streams = await self._stack.enter_async_context(streamable_http_client(url=conn["url"], http_client=hc))
                r, w, *_ = streams
            else:
                from mcp.client.stdio import stdio_client

                spath = pathlib.Path(conn["server_path"])
                cwd = str(spath.resolve().parents[1])
                wrapper = str(pathlib.Path(__file__).resolve().parents[2] / "assets" / "mcp_server_wrapper.py")
                params = StdioServerParameters(command=_sys_exec(), args=[wrapper, str(spath)], env=None, cwd=cwd)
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
        sess = await self.ensure(domain)
        if sess is None:
            return {"_error": f"{domain} MCP 不可用"}
        if self._tools.get(domain) and tool not in self._tools[domain]:
            return {"_error": f"{domain}:{tool} 未注册"}
        try:
            res = await asyncio.wait_for(sess.call_tool(tool, args), timeout=timeout)
            return _extract_result(res)
        except Exception as exc:
            return {"_error": f"[{domain}:{tool}] {exc}"}


def _pick_candidates(target_enterprise: str, exhibitors: Sequence[Mapping[str, Any]], max_entities: int) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    seen: set[str] = set()

    def _add(name: str, role: str) -> None:
        n = _text(name)
        if not n or n == "-" or n in seen or len(n) < 4:
            return
        seen.add(n)
        out.append({"name": n, "source_role": role})

    if target_enterprise and target_enterprise != "-":
        _add(target_enterprise, "目标主体")
    for item in exhibitors:
        if len(out) >= max_entities:
            break
        if not isinstance(item, Mapping):
            continue
        nm = _text(item.get("企业名称") or item.get("name") or item.get("entName") or item.get("enterpriseName"))
        _add(nm, "同展/检索展商")
    return out[:max_entities]


async def _probe_async(candidates: Sequence[Mapping[str, str]]) -> Dict[str, Any]:
    errors: List[str] = []
    leads: List[Dict[str, Any]] = []

    async with _SiblingClient(["enterprise", "bidding"]) as cli:
        async def _one(cand: Mapping[str, str]) -> Dict[str, Any]:
            nm = cand["name"]
            base_res, bid_res = await asyncio.gather(
                cli.call("enterprise", "enterprise_get_enterprise_base_info", {"keyword": nm}),
                cli.call("bidding", "bid_bigdata_bidding_info", {"matchKeyword": nm, "keywordType": "name", "pageIndex": 1, "pageSize": 10}),
            )
            if _is_err(base_res):
                errors.append(f"工商基础探测失败({nm}): {base_res.get('_error')}")
            if _is_err(bid_res):
                errors.append(f"招投标探测失败({nm}): {bid_res.get('_error')}")

            base = _as_result(base_res) if not _is_err(base_res) else {}
            if not isinstance(base, Mapping):
                base = {}
            status = _text(base.get("operStatus") or base.get("status")) or "-"
            industry = _text(base.get("industry") or base.get("industryName") or base.get("enterpriseIndustry")) or "-"
            reg_cap = _text(base.get("regCapital") or base.get("regCapitalValue")) or "-"
            addr = _text(base.get("address") or base.get("addressValue") or base.get("city"), limit=36) or "-"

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
                if "中标" in role:
                    winner_cnt += 1
                if latest_title == "-":
                    latest_title = _text(b.get("title") or b.get("projectName"), limit=42) or "-"
                    latest_date = _text(b.get("biddingPublishTime") or b.get("publishTime"), limit=10) or "-"

            if bid_total >= 10 or buyer_cnt >= 2:
                tier = "高活采购/招采买家"
            elif bid_total >= 3:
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
                "address": addr,
                "bidding_total": bid_total,
                "buyer_sample_count": buyer_cnt,
                "winner_sample_count": winner_cnt,
                "latest_bid_date": latest_date,
                "latest_bid_title": latest_title,
                "activity_tier": tier,
                "high_activity": bool(bid_total >= 3 or buyer_cnt >= 1),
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
