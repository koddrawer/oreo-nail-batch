"""
Oreo Nail Batch — phần mềm ghép hàng loạt bộ nail vào ảnh hộp bằng Gemini Batch API + Nano Banana 3 (ảnh 1K).

Đưa vào: thư mục ảnh bộ nail (trên tay hoặc bộ rời) + ảnh hộp nền và/hoặc ảnh bàn tay mẫu.
Nhận về: thư mục ảnh kết quả, mỗi ảnh mang tên ảnh gốc.
Khoá API lưu trong %APPDATA%\\OreoNailBatch\\settings.json trên máy này.
"""

from __future__ import annotations

import base64
import io
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageOps

APP = "Oreo Nail Batch"
VERSION = "1.3.1"
UPDATE_REPO = "koddrawer/oreo-nail-batch"  # repo công khai chứa bản phát hành (Releases) có file OreoNailBatch.exe
EXE_NAME = "OreoNailBatch.exe"
MODEL = "gemini-nano-banana-3"
NAME_MODEL = "gemini-flash-latest"  # đặt tên ngay (không batch) — giống admin oreonails
NAME_BATCH_FALLBACK = ["gemini-2.5-flash-lite", "gemini-2.5-flash"]  # khi không dò được model Flash mới nhất có Batch
NAME_PREFIX = "press_on_nails__"
SIZE = "1K"
USD_PER_IMAGE = 0.0168 + 0.002  # ảnh ra 1K giá Batch + ảnh/chữ đầu vào (ước tính)
VND_PER_USD = 26000
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
JOB_FILE = "_batch_job.json"
DONE = {"JOB_STATE_SUCCEEDED", "JOB_STATE_FAILED", "JOB_STATE_CANCELLED", "JOB_STATE_EXPIRED"}
STATE_VI = {
    "JOB_STATE_PENDING": "đang xếp hàng",
    "JOB_STATE_RUNNING": "đang tạo ảnh",
    "JOB_STATE_SUCCEEDED": "xong",
    "JOB_STATE_FAILED": "thất bại",
    "JOB_STATE_CANCELLED": "đã huỷ",
    "JOB_STATE_EXPIRED": "hết hạn (quá 48 giờ)",
}
RATIOS = {"1:1": 1, "2:3": 2 / 3, "3:2": 3 / 2, "3:4": 3 / 4, "4:3": 4 / 3, "4:5": 4 / 5, "5:4": 5 / 4, "9:16": 9 / 16, "16:9": 16 / 9}

SETTINGS_DIR = Path(os.environ.get("APPDATA") or Path.home() / ".config") / "OreoNailBatch"
SETTINGS = SETTINGS_DIR / "settings.json"


def build_prompt(extra: str, with_layout: bool) -> str:
    """giống nút "Sửa ảnh bằng AI" trong admin oreonails: ảnh 1 = nền hộp, ảnh 2 = bộ nail, ảnh 3 = mẫu bố cục"""
    lines = [
        "Image 1 is the BACKGROUND photo: the shop's product display (here an open clear case with a white card printed with the brand logo). Keep it exactly as it is — same case, card, logo, angle, framing, colors and lighting. Do not redraw, move, crop or change the logo or any part of the background.",
        "Image 2 shows a hand-painted press-on nail set — either worn on a real hand, or as loose nails (on a tray, card, stand, in a box or laid flat). Take only the press-on nails from image 2 (ignore its background, hands, fingers, tray, stickers or any other objects) and keep every nail exactly as it is — same designs, colors, shapes, LENGTHS, proportions, charms and finish. Do not invent, repaint, swap, shorten or slim any nail.",
        "If image 2 shows the nails on a hand, recreate each nail as a whole press-on nail (full nail shape, no finger or skin). If it shows fewer than ten nails (for example one hand of five), use those designs for both rows as a matching left/right pair set.",
        "Image 3 shows ONLY the layout and scale to copy (never its nail designs, colors or text): place the nails from image 2 on the card in image 1 the same way — two rows of five, the long nails lying almost horizontally side by side, each row filling most of the card's width, the top row above the logo and the bottom row below it, both rows slightly overlapping the logo's top and bottom edges."
        if with_layout
        else "Place those nails on the card in image 1 in two rows of five, the long nails lying almost horizontally side by side, each row filling most of the card's width, the top row above the logo and the bottom row below it, both rows slightly overlapping the logo's top and bottom edges.",
        "The nails must be LARGE: the set should cover most of the card, each nail at its full natural length (as long as in image 2 relative to its width), like a close-up product shot — never small, short or with lots of empty card around them. Follow the card's angle and perspective.",
        "Make it look like one real photo: matching light, glossy highlights and soft contact shadows of the nails on the card. Sharp focus, high-end e-commerce product photo.",
        "Return exactly one photorealistic image. Add no other text, letters or watermark.",
    ]
    if extra.strip():
        lines += ["", f"Extra request: {extra.strip()}"]
    return "\n".join(lines)


NAME_INSTRUCTIONS = """You name hand-painted press-on nail sets for an online shop (Oreo Nails, US customers).
Look at the photo and give the set a short, catchy English product name of 2–3 words, in Title Case, like "Midnight Star", "Royal Bloom", "Cherry Kiss".
Base it on the colors, motifs and mood you see. No brand names, no numbers, no emoji, no words like "nails", "set" or "press-on".
Answer with JSON only: {"name":"<name>"}."""


def build_hand_prompt(extra: str) -> str:
    """ảnh 1 = bàn tay mẫu (giữ nguyên), ảnh 2 = bộ nail gốc → khoác bộ nail lên tay mẫu"""
    lines = [
        "Image 1 is the MODEL HAND photo. Keep it exactly as it is — same hand, pose, fingers, skin tone, lighting, background, framing and any props. Only the fingernails change.",
        "Image 2 shows a hand-painted press-on nail set — either worn on a real hand, or as loose nails (on a tray, card, stand, in a box or laid flat). Ignore everything in image 2 except the nails. Put this exact set on the hand in image 1, as if the model is wearing it: copy every nail design exactly — same colors, patterns, hand-painted art, charms, gems and finish (glossy, matte, chrome, cat-eye) — and the same nail SHAPE and LENGTH as in image 2. Do not invent, simplify or swap any design.",
        "Match designs to fingers the way they appear in image 2 (thumb design on the thumb, accent nails on the same fingers). Loose sets are usually arranged thumb to pinky, largest to smallest. If image 2 does not show which finger each nail belongs to, put the plainer designs on thumb, index and pinky and the most decorated accent nails on the middle and ring fingers.",
        "Each nail must sit naturally on its nail bed, following the finger's angle, curve and perspective, with realistic highlights, reflections and a clean cuticle line. Nails that are hidden in image 1 stay hidden.",
        "Return exactly one photorealistic image. Add no text, letters, logo or watermark.",
    ]
    if extra.strip():
        lines += ["", f"Extra request: {extra.strip()}"]
    return "\n".join(lines)


def clean_name(raw: str) -> str:
    """ "  cherry   KISS!! " → "Cherry_Kiss" (chỉ chữ cái/số tiếng Anh, nối bằng _) """
    import re
    words = re.sub(r"[^A-Za-z0-9 ]+", " ", raw).split()
    return "_".join(w[:1].upper() + w[1:].lower() for w in words)[:40].strip("_")


def unique_path(out: Path, stem: str, ext: str, taken: set[str]) -> Path:
    """press_on_nails__Cherry_Kiss.png đã có → press_on_nails__Cherry_Kiss_2.png"""
    n, cand = 1, stem
    while cand.lower() in taken or any((out / f"{cand}.{e}").exists() for e in ("png", "jpg", "jpeg", "webp")):
        n += 1
        cand = f"{stem}_{n}"
    taken.add(cand.lower())
    return out / f"{cand}.{ext}"


def list_photos(folder: str) -> list[Path]:
    p = Path(folder)
    return sorted(x for x in p.iterdir() if x.suffix.lower() in IMAGE_EXT) if p.is_dir() else []


def nearest_ratio(path: Path) -> str:
    with Image.open(path) as im:
        w, h = ImageOps.exif_transpose(im).size
    return min(RATIOS, key=lambda k: abs(RATIOS[k] - w / h))


def shrink_jpeg(path: Path, max_side: int = 2048) -> bytes:
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((max_side, max_side), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=92)
        return buf.getvalue()


def mime_of(path: Path) -> str:
    return {".png": "image/png", ".webp": "image/webp"}.get(path.suffix.lower(), "image/jpeg")


# ---------------------------------------------------------------- Gemini (chạy trong luồng nền)
class Engine:
    def __init__(self, key: str, log):
        from google import genai  # nạp chậm: mở app nhanh hơn

        self.genai = genai
        self.c = genai.Client(api_key=key)
        self.log = log

    def upload_image(self, path: Path) -> dict:
        from google.genai import types

        f = self.c.files.upload(file=str(path), config=types.UploadFileConfig(mime_type=mime_of(path), display_name=path.name))
        return {"file_data": {"mime_type": mime_of(path), "file_uri": f.uri}}

    def submit(self, photos: list[Path], bg: Path | None, layout: Path | None, hand: Path | None, out: Path, extra: str, auto_name: bool = True) -> dict:
        """bg → ảnh hộp; hand → ảnh tay mẫu; có cả hai thì mỗi bộ nail ra 2 ảnh (thư mục hop/ và tay/)"""
        from google.genai import types

        targets = []  # (đuôi key, prompt, ảnh nền đã tải lên, ảnh mẫu bố cục, khung)
        if bg:
            self.log(f"Tải ảnh hộp{' và ảnh mẫu bố cục' if layout else ''} lên Google…")
            layout_part = self.upload_image(layout) if layout else None
            targets.append(("", build_prompt(extra, bool(layout_part)), self.upload_image(bg), layout_part, nearest_ratio(bg)))
        if hand:
            self.log("Tải ảnh tay mẫu lên Google…")
            targets.append(("-tay", build_hand_prompt(extra), self.upload_image(hand), None, nearest_ratio(hand)))
        jsonl = out / "_requests.jsonl"
        keys: dict[str, str] = {}
        with jsonl.open("w", encoding="utf-8") as f:
            for i, p in enumerate(photos):
                base = f"img{i:05d}"
                keys[base] = p.stem
                nail = {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(shrink_jpeg(p)).decode()}}
                for suffix, prompt, scene, layout_part, ratio in targets:
                    parts = [{"text": prompt}, scene, nail] + ([layout_part] if layout_part else [])
                    req = {
                        "contents": [{"role": "user", "parts": parts}],
                        "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"imageSize": SIZE, "aspectRatio": ratio}},
                    }
                    f.write(json.dumps({"key": base + suffix, "request": req}) + "\n")
                if (i + 1) % 10 == 0 or i + 1 == len(photos):
                    self.log(f"Chuẩn bị ảnh {i + 1}/{len(photos)}")
        self.log(f"Gửi danh sách yêu cầu ({jsonl.stat().st_size / 1048576:.0f}MB)…")
        up = self.c.files.upload(file=str(jsonl), config=types.UploadFileConfig(display_name="nail-requests", mime_type="jsonl"))
        job = self.c.batches.create(model=MODEL, src=up.name, config={"display_name": f"oreo-nail-{out.name}"[:60]})
        info = {"job": job.name, "keys": keys, "count": len(photos) * len(targets), "created": time.strftime("%Y-%m-%d %H:%M"),
                "auto_name": auto_name, "split": len(targets) > 1}
        if auto_name:
            try:
                info["name_job"] = self.submit_names(photos, keys, out)
            except Exception as e:  # đặt tên lỗi không chặn job ảnh: ảnh giữ tên gốc
                self.log(f"Không gửi được job đặt tên ({str(e)[:150]}) — sẽ đặt tên sau khi tải ảnh về.")
            (out / "_names.jsonl").unlink(missing_ok=True)
        (out / JOB_FILE).write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        jsonl.unlink(missing_ok=True)
        return info

    def submit_names(self, photos: list[Path], keys: dict[str, str], out: Path) -> str:
        from google.genai import types

        self.log("Gửi job đặt tên ảnh…")
        jsonl = out / "_names.jsonl"
        with jsonl.open("w", encoding="utf-8") as f:
            for key, p in zip(keys, photos):
                req = {
                    "systemInstruction": {"parts": [{"text": NAME_INSTRUCTIONS}]},
                    "contents": [{"role": "user", "parts": [{"text": "Name this set."}, {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(shrink_jpeg(p, 768)).decode()}}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.9},
                }
                f.write(json.dumps({"key": key, "request": req}) + "\n")
        up = self.c.files.upload(file=str(jsonl), config=types.UploadFileConfig(display_name="nail-names", mime_type="jsonl"))
        job, last = None, None
        for model in self.batch_text_models():
            try:
                job = self.c.batches.create(model=model, src=up.name, config={"display_name": f"oreo-names-{out.name}"[:60]})
                self.log(f"Job đặt tên dùng {model}.")
                break
            except Exception as e:
                last = e
        if job is None:
            raise last or RuntimeError("không có model đặt tên")
        jsonl.unlink(missing_ok=True)
        return job.name

    def batch_text_models(self) -> list[str]:
        """model chữ loại Flash có Batch, mới nhất trước (dò từ tài khoản), rồi danh sách dự phòng"""
        found = []
        try:
            for m in self.c.models.list():
                n = (m.name or "").removeprefix("models/")
                acts = m.supported_actions or []
                if "batchGenerateContent" in acts and "flash" in n and not any(x in n for x in ("image", "tts", "audio", "live", "embed", "exp")):
                    found.append(n)
        except Exception:
            pass
        found.sort(key=lambda n: (("preview" not in n), _ver(n), "lite" in n), reverse=True)
        return found[:3] + [m for m in NAME_BATCH_FALLBACK if m not in found[:3]]

    def name_image(self, path: Path) -> str:
        """đặt tên ngay 1 ảnh (không batch) → "Cherry_Kiss" hoặc "" """
        from google.genai import types

        res = self.c.models.generate_content(
            model=NAME_MODEL,
            contents=[types.Part.from_bytes(data=shrink_jpeg(path, 768), mime_type="image/jpeg"), "Name this set."],
            config=types.GenerateContentConfig(system_instruction=NAME_INSTRUCTIONS, response_mime_type="application/json", temperature=0.9),
        )
        raw = res.text or ""
        m = raw[raw.find("{"): raw.rfind("}") + 1]
        try:
            return clean_name(str(json.loads(m).get("name", "")) if m else raw)
        except Exception:
            return clean_name(raw)

    def rename_folder(self, out: Path, files: list[Path]) -> int:
        """đặt tên ngay cho các ảnh chưa có tên dạng press_on_nails__… → số ảnh đã đổi"""
        taken: dict[str, set[str]] = {}
        rows, done = [], 0
        same: dict[str, str] = {}  # ảnh hộp và ảnh tay của cùng 1 bộ → cùng 1 tên
        for i, f in enumerate(files):
            try:
                name = same.get(f.stem) or self.name_image(f)
                same[f.stem] = name
            except Exception as e:
                self.log(f"{f.name}: không đặt được tên ({str(e)[:120]})")
                continue
            if not name:
                continue
            target = unique_path(f.parent, NAME_PREFIX + name, f.suffix.lstrip(".").lower(), taken.setdefault(str(f.parent), set()))
            f.rename(target)
            rows.append(f"{f.relative_to(out).with_suffix('').as_posix()},{target.relative_to(out).as_posix()}")
            done += 1
            self.log(f"Đặt tên {i + 1}/{len(files)}: {target.name}")
        if rows:
            csv = out / "_ten_anh.csv"
            old = [r.split(",", 1) for r in (csv.read_text(encoding="utf-8-sig").splitlines()[1:] if csv.exists() else []) if "," in r]
            by_result = {res: orig for orig, res in old}
            new = {}
            for r in rows:
                stem, res = r.split(",", 1)
                prev = next((k for k in by_result if Path(k).with_suffix("").as_posix() == stem), None)
                new[res] = by_result.pop(prev) if prev else stem
            merged = [f"{o},{r}" for r, o in by_result.items()] + [f"{o},{r}" for r, o in new.items()]
            csv.write_text("anh_goc,anh_ket_qua\n" + "\n".join(merged), encoding="utf-8-sig")
        return done

    def names(self, name_job: str) -> dict[str, str]:
        """chờ job đặt tên xong → {key: "Cherry_Kiss"}; lỗi → {} (ảnh giữ tên gốc)"""
        job = self.c.batches.get(name=name_job)
        while job.state.name not in DONE:
            time.sleep(30)
            job = self.c.batches.get(name=name_job)
        if job.state.name != "JOB_STATE_SUCCEEDED":
            self.log(f"Job đặt tên: {STATE_VI.get(job.state.name, job.state.name)} — ảnh giữ tên gốc.")
            return {}
        text = self.c.files.download(file=job.dest.file_name).decode("utf-8")
        result: dict[str, str] = {}
        for line in text.splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            try:
                parts = row["response"]["candidates"][0]["content"]["parts"]
                raw = "".join(p.get("text", "") for p in parts)
                m = raw[raw.find("{"): raw.rfind("}") + 1]
                name = clean_name(str(json.loads(m).get("name", "")) if m else raw)
                if name:
                    result[row["key"]] = name
            except Exception:
                continue
        return result

    def state(self, name: str):
        return self.c.batches.get(name=name)

    def cancel(self, name: str):
        self.c.batches.cancel(name=name)

    def download(self, job, info: dict, out: Path, names: dict[str, str] | None = None) -> tuple[int, list[str]]:
        names = names or {}
        taken: dict[str, set[str]] = {}
        renamed: list[str] = []
        results = out / "_results.jsonl"
        self.log("Tải kết quả về…")
        self.c.files.download(file=job.dest.file_name, destination=str(results))
        ok, errors = 0, []
        self.unnamed: list[Path] = []
        with results.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                row = json.loads(line)
                key = row.get("key", "")
                base, _, kind = key.partition("-")
                name = info["keys"].get(base, key or "unknown")
                folder = out / ("tay" if kind else "hop") if info.get("split") else (out if not kind else out)
                folder.mkdir(exist_ok=True)
                resp = row.get("response") or {}
                cands = resp.get("candidates") or [{}]
                parts = (cands[0].get("content") or {}).get("parts") or []
                img = next((p.get("inlineData") or p.get("inline_data") for p in parts if p.get("inlineData") or p.get("inline_data")), None)
                if not img:
                    reason = row.get("error") or cands[0].get("finishReason") or (resp.get("promptFeedback") or {}).get("blockReason") or "không có ảnh"
                    errors.append(f"{name}{' (tay mẫu)' if kind else ''}: {reason}")
                    continue
                mime = img.get("mimeType") or img.get("mime_type") or "image/png"
                ext = "jpg" if "jpeg" in mime else mime.split("/")[-1]
                taken_here = taken.setdefault(str(folder), set())
                target = unique_path(folder, NAME_PREFIX + names[base], ext, taken_here) if base in names else unique_path(folder, name, ext, taken_here)
                target.write_bytes(base64.b64decode(img["data"]))
                if base not in names:
                    self.unnamed.append(target)
                renamed.append(f"{name},{target.relative_to(out).as_posix()}")
                ok += 1
        results.unlink(missing_ok=True)
        if renamed:
            (out / "_ten_anh.csv").write_text("anh_goc,anh_ket_qua\n" + "\n".join(renamed), encoding="utf-8-sig")
        if errors:
            (out / "_loi.txt").write_text("\n".join(errors), encoding="utf-8")
        return ok, errors


# ---------------------------------------------------------------- cập nhật
def _ver(t: str) -> tuple:
    import re
    return tuple(int(x) for x in re.findall(r"\d+", t)[:3]) or (0,)


def latest_release() -> dict | None:
    """{"version": "1.3.0", "url": <link tải exe>, "notes": "..."} nếu có bản mới hơn, không thì None"""
    import urllib.request
    req = urllib.request.Request(f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest", headers={"Accept": "application/vnd.github+json", "User-Agent": APP})
    with urllib.request.urlopen(req, timeout=15) as r:
        rel = json.loads(r.read().decode("utf-8"))
    tag = rel.get("tag_name", "")
    asset = next((a for a in rel.get("assets", []) if a.get("name", "").lower() == EXE_NAME.lower()), None)
    if not asset or _ver(tag) <= _ver(VERSION):
        return None
    return {"version": tag.lstrip("vV"), "url": asset["browser_download_url"], "size": asset.get("size", 0), "notes": (rel.get("body") or "").strip()}


def install_update(url: str, progress) -> None:
    """tải exe mới cạnh exe đang chạy, rồi dùng 1 file .bat: chờ app tắt → thay file → mở lại app"""
    import subprocess
    import tempfile
    import urllib.request
    exe = Path(sys.executable)
    new = exe.with_name(exe.stem + ".new.exe")
    req = urllib.request.Request(url, headers={"User-Agent": APP})
    with urllib.request.urlopen(req, timeout=60) as r, new.open("wb") as f:
        total, done = int(r.headers.get("Content-Length") or 0), 0
        while chunk := r.read(1 << 16):
            f.write(chunk)
            done += len(chunk)
            if total:
                progress(done * 100 // total)
    if new.stat().st_size < 1_000_000:
        new.unlink(missing_ok=True)
        raise RuntimeError("File tải về không đúng (quá nhỏ).")
    bat = Path(tempfile.gettempdir()) / "oreo_nail_batch_update.bat"
    bat.write_text(
        "@echo off\r\n"
        f"set PID={os.getpid()}\r\n"
        ":wait\r\n"
        'tasklist /FI "PID eq %PID%" | find "%PID%" >nul && (timeout /t 1 /nobreak >nul & goto wait)\r\n'
        f'move /y "{new}" "{exe}" >nul\r\n'
        f'start "" "{exe}"\r\n'
        'del "%~f0"\r\n',
        encoding="mbcs" if os.name == "nt" else "utf-8",
        newline="",
    )
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(["cmd", "/c", str(bat)], creationflags=flags, close_fds=True)


# ---------------------------------------------------------------- giao diện
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP} {VERSION}")
        self.geometry("760x640")
        self.minsize(640, 560)
        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.watching: str | None = None
        s = self.load_settings()
        self.v_key = tk.StringVar(value=s.get("key", ""))
        self.v_in = tk.StringVar(value=s.get("input", ""))
        self.v_bg = tk.StringVar(value=s.get("background", ""))
        self.v_layout = tk.StringVar(value=s.get("layout", ""))
        self.v_hand = tk.StringVar(value=s.get("hand", ""))
        self.v_out = tk.StringVar(value=s.get("output", ""))
        self.v_info = tk.StringVar(value="")
        self.v_autoname = tk.BooleanVar(value=s.get("auto_name", True))
        self.build()
        for v in (self.v_in, self.v_out, self.v_bg, self.v_hand):
            v.trace_add("write", lambda *_: self.refresh_info())
        self.refresh_info()
        self.after(200, self.pump)
        self.after(1500, lambda: self.check_update(manual=False))
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # -- settings
    def load_settings(self) -> dict:
        try:
            return json.loads(SETTINGS.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def save_settings(self):
        SETTINGS_DIR.mkdir(parents=True, exist_ok=True)
        data = {"key": self.v_key.get().strip(), "input": self.v_in.get(), "background": self.v_bg.get(), "layout": self.v_layout.get(), "hand": self.v_hand.get(), "output": self.v_out.get(),
                "extra": self.t_extra.get("1.0", "end").strip(), "auto_name": self.v_autoname.get()}
        SETTINGS.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    # -- layout
    def build(self):
        pad = {"padx": 10, "pady": 4}
        frm = ttk.Frame(self)
        frm.pack(fill="both", expand=True, padx=8, pady=8)
        frm.columnconfigure(1, weight=1)

        ttk.Label(frm, text="Khoá Gemini API").grid(row=0, column=0, sticky="w", **pad)
        e = ttk.Entry(frm, textvariable=self.v_key, show="•")
        e.grid(row=0, column=1, sticky="ew", **pad)
        self.key_btn = ttk.Button(frm, text="Hiện", width=8, command=lambda: (e.config(show="" if e.cget("show") else "•"), self.key_btn.config(text="Ẩn" if not e.cget("show") else "Hiện")))
        self.key_btn.grid(row=0, column=2, **pad)

        def picker(row, label, var, folder):
            ttk.Label(frm, text=label).grid(row=row, column=0, sticky="w", **pad)
            ttk.Entry(frm, textvariable=var).grid(row=row, column=1, sticky="ew", **pad)

            def choose():
                v = filedialog.askdirectory() if folder else filedialog.askopenfilename(filetypes=[("Ảnh", "*.jpg *.jpeg *.png *.webp")])
                if v:
                    var.set(v)

            ttk.Button(frm, text="Chọn…", width=8, command=choose).grid(row=row, column=2, **pad)

        picker(1, "Thư mục ảnh bộ nail (trên tay hoặc bộ rời)", self.v_in, True)
        picker(2, "Ảnh hộp nền", self.v_bg, False)
        picker(3, "Ảnh mẫu bố cục (cho ảnh hộp)", self.v_layout, False)
        picker(4, "Ảnh bàn tay mẫu", self.v_hand, False)
        picker(5, "Thư mục lưu kết quả", self.v_out, True)

        ttk.Label(frm, text="Yêu cầu thêm (tiếng Anh, tuỳ chọn)").grid(row=6, column=0, sticky="nw", **pad)
        self.t_extra = tk.Text(frm, height=3, wrap="word")
        self.t_extra.grid(row=6, column=1, columnspan=2, sticky="ew", **pad)
        self.t_extra.insert("1.0", self.load_settings().get("extra", ""))

        ttk.Checkbutton(frm, text="Tự đặt tên ảnh (press_on_nails__Ten_Bo_Nail)", variable=self.v_autoname).grid(row=7, column=1, columnspan=2, sticky="e", **pad)
        ttk.Label(frm, textvariable=self.v_info, foreground="#6b4b3e").grid(row=7, column=0, columnspan=2, sticky="w", **pad)

        bar = ttk.Frame(frm)
        bar.grid(row=8, column=0, columnspan=3, sticky="ew", **pad)
        self.b_send = ttk.Button(bar, text="Gửi tạo ảnh", command=self.on_send)
        self.b_send.pack(side="left")
        self.b_check = ttk.Button(bar, text="Kiểm tra / tải kết quả", command=self.on_check)
        self.b_check.pack(side="left", padx=8)
        self.b_cancel = ttk.Button(bar, text="Huỷ job", command=self.on_cancel)
        self.b_cancel.pack(side="left")
        bar2 = ttk.Frame(frm)
        bar2.grid(row=9, column=0, columnspan=3, sticky="ew", **pad)
        ttk.Button(bar2, text="Đặt tên ảnh trong thư mục", command=self.on_rename).pack(side="left")
        ttk.Button(bar2, text="Mở thư mục kết quả", command=self.open_out).pack(side="left", padx=8)
        self.b_update = ttk.Button(bar2, text="Kiểm tra cập nhật", command=lambda: self.check_update(manual=True))
        self.b_update.pack(side="right")

        self.prog = ttk.Progressbar(frm, mode="indeterminate")
        self.prog.grid(row=10, column=0, columnspan=3, sticky="ew", **pad)

        self.t_log = tk.Text(frm, height=14, state="disabled", wrap="word", background="#fbf6f3")
        self.t_log.grid(row=11, column=0, columnspan=3, sticky="nsew", **pad)
        frm.rowconfigure(11, weight=1)
        self.log(f"Ảnh ra {SIZE} · model {MODEL} · Batch API (giá 1/2). Thường xong trong vài phút tới vài giờ, tối đa 24 giờ.")
        out = self.v_out.get()
        if out and (Path(out) / JOB_FILE).exists():
            self.log("Thư mục kết quả đang có job chưa tải — bấm \"Kiểm tra / tải kết quả\".")

    # -- helpers
    def log(self, msg: str):
        self.q.put(("log", msg))

    def pump(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "log":
                    self.t_log.config(state="normal")
                    self.t_log.insert("end", time.strftime("%H:%M  ") + val + "\n")
                    self.t_log.see("end")
                    self.t_log.config(state="disabled")
                elif kind == "busy":
                    self.set_busy(val)
                elif kind == "info":
                    messagebox.showinfo(APP, val)
                elif kind == "error":
                    messagebox.showerror(APP, val)
                elif kind == "update":
                    self.offer_update(val)
                elif kind == "updated":
                    self.destroy()
                    return
        except queue.Empty:
            pass
        self.after(200, self.pump)

    def set_busy(self, on: bool):
        self.busy = on
        for b in (self.b_send, self.b_check):
            b.config(state="disabled" if on else "normal")
        self.prog.start(12) if on else self.prog.stop()

    def refresh_info(self):
        n = len(list_photos(self.v_in.get())) if self.v_in.get() else 0
        kinds = [k for k, v in (("hộp", self.v_bg), ("tay mẫu", self.v_hand)) if v.get().strip()]
        cost = n * max(1, len(kinds)) * USD_PER_IMAGE
        txt = f"{n} bộ × {' + '.join(kinds) or '?'} · ước tính ~${cost:.2f} (~{cost * VND_PER_USD:,.0f}đ)".replace(",", ".") if n else "Chọn thư mục ảnh để xem số ảnh và chi phí ước tính."
        self.v_info.set(txt)

    def open_out(self):
        out = self.v_out.get()
        if out and Path(out).is_dir():
            os.startfile(out) if hasattr(os, "startfile") else None

    def engine(self) -> Engine | None:
        key = self.v_key.get().strip()
        if not key:
            messagebox.showwarning(APP, "Nhập khoá Gemini API trước (tạo ở aistudio.google.com/apikey).")
            return None
        return Engine(key, self.log)

    def run_bg(self, fn):
        def wrap():
            self.q.put(("busy", True))
            try:
                fn()
            except Exception as e:  # lỗi mạng / khoá / tiền: báo ra màn hình
                msg = str(e)
                if "402" in msg or "prepay" in msg.lower() or "billing" in msg.lower():
                    msg = "Tài khoản Gemini API đã hết tiền nạp trước hoặc chưa bật thanh toán.\n\n" + msg
                elif "API_KEY_INVALID" in msg or "401" in msg or "403" in msg:
                    msg = "Khoá API không đúng hoặc không có quyền dùng model này.\n\n" + msg
                self.log("Lỗi: " + msg.splitlines()[-1][:300])
                self.q.put(("error", msg[:1500]))
            finally:
                self.q.put(("busy", False))

        threading.Thread(target=wrap, daemon=True).start()

    # -- actions
    def on_send(self):
        photos = list_photos(self.v_in.get())
        bg = Path(self.v_bg.get()) if self.v_bg.get() else None
        layout = Path(self.v_layout.get()) if self.v_layout.get().strip() else None
        out = Path(self.v_out.get()) if self.v_out.get() else None
        if not photos:
            return messagebox.showwarning(APP, "Thư mục ảnh bộ nail không có ảnh .jpg/.png/.webp.")
        hand = Path(self.v_hand.get()) if self.v_hand.get().strip() else None
        if not bg and not hand:
            return messagebox.showwarning(APP, "Chọn ảnh hộp nền, ảnh bàn tay mẫu, hoặc cả hai.")
        if bg and not bg.is_file():
            return messagebox.showwarning(APP, "Không thấy ảnh hộp nền.")
        if hand and not hand.is_file():
            return messagebox.showwarning(APP, "Không thấy ảnh bàn tay mẫu.")
        if not bg:
            layout = None
        if layout and not layout.is_file():
            return messagebox.showwarning(APP, "Không thấy ảnh mẫu bố cục.")
        if not out:
            return messagebox.showwarning(APP, "Chọn thư mục lưu kết quả.")
        out.mkdir(parents=True, exist_ok=True)
        if (out / JOB_FILE).exists() and not messagebox.askyesno(APP, "Thư mục kết quả đang có job trước đó chưa tải.\nVẫn gửi job mới (job cũ sẽ không tải được từ app nữa)?"):
            return
        per = (1 if bg else 0) + (1 if hand else 0)
        cost = len(photos) * per * USD_PER_IMAGE
        what = " và ".join(x for x, on in (("vào hộp", bg), ("lên tay mẫu", hand)) if on)
        if not messagebox.askyesno(APP, f"Gửi {len(photos)} bộ nail để ghép {what} ({len(photos) * per} ảnh {SIZE})?" + ("\nẢnh hộp lưu vào thư mục hop\\, ảnh tay mẫu vào thư mục tay\\." if per > 1 else "") + f"\nChi phí ước tính ~${cost:.2f} (~{cost * VND_PER_USD:,.0f}đ).".replace(",", ".")):
            return
        eng = self.engine()
        if not eng:
            return
        self.save_settings()
        extra = self.t_extra.get("1.0", "end").strip()
        auto_name = self.v_autoname.get()

        def work():
            info = eng.submit(photos, bg, layout, hand, out, extra, auto_name)
            self.log(f"Đã gửi job ({info['count']} ảnh). App tự kiểm tra mỗi phút; có thể tắt app, mở lại bấm \"Kiểm tra / tải kết quả\".")
            self.watch(eng, out)

        self.run_bg(work)

    def on_check(self):
        out = Path(self.v_out.get()) if self.v_out.get() else None
        if not out or not (out / JOB_FILE).exists():
            return messagebox.showinfo(APP, "Thư mục kết quả không có job nào đang chờ.")
        eng = self.engine()
        if not eng:
            return
        self.save_settings()
        self.run_bg(lambda: self.watch(eng, out))

    def watch(self, eng: Engine, out: Path):
        info = json.loads((out / JOB_FILE).read_text(encoding="utf-8"))
        last = None
        while True:
            job = eng.state(info["job"])
            st = job.state.name
            if st != last:
                self.log(f"Job: {STATE_VI.get(st, st)}")
                last = st
            if st in DONE:
                break
            time.sleep(60)
        if st != "JOB_STATE_SUCCEEDED":
            (out / JOB_FILE).rename(out / f"_job_{st.lower()}.json")
            self.q.put(("error", f"Job kết thúc: {STATE_VI.get(st, st)}\n{job.error or ''}"))
            return
        names = {}
        if info.get("name_job"):
            self.log("Lấy tên ảnh…")
            try:
                names = eng.names(info["name_job"])
            except Exception as e:
                self.log(f"Không lấy được tên ({str(e)[:150]}) — ảnh giữ tên gốc.")
        ok, errors = eng.download(job, info, out, names)
        if info.get("auto_name", True) and eng.unnamed:
            self.log(f"Đặt tên trực tiếp cho {len(eng.unnamed)} ảnh chưa có tên…")
            eng.rename_folder(out, eng.unnamed)
        (out / JOB_FILE).rename(out / "_job_da_tai.json")
        msg = f"Xong: {ok}/{info['count']} ảnh đã lưu vào {out}"
        if errors:
            msg += f"\n{len(errors)} ảnh lỗi — danh sách trong _loi.txt (chạy lại riêng các ảnh đó)."
        self.log(msg.replace("\n", " · "))
        self.q.put(("info", msg))

    def on_rename(self):
        out = Path(self.v_out.get()) if self.v_out.get() else None
        files = [f for d in ((out, out / "hop", out / "tay") if out else ()) for f in list_photos(str(d))]
        files = [f for f in files if not f.stem.lower().startswith(NAME_PREFIX)]
        if not files:
            return messagebox.showinfo(APP, "Thư mục kết quả không có ảnh nào cần đặt tên.")
        if not messagebox.askyesno(APP, f"Đặt tên cho {len(files)} ảnh trong thư mục kết quả theo dạng {NAME_PREFIX}Ten_Bo_Nail?\n(Tên cũ được ghi lại trong _ten_anh.csv)"):
            return
        eng = self.engine()
        if not eng:
            return

        def work():
            n = eng.rename_folder(out, files)
            self.log(f"Đã đặt tên {n}/{len(files)} ảnh.")
            self.q.put(("info", f"Đã đặt tên {n}/{len(files)} ảnh."))

        self.run_bg(work)

    def on_cancel(self):
        out = Path(self.v_out.get()) if self.v_out.get() else None
        if not out or not (out / JOB_FILE).exists():
            return messagebox.showinfo(APP, "Không có job nào để huỷ.")
        if not messagebox.askyesno(APP, "Huỷ job đang chạy? Ảnh đã tạo xong trong job này sẽ không lấy được."):
            return
        eng = self.engine()
        if not eng:
            return
        info = json.loads((out / JOB_FILE).read_text(encoding="utf-8"))

        def work():
            eng.cancel(info["job"])
            self.log("Đã gửi lệnh huỷ job.")

        threading.Thread(target=lambda: self._safe(work), daemon=True).start()

    def _safe(self, fn):
        try:
            fn()
        except Exception as e:
            self.log("Lỗi: " + str(e)[:300])

    # -- cập nhật
    def check_update(self, manual: bool):
        def work():
            try:
                rel = latest_release()
            except Exception as e:
                if manual:
                    self.q.put(("error", f"Không kiểm tra được cập nhật.\n{str(e)[:300]}"))
                return
            if rel:
                self.q.put(("update", rel))
            elif manual:
                self.q.put(("info", f"Bạn đang dùng bản mới nhất ({VERSION})."))

        threading.Thread(target=work, daemon=True).start()

    def offer_update(self, rel: dict):
        self.b_update.config(text=f"Cập nhật {rel['version']}")
        notes = f"\n\nCó gì mới:\n{rel['notes'][:600]}" if rel["notes"] else ""
        if not messagebox.askyesno(APP, f"Có bản mới {rel['version']} (bạn đang dùng {VERSION}).{notes}\n\nCập nhật ngay? App sẽ tự tắt và mở lại."):
            return
        if not getattr(sys, "frozen", False):
            return messagebox.showinfo(APP, "Đang chạy bằng Python (không phải file .exe): tải bản mới trên trang Releases.")
        if self.busy and not messagebox.askyesno(APP, "App đang chờ job. Job vẫn chạy bên Google; sau khi cập nhật, mở lại và bấm \"Kiểm tra / tải kết quả\".\nTiếp tục?"):
            return

        def work():
            self.q.put(("busy", True))
            try:
                self.log(f"Đang tải bản {rel['version']}…")
                last = [-1]

                def progress(pct):
                    if pct // 10 != last[0]:
                        last[0] = pct // 10
                        self.log(f"Tải bản mới {pct}%")

                install_update(rel["url"], progress)
                try:
                    self.save_settings()
                except Exception:
                    pass
                self.q.put(("updated", None))
            except Exception as e:
                self.q.put(("error", f"Cập nhật lỗi: {str(e)[:300]}"))
                self.q.put(("busy", False))

        threading.Thread(target=work, daemon=True).start()

    def on_close(self):
        try:
            self.save_settings()
        except Exception:
            pass
        if self.busy and not messagebox.askyesno(APP, "App đang chờ job. Tắt app thì job vẫn chạy bên Google — mở lại và bấm \"Kiểm tra / tải kết quả\" để lấy ảnh.\nTắt app?"):
            return
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
