"""Render a completed 2ChO review as one offline HTML file (Python standard library)."""

import argparse
import base64
import json
from datetime import date
from html import escape
from pathlib import Path
from urllib.parse import urlsplit


DECISIONS = {"可定稿", "改后可定稿", "暂缓定稿"}
PRIORITIES = {"必须修改": "must", "待裁决": "pending", "命题优化": "design"}
STYLE = Path(__file__).resolve().parents[1] / "assets" / "report.css"


def field(record, name):
    value = record.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"缺少有效文字字段 {name}")
    return value.strip()


def entries(record, name):
    items = record.get(name, [])
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise ValueError(f"{name} 应为对象列表")
    return items


def description_list(class_name, record, fields):
    rows = [
        f"<div><dt>{label}</dt><dd>{escape(field(record, key))}</dd></div>"
        for label, key in fields
    ]
    return f'<dl class="{class_name}">' + "".join(rows) + "</dl>"


def render_sources(record):
    rows = []
    for source in entries(record, "sources"):
        label = escape(field(source, "label"))
        if source.get("url"):
            url = field(source, "url")
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname or any(c.isspace() for c in url):
                raise ValueError(f"来源链接须为有效的 HTTP/HTTPS 地址：{url}")
            label = f'<a href="{escape(url, quote=True)}">{label}</a>'
        supports = escape(field(source, "supports"))
        rows.append(f"<li><span>{supports}</span>{label}</li>")
    if rows:
        return '<ul class="sources" aria-label="依据来源">' + "".join(rows) + "</ul>"
    return ""


def render_figures(issue, directory):
    figures = []
    for figure in entries(issue, "figures"):
        path = (directory / field(figure, "path")).resolve()
        try:
            path.relative_to(directory)
        except ValueError:
            raise ValueError("配图须位于审稿 JSON 所在目录或其子目录") from None
        data = path.read_bytes()
        if data.startswith(b"\x89PNG\r\n\x1a\n"):
            media_type = "image/png"
        elif data.startswith(b"\xff\xd8\xff"):
            media_type = "image/jpeg"
        else:
            raise ValueError(f"配图须为 PNG 或 JPEG：{path.name}")
        encoded = base64.b64encode(data).decode("ascii")
        alt = escape(field(figure, "alt"), quote=True)
        caption = escape(field(figure, "caption"))
        figures.append(
            f'<figure><img src="data:{media_type};base64,{encoded}" alt="{alt}">'
            f"<figcaption>{caption}</figcaption></figure>"
        )
    return "".join(figures)


def render_issue(issue, anchor, directory):
    kind = field(issue, "kind")
    if kind not in PRIORITIES:
        raise ValueError(f"未知意见类型：{kind}")
    fields = [
        ("原处", "location"),
        ("影响", "impact"),
        ("复核依据", "evidence"),
        ("裁决办法" if kind == "待裁决" else "建议改为", "revision"),
    ]
    title = escape(field(issue, "title"))
    return (
        f'<section class="finding" id="{anchor}"><header>'
        f'<span class="priority {PRIORITIES[kind]}">{kind}</span><h3>{title}</h3></header>'
        + description_list("details", issue, fields)
        + render_sources(issue)
        + render_figures(issue, directory)
        + "</section>"
    )


def render_report(report, directory):
    if not isinstance(report, dict):
        raise ValueError("审稿数据应为 JSON 对象")
    decision = field(report, "decision")
    if decision not in DECISIONS:
        raise ValueError(f"未知定稿意见：{decision}")
    title = escape(field(report, "title"))
    manuscript = escape(field(report, "manuscript"))
    reviewed_on = date.fromisoformat(field(report, "date")).isoformat()
    summary = escape(field(report, "summary"))
    questions = entries(report, "questions")
    if not questions:
        raise ValueError("报告至少需要一个实际审核的题目或可定位的片段")

    articles, links = [], []
    for number, question in enumerate(questions, 1):
        anchor = f"q-{number}"
        label = escape(field(question, "label"))
        links.append(f'<li><a href="#{anchor}">{label}</a></li>')
        judgments = description_list("judgments", question, [("科学性", "science"), ("初赛适配", "fit")])
        issues = [
            render_issue(issue, f"{anchor}-{i}", directory)
            for i, issue in enumerate(entries(question, "issues"), 1)
        ]
        articles.append(
            f'<article id="{anchor}"><h2>{label}</h2>{judgments}'
            + render_sources(question) + "".join(issues) + "</article>"
        )

    nav = ""
    if len(questions) >= 3:
        nav = '<nav aria-label="按题定位"><ul>' + "".join(links) + "</ul></nav>"
    notes = []
    for key, label in [("paper", "整卷安排"), ("limits", "核验范围"), ("history", "版本对照")]:
        if report.get(key):
            content = escape(field(report, key))
            notes.append(f'<section class="note"><h2>{label}</h2><p>{content}</p></section>')

    style = STYLE.read_text(encoding="utf-8")
    return (
        '<!doctype html>\n<html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{title}</title><style>{style}</style></head><body><main>"
        f'<header><h1>{title}</h1><p class="metadata">{manuscript} · '
        f'<time datetime="{reviewed_on}">{reviewed_on}</time></p>'
        f'<p class="decision">{decision}</p><p class="summary">{summary}</p></header>'
        + nav + "\n".join(articles) + "\n".join(notes) + "</main></body></html>\n"
    )


def main():
    parser = argparse.ArgumentParser(description="将审定的反馈排成一份离线 HTML")
    parser.add_argument("review", type=Path, help="审稿 JSON")
    parser.add_argument("output", type=Path, help="新 HTML 文件名")
    args = parser.parse_args()
    try:
        report = json.loads(args.review.read_text(encoding="utf-8-sig"))
        output = render_report(report, args.review.resolve().parent)
        with args.output.open("x", encoding="utf-8") as dest:
            dest.write(output)
    except FileExistsError:
        parser.exit(1, f"文件已存在，请改用新版本名：{args.output}\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"生成失败：{error}\n")
    print(args.output)


if __name__ == "__main__":
    main()
