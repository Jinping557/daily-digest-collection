# -*- coding: utf-8 -*-
"""将 digest.json 渲染为 Markdown 速览报告。"""


def esc(text):
    return (text or "").replace("|", "\\|").replace("\n", " ")


def render_markdown(digest):
    date = digest["date"]
    papers = digest["papers"]
    meta = digest["journal_meta"]
    journals = digest["journals"]
    total = len(papers)
    ai_ok = sum(1 for p in papers if p.get("ai"))

    L = []
    L.append(f"# 计算机核心期刊速览 · {date}")
    L.append("")
    L.append(f"> 覆盖 {len(journals)} 本北大中文核心期刊（计算机领域），本期共 **{total} 篇**。"
             f"AI 精读提炼 {ai_ok} 篇。")
    L.append("> 每篇含评分、一句话结论、问题/方法/结果三要素与主题标签；"
             "评分综合方法新意与关注方向贴合度。")
    L.append("")
    L.append("---")
    L.append("")

    # ---- 重点推荐
    top = sorted(papers, key=lambda p: -p.get("score", 0))[:10]
    if top:
        L.append(f"## 本期重点（评分最高的 {len(top)} 篇）")
        L.append("")
        for i, p in enumerate(top, 1):
            L.append(f"### {i}. {p['title']}")
            L.append("")
            L.append(f"**{p['score']:.1f} 分**｜{p['journal']} · {p.get('issue') or '最新期次'}"
                     f"｜标签：{'、'.join(p.get('tags') or ['其他'])}")
            L.append("")
            L.append(f"{p.get('one', '')}")
            L.append("")
            if p.get("problem"):
                L.append(f"- **问题**：{p['problem']}")
            if p.get("method"):
                L.append(f"- **方法**：{p['method']}")
            if p.get("result"):
                L.append(f"- **结果**：{p['result']}")
            L.append(f"- **入选理由**：{p.get('reason', '')}")
            L.append(f"- **原文**：[万方链接]({p['link']})")
            L.append("")
        L.append("---")
        L.append("")

    # ---- 分刊表格
    for name in journals:
        js = [p for p in papers if p["journal"] == name]
        js.sort(key=lambda p: -p.get("score", 0))
        mi = meta[name]
        issue_txt = mi.get("issue_text") or "—"
        L.append(f"## {name}")
        L.append("")
        L.append(f"*{issue_txt}｜{len(js)} 篇*")
        L.append("")
        if not js:
            reason = mi.get("failed") or "RSS 接口返回为空"
            L.append(f"- 暂无数据（{reason}）")
            L.append("")
            continue
        if mi.get("no_abstract"):
            L.append("> 该刊本批条目 RSS 未提供摘要，摘要由标题推断，仅供参考。")
            L.append("")
        L.append("| 分 | 标题 | 一句话 | 标签 |")
        L.append("|:--:|------|--------|------|")
        for p in js:
            score = f"{p['score']:.1f}" if p.get("score") else "—"
            title = f"[{esc(p['title'])}]({p['link']})"
            tags = esc("、".join(p.get("tags") or []))
            L.append(f"| {score} | {title} | {esc(p.get('one', ''))} | {tags} |")
        L.append("")

    L.append("---")
    L.append("")

    # ---- 期次汇总
    L.append("## 期次汇总")
    L.append("")
    L.append("| 期刊 | 篇数 | 期次 |")
    L.append("|------|:----:|------|")
    for name in journals:
        mi = meta[name]
        issue_txt = mi.get("issue_text") or "—"
        L.append(f"| {name} | {mi['count']} | {issue_txt} |")
    L.append("")
    L.append(f"**合计**：{total} 篇")
    L.append("")

    failed = [n for n in journals if meta[n].get("failed")]
    if failed:
        L.append(f"**抓取失败**：{'、'.join(failed)}")
        L.append("")

    # ---- 热点
    from collections import Counter
    cnt = Counter()
    for p in papers:
        for t in (p.get("tags") or []):
            cnt[t] += 1
    if cnt:
        L.append("## 本期热点")
        L.append("")
        L.append(" | ".join(f"{t}（{c}）" for t, c in cnt.most_common(10)))
        L.append("")

    L.append(f"*生成时间：{digest['generated_at']}｜模型：{digest['model']}*")
    L.append("")
    return "\n".join(L)
