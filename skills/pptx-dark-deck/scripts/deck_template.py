"""Dark 16:9 PowerPoint builder enforcing solid dark backgrounds and high-contrast text."""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.util import Inches, Pt

BG_DARK = RGBColor(0x0B, 0x12, 0x20)
CARD_DARK = RGBColor(0x15, 0x20, 0x36)
TEXT_MAIN = RGBColor(0xF1, 0xF5, 0xF9)
TEXT_MUTED = RGBColor(0x94, 0xA3, 0xB8)
ACCENT = RGBColor(0x38, 0xBD, 0xF8)
GREEN = RGBColor(0x34, 0xD3, 0x99)


def set_dark_bg(slide, color: RGBColor = BG_DARK) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


def add_title_slide(prs: Presentation, title: str, subtitle: str) -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_dark_bg(slide)
    bar = slide.shapes.add_shape(1, Inches(0.8), Inches(1.9), Inches(1.2), Inches(0.1))
    bar.fill.solid()
    bar.fill.fore_color.rgb = ACCENT
    bar.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(0.8), Inches(2.2), Inches(11.7), Inches(1.6))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = title
    p.font.size = Pt(44)
    p.font.bold = True
    p.font.color.rgb = TEXT_MAIN

    sb = slide.shapes.add_textbox(Inches(0.8), Inches(4.0), Inches(10.8), Inches(1.2))
    stf = sb.text_frame
    stf.word_wrap = True
    sp = stf.paragraphs[0]
    sp.text = subtitle
    sp.font.size = Pt(20)
    sp.font.color.rgb = TEXT_MUTED


def add_bullets_slide(prs: Presentation, title: str, bullets: list[str], kicker: str = "") -> None:
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    set_dark_bg(slide)
    if kicker:
        kb = slide.shapes.add_textbox(Inches(0.8), Inches(0.45), Inches(11.7), Inches(0.35))
        kp = kb.text_frame.paragraphs[0]
        kp.text = kicker.upper()
        kp.font.size = Pt(12)
        kp.font.bold = True
        kp.font.color.rgb = GREEN

    tb = slide.shapes.add_textbox(Inches(0.8), Inches(0.8), Inches(11.7), Inches(0.9))
    tp = tb.text_frame.paragraphs[0]
    tp.text = title
    tp.font.size = Pt(32)
    tp.font.bold = True
    tp.font.color.rgb = TEXT_MAIN

    card = slide.shapes.add_shape(1, Inches(0.8), Inches(1.85), Inches(11.7), Inches(4.85))
    card.fill.solid()
    card.fill.fore_color.rgb = CARD_DARK
    card.line.color.rgb = ACCENT
    card.line.width = Pt(1)

    bb = slide.shapes.add_textbox(Inches(1.15), Inches(2.15), Inches(11.0), Inches(4.25))
    bf = bb.text_frame
    bf.word_wrap = True
    for i, item in enumerate(bullets):
        p = bf.paragraphs[0] if i == 0 else bf.add_paragraph()
        p.text = f"- {item}"
        p.font.size = Pt(20)
        p.font.color.rgb = TEXT_MAIN
        p.space_after = Pt(14)


def build_deck(spec: dict, out_path: Path) -> dict:
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    add_title_slide(prs, spec.get("title", "Presentation"), spec.get("subtitle", ""))
    for s in spec.get("slides", []):
        add_bullets_slide(prs, s.get("title", ""), s.get("bullets", []), s.get("kicker", ""))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out_path))
    bg_rgb = [str(sl.background.fill.fore_color.rgb) for sl in prs.slides]
    return {"ok": True, "path": str(out_path), "slides": len(prs.slides), "bytes": out_path.stat().st_size, "bg_rgb": bg_rgb}


def main() -> int:
    p = argparse.ArgumentParser(description="Build a dark 16:9 PPTX deck")
    p.add_argument("--spec", default="", help="JSON spec file")
    p.add_argument("--out", default="outputs/deck.pptx", help="Output .pptx path")
    p.add_argument("--demo", action="store_true", help="Generate a 3-slide dark demo deck")
    args = p.parse_args()

    if args.demo:
        spec = {
            "title": "Indra Setu",
            "subtitle": "Local-first AI harness with verifiable proof",
            "slides": [
                {"kicker": "Architecture", "title": "Core Capabilities", "bullets": ["Local-first execution with RBAC guardrails", "Tool-loop hard stops and proof receipts", "25 compact skills for small models"]},
                {"kicker": "Verification", "title": "Evidence First", "bullets": ["Check exit_code == 0 before claiming success", "Verify disk files exist before previewing", "Keep final outputs inside outputs/"]},
            ],
        }
    elif args.spec:
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    else:
        print("Provide --spec file.json or --demo", file=sys.stderr)
        return 2

    info = build_deck(spec, Path(args.out).resolve())
    print(json.dumps(info, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
