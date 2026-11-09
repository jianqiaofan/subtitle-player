from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import parse_qs, urlparse

_BV_RE = re.compile(r"BV[\w]+", re.I)
_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)
# 一次补齐的上限，避免页码填错时把上千条任务灌进列表。
_MAX_PAGE_SPAN = 500
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)


def extract_bvid(url: str) -> str | None:
    m = _BV_RE.search(url or "")
    return m.group(0) if m else None


def _first_url(text: str) -> str:
    m = _URL_RE.search(text or "")
    return m.group(0) if m else (text or "").strip()


def _page_number(url: str) -> int:
    """B 站分 P 用查询参数 p；省略时播放器打开的是第 1 分 P。"""
    raw = (parse_qs(urlparse(url).query).get("p") or ["1"])[0]
    try:
        page = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("分P序号必须是整数") from exc
    if page < 1:
        raise ValueError("分P序号必须从 1 开始")
    return page


def expand_bilibili_page_range(start_text: str, end_text: str) -> list[str]:
    """把同一 BV 的起止链接补成含两端的全部分 P 链接，页码按从小到大排列。"""
    start_url = _first_url(start_text)
    end_url = _first_url(end_text)
    if not start_url or not end_url:
        raise ValueError("请填写起始链接和结束链接")

    start_bvid = extract_bvid(start_url)
    end_bvid = extract_bvid(end_url)
    if not start_bvid or not end_bvid:
        raise ValueError("请输入两条 B 站视频链接，需要能看到 BV 号")
    if start_bvid.lower() != end_bvid.lower():
        raise ValueError("两条链接必须是同一个视频（BV 号相同）")

    start_page = _page_number(start_url)
    end_page = _page_number(end_url)
    first, last = sorted((start_page, end_page))
    count = last - first + 1
    if count > _MAX_PAGE_SPAN:
        raise ValueError(f"一次最多补齐 {_MAX_PAGE_SPAN} 集，请缩小起止页码")

    return [
        f"https://www.bilibili.com/video/{start_bvid}/?p={page}"
        for page in range(first, last + 1)
    ]


def _http_json(url: str) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _UA,
            "Referer": "https://www.bilibili.com",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_ugc_season(bvid: str) -> dict[str, Any] | None:
    """若该稿件属于 UP 主合集，返回合集信息与全部剧集列表。"""
    data = _http_json(f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}")
    if data.get("code") != 0:
        raise RuntimeError(data.get("message") or "B 站接口返回错误")
    view = data.get("data") or {}
    season = view.get("ugc_season")
    if not season:
        return None

    owner = view.get("owner") or {}
    mid = owner.get("mid")
    sid = season.get("id")
    episodes: list[dict[str, Any]] = []
    for section in season.get("sections") or []:
        for ep in section.get("episodes") or []:
            ep_bvid = ep.get("bvid")
            if not ep_bvid:
                continue
            title = ep.get("title") or ep.get("page", {}).get("part") or ep_bvid
            episodes.append(
                {
                    "bvid": ep_bvid,
                    "title": title,
                    "url": f"https://www.bilibili.com/video/{ep_bvid}",
                }
            )

    if not episodes or not mid or not sid:
        return None

    return {
        "season_id": sid,
        "title": season.get("title") or "合集",
        "mid": mid,
        "count": len(episodes),
        "episodes": episodes,
        "collection_url": (
            f"https://space.bilibili.com/{mid}/lists/{sid}?type=season"
        ),
        "current_bvid": bvid,
    }


def resolve_collection_from_url(url: str) -> dict[str, Any] | None:
    """单视频链接 → 合集；已是合集链接则交给 yt-dlp，这里返回 None。"""
    if "collectiondetail" in url or "/lists/" in url:
        return None
    bvid = extract_bvid(url)
    if not bvid:
        return None
    try:
        return fetch_ugc_season(bvid)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, RuntimeError):
        return None
