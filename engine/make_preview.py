#!/usr/bin/env python3
"""生成一个用于检查混剪结果的静态 HTML 页面。

预览页尽量保持简单：读取 manifest.json，链接到生成的 MP4，
并在能找到关键帧时展示每个来源 clip 的截图。
"""

import argparse
import os
from pathlib import Path

from video_tools import html_escape, read_json


def rel(path, base):
    """使用相对路径，这样整个批次目录移动后预览页仍然能打开。"""
    return os.path.relpath(path, base).replace(os.sep, "/")


def render_sources(manifest):
    """汇总每个来源视频在混剪里被使用了多少次。"""
    counts = {}
    for item in manifest:
        for source, count in item["sources"].items():
            counts[source] = counts.get(source, 0) + count
    rows = "\n".join(
        f"<tr><td>{html_escape(source)}</td><td>{count}</td></tr>"
        for source, count in sorted(counts.items(), key=lambda row: (-row[1], row[0]))
    )
    return f"<table><thead><tr><th>Source</th><th>Uses</th></tr></thead><tbody>{rows}</tbody></table>"


def render_clip_strip(item, base_dir):
    """渲染一条混剪所使用的所有 clip 关键帧卡片。"""
    cards = []
    for clip in item["clips"]:
        keyframe = clip.get("keyframe") or ""
        src = rel(keyframe, base_dir) if keyframe and Path(keyframe).exists() else ""
        image = f'<img src="{html_escape(src)}" alt="">' if src else '<div class="missing">No keyframe</div>'
        cards.append(
            f"""
            <div class="clip">
              {image}
              <div class="meta">{html_escape(clip["source"])} · shot {clip["shot"]}</div>
              <div class="meta">{clip["duration"]:.1f}s · {html_escape(clip["role"])}</div>
            </div>
            """
        )
    return "\n".join(cards)


def render_preview(output_dir):
    manifest_path = output_dir / "manifest.json"
    manifest = read_json(manifest_path)
    cards = []
    for index, item in enumerate(manifest, start=1):
        video_src = rel(item["file"], output_dir)
        cards.append(
            f"""
            <section class="mix">
              <div class="mix-head">
                <h2>{index:02d}. {html_escape(Path(item["file"]).name)}</h2>
                <span>strategy {item["strategy"]} · {item["duration_timecode"]}</span>
              </div>
              <video src="{html_escape(video_src)}" controls preload="metadata"></video>
              <div class="clips">{render_clip_strip(item, output_dir)}</div>
            </section>
            """
        )

    html = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Mix Preview</title>
  <style>
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      background: #f6f7f9;
      color: #18202a;
    }}
    header {{
      padding: 24px;
      background: #fff;
      border-bottom: 1px solid #d9dee7;
    }}
    h1, h2 {{ margin: 0; letter-spacing: 0; }}
    header p {{ margin: 8px 0 0; color: #5b6575; }}
    main {{ max-width: 1180px; margin: 0 auto; padding: 24px; }}
    .summary, .mix {{
      background: #fff;
      border: 1px solid #d9dee7;
      border-radius: 8px;
      padding: 16px;
      margin-bottom: 18px;
    }}
    table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ text-align: left; border-bottom: 1px solid #edf0f4; padding: 8px; }}
    .mix-head {{
      display: flex;
      justify-content: space-between;
      gap: 12px;
      align-items: baseline;
      margin-bottom: 12px;
    }}
    .mix-head h2 {{ font-size: 16px; overflow-wrap: anywhere; }}
    .mix-head span {{ color: #5b6575; white-space: nowrap; }}
    video {{
      width: min(360px, 100%);
      max-height: 640px;
      background: #111;
      border-radius: 6px;
    }}
    .clips {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(132px, 1fr));
      gap: 10px;
      margin-top: 12px;
    }}
    .clip {{
      border: 1px solid #e1e5eb;
      border-radius: 6px;
      overflow: hidden;
      background: #fbfcfd;
    }}
    .clip img, .missing {{
      width: 100%;
      aspect-ratio: 9 / 16;
      object-fit: cover;
      display: block;
      background: #dfe4ea;
    }}
    .missing {{
      display: grid;
      place-items: center;
      color: #697386;
      font-size: 12px;
    }}
    .meta {{ font-size: 12px; color: #475161; padding: 6px 8px; overflow-wrap: anywhere; }}
  </style>
</head>
<body>
  <header>
    <h1>Mix Preview</h1>
    <p>{len(manifest)} videos · {html_escape(output_dir)}</p>
  </header>
  <main>
    <section class="summary">
      <h2>Source Usage</h2>
      {render_sources(manifest)}
    </section>
    {"".join(cards)}
  </main>
</body>
</html>
"""
    preview_path = output_dir / "preview.html"
    preview_path.write_text(html, encoding="utf-8")
    return preview_path


def main():
    parser = argparse.ArgumentParser(description="Create an HTML preview for generated mixed videos.")
    parser.add_argument("output", type=Path, help="Directory containing manifest.json")
    args = parser.parse_args()
    preview_path = render_preview(args.output.expanduser().resolve())
    print(f"preview: {preview_path}")


if __name__ == "__main__":
    main()
