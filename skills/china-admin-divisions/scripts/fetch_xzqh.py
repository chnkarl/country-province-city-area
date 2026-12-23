#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抓取民政部行政区划代码发布平台（dmfw.mca.gov.cn）的省/市/县三级数据并输出 JSON。

流程：
1. 从页面 HTML 提取当前版本表名 tableName（如 Xzqh20251231）
2. GET  xzqh/getList     —— 整棵三级树
3. POST xzqh/getCodeList —— 逐省/逐市抓取直接子级（默认，用于交叉校验）
4. 两套数据比对一致后，以树为基础生成 6 位标准码的三级嵌套 JSON，并做格式校验

用法：
    python fetch_xzqh.py --out 行政区划.json
    python fetch_xzqh.py --out 行政区划.json --tree-only   # 只用树接口（1 次请求）
    python fetch_xzqh.py --out 行政区划.json --flat        # 额外输出扁平结构
"""
import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date

BASE = "https://dmfw.mca.gov.cn"
PAGE = BASE + "/XzqhVersionPublish.html"
HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": PAGE,
    "X-Requested-With": "XMLHttpRequest",
}
DEFAULT_TABLE = "Xzqh20251231"  # 页面提取失败时的兜底（2025-12-31 版）
DELAY = 0.1                     # 逐级抓取的请求间隔（秒），对服务端友好
TIMEOUT = 60


def log(msg):
    print(msg, flush=True)


def http(url, data=None, extra_headers=None, timeout=TIMEOUT):
    headers = dict(HEADERS)
    if extra_headers:
        headers.update(extra_headers)
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.load(resp)
        except Exception as exc:
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"请求失败 {url}: {last}")


def http_get(url):
    return http(url)


def http_post_form(url, params):
    body = urllib.parse.urlencode(params).encode("utf-8")
    return http(url, data=body, extra_headers={
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    })


def extract_table_name():
    """版本表名硬编码在页面内联脚本里；getVersionList 接口不可依赖。"""
    try:
        req = urllib.request.Request(PAGE, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=30) as resp:
            html = resp.read().decode("utf-8", "replace")
        m = re.search(r"tableName\s*=\s*'([A-Za-z0-9]+)'", html)
        if m:
            return m.group(1)
        log(f"[warn] 页面中未找到 tableName，使用兜底值 {DEFAULT_TABLE}")
    except Exception as exc:
        log(f"[warn] 页面访问失败（{exc}），使用兜底值 {DEFAULT_TABLE}")
    return DEFAULT_TABLE


def fetch_tree():
    resp = http_get(f"{BASE}/xzqh/getList?code=0&trimCode=true&maxLevel=3")
    if resp.get("status") != 200 or not resp.get("data"):
        raise RuntimeError(f"树接口返回异常: {str(resp)[:200]}")
    return resp["data"]


def fetch_children(parent_code, table):
    resp = http_post_form(f"{BASE}/xzqh/getCodeList", {
        "parentCode": parent_code, "placeCode": "", "title": "",
        "tableName": table, "type": "2",
    })
    if resp.get("status") != 200:
        raise RuntimeError(f"列表接口返回异常: {str(resp)[:200]}")
    return resp["data"]


def pad6(code):
    """树的层级码去零（2/4 位）；'资料暂缺' 等特殊值返回 None。"""
    if code is None or not code.isdigit():
        return None
    return code if len(code) == 6 else code.ljust(6, "0")


def norm6(code):
    """列表接口的 9 位码取前 6 位。"""
    return code[:6] if code.isdigit() and len(code) == 9 else code


def crawl_all(provinces, table):
    """按页面真实交互逐级抓取：每省 1 次、每地级市 1 次。

    过滤规则：省级查询保留 level 2/3（丢掉开头的自身条目和直辖市漏出的县级以外的项）；
    市级查询只保留 level 3（东莞等无县级市会漏出第 4 级乡镇/街道）。
    """
    crawl = {}
    n_req = 0
    for p in provinces:
        pc = p["code"]
        if pc == "资料暂缺":
            continue
        kids = [i for i in fetch_children(pc, table) if i["level"] in (2, 3)]
        crawl[pc] = sorted((norm6(i["code"]), i["name"], i["level"]) for i in kids)
        n_req += 1
        time.sleep(DELAY)
        for c in p.get("children") or []:
            if c["level"] == 2:
                kids = [i for i in fetch_children(c["code"], table) if i["level"] == 3]
                crawl[c["code"]] = sorted((norm6(i["code"]), i["name"], i["level"]) for i in kids)
                n_req += 1
                time.sleep(DELAY)
        log(f"[crawl] {p['name']} 完成（累计 {n_req} 次请求）")
    return crawl


def tree_children_norm(node):
    return sorted(
        (pad6(c["code"]), c["name"], c["level"])
        for c in (node.get("children") or [])
        if c["level"] <= 3
    )


def compare(tree_root, crawl):
    provinces = tree_root["children"]
    diffs = 0
    for p in provinces:
        pc = p["code"]
        if pc == "资料暂缺":
            continue
        for node, got in ((p, crawl.get(pc)), ) :
            exp = tree_children_norm(node)
            if got is None:
                diffs += 1
                log(f"[diff] {node['name']}: 逐级抓取结果缺失")
                continue
            if exp != got:
                diffs += 1
                log(f"[diff] {node['name']}: 树 {len(exp)} 条 / 逐级 {len(got)} 条")
                log(f"  树独有: {[x for x in exp if x not in got][:5]}")
                log(f"  逐级独有: {[x for x in got if x not in exp][:5]}")
        for c in p.get("children") or []:
            if c["level"] == 2:
                exp = tree_children_norm(c)
                got = crawl.get(c["code"])
                if got is None:
                    diffs += 1
                    log(f"[diff] {p['name']}/{c['name']}: 逐级抓取结果缺失")
                elif exp != got:
                    diffs += 1
                    log(f"[diff] {p['name']}/{c['name']}: 树 {len(exp)} 条 / 逐级 {len(got)} 条")
                    log(f"  树独有: {[x for x in exp if x not in got][:5]}")
                    log(f"  逐级独有: {[x for x in got if x not in exp][:5]}")
    return diffs


def build_nested(provinces):
    def build(node):
        out = {
            "code": pad6(node["code"]),
            "name": node["name"],
            "level": node["level"],
        }
        if node.get("type"):
            out["type"] = node["type"]
        out["children"] = [
            build(c) for c in (node.get("children") or []) if c["level"] <= 3
        ]
        return out
    return [build(p) for p in provinces]


def to_flat(data):
    rows = []
    def walk(node, parent_code):
        row = {"code": node["code"], "name": node["name"], "level": node["level"]}
        if "type" in node:
            row["type"] = node["type"]
        row["parentCode"] = parent_code
        rows.append(row)
        for c in node["children"]:
            walk(c, node["code"])
    for p in data:
        walk(p, None)
    return rows


def validate(data):
    cnt = Counter()
    seen = set()
    dup = bad_fmt = prefix_bad = 0
    def walk(node, parent):
        nonlocal dup, bad_fmt, prefix_bad
        cnt[node["level"]] += 1
        code = node["code"]
        if code is None:
            pass  # 台湾省
        elif not re.fullmatch(r"\d{6}", code):
            bad_fmt += 1
        elif code in seen:
            dup += 1
        else:
            seen.add(code)
        if parent and code and parent["code"]:
            # 地级对省级、直辖县级对省级比前 2 位；普通县级对地级比前 4 位
            depth = 4 if parent["level"] == 2 else 2
            if code[:depth] != parent["code"][:depth]:
                prefix_bad += 1
        for c in node["children"]:
            walk(c, node)
    for p in data:
        walk(p, None)
    report = {
        "counts": dict(cnt),
        "dup": dup,
        "bad_fmt": bad_fmt,
        "prefix_bad": prefix_bad,
        "null_code": cnt_total(data) - len(seen) - bad_fmt,
    }
    return report


def cnt_total(data):
    n = 0
    def walk(node):
        nonlocal n
        n += 1
        for c in node["children"]:
            walk(c)
    for p in data:
        walk(p)
    return n


def main():
    ap = argparse.ArgumentParser(description="抓取民政部省/市/县三级区划代码为 JSON")
    ap.add_argument("--out", help="输出文件路径（默认 china_admin_divisions_<版本>.json）")
    ap.add_argument("--tree-only", action="store_true", help="跳过逐级交叉校验（仅 1 次请求）")
    ap.add_argument("--flat", action="store_true", help="额外输出扁平结构文件")
    args = ap.parse_args()

    table = extract_table_name()
    log(f"[info] 版本表名: {table}")

    tree = fetch_tree()
    provinces = tree["children"]
    n1 = len(provinces)
    n2 = sum(1 for p in provinces for c in (p.get("children") or []) if c["level"] == 2)
    n3 = sum(1 for p in provinces
             for c in (p.get("children") or [])
             for g in ([c] if c["level"] == 3 else (c.get("children") or [])))
    log(f"[info] 树接口: 省级 {n1} / 地级 {n2} / 县级 {n3}")

    if args.tree_only:
        log("[info] --tree-only 模式：跳过逐级交叉校验")
    else:
        crawl = crawl_all(provinces, table)
        diffs = compare(tree, crawl)
        if diffs:
            log(f"[warn] 两条途径存在 {diffs} 处差异，请人工核对后再使用输出文件")
        else:
            log("[ok] 树接口与逐级接口数据完全一致")

    data = build_nested(provinces)
    report = validate(data)
    if report["dup"] or report["bad_fmt"] or report["prefix_bad"]:
        log(f"[warn] 格式校验发现问题: {report}")
    else:
        log(f"[ok] 校验通过: {report['counts']}，code 唯一且前缀关系正确")

    out_path = args.out or f"china_admin_divisions_{table.replace('Xzqh', '')}.json"
    result = {
        "source": PAGE,
        "sourceVersion": table,
        "sourceVersionNote": "民政部行政区划代码发布平台当前发布版本；代码为 6 位标准区划码",
        "capturedAt": date.today().isoformat(),
        "counts": {
            "provinceLevel": report["counts"].get(1, 0),
            "cityLevel": report["counts"].get(2, 0),
            "countyLevel": report["counts"].get(3, 0),
            "total": cnt_total(data),
        },
        "notes": [
            "直辖市（北京/天津/上海/重庆）无地级层，区县直接挂在省级下，与源网站结构一致",
            "不设县级行政区的市（东莞市、中山市、儋州市、嘉峪关市）无第三级子节点",
            "香港、澳门特别行政区无下级数据；台湾省在源网站中代码标注为“资料暂缺”，此处 code 为 null",
        ],
        "data": data,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    log(f"[done] 已写出 {out_path}")

    if args.flat:
        flat_path = re.sub(r"\.json$", "", out_path) + "_flat.json"
        with open(flat_path, "w", encoding="utf-8") as f:
            json.dump(to_flat(data), f, ensure_ascii=False, indent=2)
        log(f"[done] 已写出 {flat_path}")


if __name__ == "__main__":
    main()
