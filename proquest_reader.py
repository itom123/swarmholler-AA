from __future__ import annotations

import base64
import hashlib
import io
import re
import sys
import time
from pathlib import Path

from proquest_client import ClientError as CliError, clean_text

VERSION = "0.3.0"
PREV_SELECTOR = "#tool-pager-prev, #prevPage"
NEXT_SELECTOR = "#tool-pager-next, #nextPage"
ZOOM_IN_SELECTOR = "#tool-viewlarger, .ga_reader_toolbar_zoom_in_btn, button[aria-label='Zoom In'], button[title='Zoom In']"
SWITCH_PDF_SELECTOR = "#switchToPdfReaderBtn"
PAGE_CHANGE_TIMEOUT = 3.0
PAGE_STABLE_SECONDS = 0.35
NOOP_RETRIES = 2
MAX_PAGES = 5000
DEFAULT_DPI = 262.0
DEFAULT_ZOOM_STEPS = 4


def snapshot(page) -> dict:
    return page.evaluate(
        """() => {
          const hash = (value) => {
            let h = 2166136261 >>> 0;
            for (let i = 0; i < value.length; i += 1) { h ^= value.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; }
            return h.toString(16).padStart(8, '0');
          };
          const labelElement = document.querySelector('#tool-current-page-loc, .ga_reader_toolbar_page_location_btn');
          const label = labelElement ? String(labelElement.innerText || labelElement.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim() : '';
          const prev = document.querySelector('#tool-pager-prev, #prevPage');
          const next = document.querySelector('#tool-pager-next, #nextPage');
          const disabled = (button) => !button || button.disabled === true || button.getAttribute('aria-disabled') === 'true' || button.hasAttribute('disabled') || button.classList.contains('disabled');
          const images = Array.from(document.querySelectorAll('img')).filter((image) => (image.currentSrc || image.src || '').includes('docImage.action'));
          const visible = images.filter((image) => {
            const rect = image.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.top < innerHeight && rect.right > 0 && rect.left < innerWidth;
          }).slice(0, 4).map((image) => hash(image.currentSrc || image.src || ''));
          const marker = [label, Math.round(scrollX), Math.round(scrollY), visible.join('.')].join('|');
          return {
            marker,
            prevDisabled: disabled(prev),
            nextDisabled: disabled(next),
            images: images.map((image) => {
              const container = image.closest("[id^='mainPageContainer_']");
              return { src: image.currentSrc || image.src || '', container: container ? container.id : '', complete: image.complete === true, width: image.naturalWidth || 0, height: image.naturalHeight || 0 };
            }),
          };
        }"""
    )


def wait_marker_change(page, before: str, timeout: float = PAGE_CHANGE_TIMEOUT) -> tuple[bool, dict]:
    started = time.monotonic()
    current = snapshot(page)
    while time.monotonic() - started < timeout:
        page.wait_for_timeout(100)
        current = snapshot(page)
        if current["marker"] != before:
            return True, current
    return False, current


def wait_marker_stable(page, first: dict) -> dict:
    started = time.monotonic()
    stable_since = time.monotonic()
    previous = str(first.get("marker") or "")
    current = first
    while time.monotonic() - started < 4.0:
        page.wait_for_timeout(80)
        current = snapshot(page)
        marker = str(current.get("marker") or "")
        if marker != previous:
            previous = marker
            stable_since = time.monotonic()
        elif time.monotonic() - stable_since >= PAGE_STABLE_SECONDS:
            return current
    return current


def wait_after_click(page, before: str) -> tuple[bool, dict]:
    changed, current = wait_marker_change(page, before)
    if not changed:
        return False, current
    return True, wait_marker_stable(page, current)


def click_page_button(page, selector: str) -> None:
    locator = page.locator(selector).first
    if locator.count() == 0:
        raise CliError("upstream", f"Page control is missing: {selector}")
    locator.click(timeout=4000)


def image_state(items: list[dict]) -> dict[str, tuple[bool, int, int]]:
    return {str(item.get("src")): (bool(item.get("complete")), int(item.get("width") or 0), int(item.get("height") or 0)) for item in items}


def settle_images(page, before_images: dict[str, tuple[bool, int, int]]) -> dict:
    current = snapshot(page)
    fresh = {str(item["src"]) for item in current["images"] if before_images.get(str(item["src"])) != (bool(item.get("complete")), int(item.get("width") or 0), int(item.get("height") or 0))}
    if not fresh:
        page.wait_for_timeout(150)
        return current
    started = time.monotonic()
    last_signature = ""
    stable_since = time.monotonic()
    while time.monotonic() - started < 8.0:
        page.wait_for_timeout(150)
        current = snapshot(page)
        present = {str(item["src"]): item for item in current["images"] if str(item["src"]) in fresh}
        signature = "|".join(f"{src}:{int(bool(item.get('complete')))}:{int(item.get('width') or 0)}x{int(item.get('height') or 0)}" for src, item in sorted(present.items()))
        ready = bool(present) and all(bool(item.get("complete")) and int(item.get("width") or 0) > 0 for item in present.values())
        if signature != last_signature:
            last_signature = signature
            stable_since = time.monotonic()
        elif ready and time.monotonic() - stable_since >= 0.8:
            return current
        if not present and time.monotonic() - started >= 0.6:
            return current
    return current


def record_images(seen: dict[str, dict], images: list[dict]) -> None:
    for item in images:
        source = str(item.get("src") or "")
        if not source:
            continue
        key = str(item.get("container") or "ungrouped") + "|" + source
        previous = seen.get(key)
        pixels = int(item.get("width") or 0) * int(item.get("height") or 0)
        previous_pixels = int(previous.get("width") or 0) * int(previous.get("height") or 0) if previous else -1
        if previous is None or pixels >= previous_pixels:
            seen[key] = dict(item)


def go_first_page(page) -> tuple[dict, str]:
    current = snapshot(page)
    for _ in range(MAX_PAGES):
        if current.get("prevDisabled"):
            return current, "previous-disabled"
        changed = False
        for _attempt in range(NOOP_RETRIES + 1):
            before = str(current["marker"])
            click_page_button(page, PREV_SELECTOR)
            changed, current = wait_after_click(page, before)
            if changed:
                break
            page.wait_for_timeout(200)
        if not changed:
            return current, "stable-boundary"
    raise CliError("upstream", "Reached the page guard while seeking the first page.")


def go_last_page(page, seen: dict[str, dict]) -> tuple[dict, int, str]:
    current = snapshot(page)
    record_images(seen, current["images"])
    visited = {str(current["marker"])}
    moves = 0
    for _ in range(MAX_PAGES):
        if current.get("nextDisabled"):
            return current, moves, "next-disabled"
        changed = False
        for _attempt in range(NOOP_RETRIES + 1):
            before = str(current["marker"])
            before_images = image_state(current["images"])
            click_page_button(page, NEXT_SELECTOR)
            changed, current = wait_after_click(page, before)
            if changed:
                current = settle_images(page, before_images)
                record_images(seen, current["images"])
                break
            page.wait_for_timeout(200)
        if not changed:
            return current, moves, "stable-boundary"
        marker = str(current["marker"])
        if marker in visited:
            return current, moves, "repeat-position"
        visited.add(marker)
        moves += 1
        if moves % 25 == 0:
            print(f"PROGRESS walked {moves} page turns", file=sys.stderr)
    raise CliError("upstream", "Reached the page guard while moving to the last page.")


def wait_current_images(page) -> dict:
    started = time.monotonic()
    previous = ""
    stable_since = time.monotonic()
    current = snapshot(page)
    while time.monotonic() - started < 60.0:
        current = snapshot(page)
        signature = "|".join(f"{item.get('src')}:{int(bool(item.get('complete')))}:{item.get('width')}x{item.get('height')}" for item in current["images"])
        ready = all(bool(item.get("complete")) and int(item.get("width") or 0) > 0 for item in current["images"]) if current["images"] else False
        if signature != previous:
            previous = signature
            stable_since = time.monotonic()
        elif ready and time.monotonic() - stable_since >= 1.2:
            return current
        page.wait_for_timeout(150)
    return current


def ordered_images(seen: dict[str, dict], current: list[dict]) -> tuple[list[dict], list[str], bool]:
    merged: dict[str, dict] = dict(seen)
    for item in current:
        source = str(item.get("src") or "")
        key = str(item.get("container") or "ungrouped") + "|" + source
        previous = merged.get(key)
        pixels = int(item.get("width") or 0) * int(item.get("height") or 0)
        previous_pixels = int(previous.get("width") or 0) * int(previous.get("height") or 0) if previous else -1
        if previous is None or pixels >= previous_pixels:
            merged[key] = dict(item)
    groups: dict[str, list[dict]] = {}
    ungrouped: list[dict] = []
    for item in merged.values():
        container = str(item.get("container") or "")
        if container.startswith("mainPageContainer_"):
            groups.setdefault(container, []).append(item)
        else:
            ungrouped.append(item)

    def ready_best(items: list[dict]) -> dict | None:
        ready = [item for item in items if item.get("complete") and int(item.get("width") or 0) > 0 and int(item.get("height") or 0) > 0]
        if not ready:
            return None
        return max(ready, key=lambda item: int(item.get("width") or 0) * int(item.get("height") or 0))

    entries = []
    missing = []
    for container, items in groups.items():
        best = ready_best(items)
        match = re.search(r"(\d+)$", container)
        if best is None:
            missing.append(container)
        else:
            entries.append({"container": container, "order": int(match.group(1)) if match else None, "item": best})
    all_grouped = bool(entries or missing) and not ungrouped
    numbered = all_grouped and all(entry["order"] is not None for entry in entries) and len({entry["order"] for entry in entries}) == len(entries)
    ordered: list[dict] = []
    if numbered:
        entries.sort(key=lambda entry: int(entry["order"]))
        ordered = [entry["item"] for entry in entries]
    else:
        for item in merged.values():
            if item in ungrouped and item.get("complete") and int(item.get("width") or 0) > 0:
                ordered.append(item)
    if not numbered and entries:
        for entry in entries:
            ordered.append(entry["item"])
        ordered = [item for item in merged.values() if item in ordered]
    return ordered, missing, all_grouped


def read_image_bytes(context, page, source: str) -> bytes:
    try:
        response = context.request.get(source, timeout=30000, headers={"Referer": page.url})
        if response.ok:
            content_type = str(response.headers.get("content-type") or "").lower()
            body = response.body()
            if body and (not content_type or "image" in content_type or body[:2] == b"\xff\xd8"):
                return body
    except Exception:
        pass
    try:
        encoded = page.evaluate(
            """async (url) => {
              const response = await fetch(url, { credentials: 'include' });
              if (!response.ok) return null;
              const buffer = await response.arrayBuffer();
              const bytes = new Uint8Array(buffer);
              let binary = '';
              const step = 32768;
              for (let i = 0; i < bytes.length; i += step) binary += String.fromCharCode(...bytes.subarray(i, i + step));
              return btoa(binary);
            }""",
            source,
        )
        if encoded:
            return base64.b64decode(encoded)
    except Exception:
        pass
    raise CliError("upstream", "Could not read a page image from the reader.")


def pdf_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def write_pdf(images: list[bytes], output: Path, title: str, dpi: float = DEFAULT_DPI) -> list[tuple[int, int]]:
    from PIL import Image

    output.parent.mkdir(parents=True, exist_ok=True)
    objects: list[bytes] = [b""]

    def add(value: bytes) -> int:
        objects.append(value)
        return len(objects) - 1

    catalog_id = add(b"")
    pages_id = add(b"")
    kids: list[int] = []
    sizes: list[tuple[int, int]] = []
    for index, raw in enumerate(images):
        try:
            decoded = Image.open(io.BytesIO(raw))
            decoded.load()
        except Exception as exc:
            raise CliError("bad_output", f"Page image {index + 1} is not a readable image.") from exc
        width, height = int(decoded.width), int(decoded.height)
        if width <= 0 or height <= 0:
            raise CliError("bad_output", f"Page image {index + 1} has invalid dimensions.")
        if str(decoded.format or "").upper() == "JPEG":
            jpeg = raw
        else:
            converted = decoded.convert("RGB")
            sink = io.BytesIO()
            converted.save(sink, format="JPEG", quality=95)
            jpeg = sink.getvalue()
        page_width = width / dpi * 72.0
        page_height = height / dpi * 72.0
        image_object = (
            f"<< /Type /XObject /Subtype /Image /Width {width} /Height {height} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpeg)} >>\nstream\n"
        ).encode("ascii") + jpeg + b"\nendstream"
        image_id = add(image_object)
        content = f"q\n{page_width:.4f} 0 0 {page_height:.4f} 0 0 cm\n/Im0 Do\nQ\n".encode("ascii")
        content_object = f"<< /Length {len(content)} >>\nstream\n".encode("ascii") + content + b"endstream"
        content_id = add(content_object)
        page_object = (
            f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {page_width:.4f} {page_height:.4f}] "
            f"/Resources << /XObject << /Im0 {image_id} 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode("ascii")
        kids.append(add(page_object))
        sizes.append((width, height))
    objects[pages_id] = f"<< /Type /Pages /Kids [{' '.join(f'{kid} 0 R' for kid in kids)}] /Count {len(kids)} >>".encode("ascii")
    objects[catalog_id] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode("ascii")
    title_hex = (b"\xfe\xff" + title.encode("utf-16-be")).hex().upper()
    info_id = add(f"<< /Title <{title_hex}> /Producer ({pdf_escape('Swarmholler ProQuest CLI ' + VERSION)}) >>".encode("ascii"))
    buffer = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for number, value in enumerate(objects[1:], 1):
        offsets.append(len(buffer))
        buffer.extend(f"{number} 0 obj\n".encode("ascii"))
        buffer.extend(value)
        buffer.extend(b"\nendobj\n")
    xref = len(buffer)
    buffer.extend(f"xref\n0 {len(objects)}\n".encode("ascii"))
    buffer.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        buffer.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    buffer.extend(
        f"trailer\n<< /Size {len(objects)} /Root {catalog_id} 0 R /Info {info_id} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    )
    output.write_bytes(buffer)
    return sizes


def capture_reader(context, page, doc_id: str, output: Path, *, zoom_steps: int = DEFAULT_ZOOM_STEPS, dpi: float = DEFAULT_DPI, title_fallback: str = "") -> dict:
    pdf_button = page.locator(SWITCH_PDF_SELECTOR).first
    if pdf_button.count() > 0:
        try:
            if pdf_button.is_visible():
                pdf_button.click(timeout=5000)
                page.wait_for_timeout(2000)
                if page.locator(SWITCH_PDF_SELECTOR).count() > 0 and page.locator(SWITCH_PDF_SELECTOR).first.is_visible():
                    raise CliError("upstream", "The reader stayed in EPUB mode after the PDF switch.")
        except CliError:
            raise
        except Exception:
            pass
    zoom_in = page.locator(ZOOM_IN_SELECTOR).first
    for _ in range(max(0, min(int(zoom_steps), 12))):
        try:
            if zoom_in.count() == 0 or not zoom_in.is_visible() or zoom_in.is_disabled():
                break
            zoom_in.click(timeout=3000)
            page.wait_for_timeout(450)
        except Exception:
            break
    page.wait_for_timeout(1500)
    first, first_reason = go_first_page(page)
    print(f"PROGRESS first page reached by {first_reason}", file=sys.stderr)
    current = snapshot(page)
    before_images = image_state(current["images"])
    current = settle_images(page, before_images)
    seen: dict[str, dict] = {}
    final, moves, last_reason = go_last_page(page, seen)
    print(f"PROGRESS walked {moves} page turns and stopped by {last_reason}", file=sys.stderr)
    current = wait_current_images(page)
    ordered, missing, all_grouped = ordered_images(seen, current["images"])
    if all_grouped and missing:
        raise CliError("upstream", f"{len(missing)} page image(s) did not load: {', '.join(missing[:6])}.")
    if not ordered:
        raise CliError("upstream", "No loaded page images were found in the reader.")
    page_bytes: list[bytes] = []
    for index, item in enumerate(ordered):
        page_bytes.append(read_image_bytes(context, page, str(item["src"])))
        if (index + 1) % 25 == 0 or index + 1 == len(ordered):
            print(f"PROGRESS read {index + 1}/{len(ordered)} page images", file=sys.stderr)
    title = ""
    try:
        if page.locator(".book-title").count() > 0:
            title = clean_text(page.locator(".book-title").first.inner_text(timeout=1500), 300)
    except Exception:
        title = ""
    if not title:
        title = clean_text(title_fallback or f"proquest_{doc_id}", 300)
    sizes = write_pdf(page_bytes, output, title, dpi=float(dpi or DEFAULT_DPI))
    raw = output.read_bytes()
    return {
        "ok": True,
        "source": "proquest",
        "doc_id": doc_id,
        "path": str(output),
        "pages": len(page_bytes),
        "image_sizes": [{"width": width, "height": height} for width, height in sizes],
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "title": title,
        "walked_turns": moves,
        "start_reason": first_reason,
        "end_reason": last_reason,
        "zoom_steps": max(0, min(int(zoom_steps), 12)),
    }
