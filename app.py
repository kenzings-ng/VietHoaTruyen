"""Giao diện Việt hóa truyện tranh PDF/URL gọn nhẹ cho Windows."""

import argparse
import ctypes
import multiprocessing
import os
import queue
import re
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from PIL import ImageTk
from comic_ocr_translate import (
    AI_PROVIDERS,
    APP_DIR,
    load_ai_settings,
    load_provider_api_key,
    save_ai_settings,
    translate_and_apply,
)
from viet_hoa import Region, convert, paint

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")


class Cancelled(Exception):
    pass


def review_page(root, art, vi, regions, number):
    dlg = tk.Toplevel(root)
    dlg.title(f"Chỉnh khung chữ · Trang {number}")
    dlg.transient(root)
    dlg.grab_set()
    scale = min(
        1,
        (root.winfo_screenheight() - 155) / art.height,
        root.winfo_screenwidth() * 0.58 / art.width,
    )
    preview = ImageTk.PhotoImage(
        art.resize(
            (max(1, round(art.width * scale)), max(1, round(art.height * scale)))
        )
    )
    canvas = tk.Canvas(
        dlg,
        width=preview.width(),
        height=preview.height(),
        highlightthickness=0,
        cursor="crosshair",
    )
    canvas.grid(row=0, column=0, sticky="nw")
    panel = ttk.Frame(dlg, padding=12)
    panel.grid(row=0, column=1, sticky="n")
    ttk.Label(panel, text="Bản dịch đọc từ PDF").pack(anchor="w")
    source = tk.Text(panel, width=45, height=6, wrap="word")
    source.insert("1.0", "\n".join(vi))
    source.configure(state="disabled")
    source.pack()
    ttk.Label(
        panel,
        text="Bấm một khung để sửa. Kéo trên tranh để thêm khung.",
        wraplength=310,
    ).pack(anchor="w", pady=8)
    choices = tk.Listbox(panel, height=5, exportselection=False)
    choices.pack(fill="x")
    text = tk.Text(panel, width=45, height=4, wrap="word")
    text.pack(pady=5)
    style = ttk.Combobox(
        panel, values=["Tự động", "Thoại", "Hiệu ứng"], state="readonly"
    )
    style.set("Tự động")
    style.pack(fill="x")
    selected = None
    start = None
    rubber = None
    accepted = False

    def commit():
        if selected is not None and selected < len(regions):
            regions[selected].text = text.get("1.0", "end-1c").strip()
            regions[selected].style = style.get()

    def display(idx):
        nonlocal selected
        selected = idx
        canvas.delete("all")
        canvas.create_image(0, 0, anchor="nw", image=preview)
        choices.delete(0, "end")
        for i, region in enumerate(regions):
            a, b, c, d = [round(v * scale) for v in region.box]
            color = "#ffba39" if i == idx else "#00a1ca"
            canvas.create_rectangle(a, b, c, d, outline=color, width=2)
            canvas.create_text(a, b, anchor="sw", text=str(i + 1), fill=color)
            choices.insert("end", f"{i + 1}. {region.text[:40]}")
        text.delete("1.0", "end")
        if idx is not None:
            choices.selection_set(idx)
            text.insert("1.0", regions[idx].text)
            style.set(regions[idx].style)

    def choose(event):
        sel = choices.curselection()
        if sel and sel[0] != selected:
            commit()
            display(sel[0])

    def down(event):
        nonlocal start
        start = (event.x, event.y)

    def drag(event):
        nonlocal rubber
        if start:
            canvas.delete("rubber")
            rubber = canvas.create_rectangle(
                *start, event.x, event.y, outline="#ffba39", tags="rubber"
            )

    def up(event):
        nonlocal start
        if start is None:
            return
        u, v = start
        start = None
        commit()
        canvas.delete("rubber")
        if abs(event.x - u) < 5 or abs(event.y - v) < 5:
            for i, reg in enumerate(regions):
                a, b, c, d = reg.box
                if a <= u / scale <= c and b <= v / scale <= d:
                    display(i)
                    return
            return
        x, r = sorted((u / scale, event.x / scale))
        y, b = sorted((v / scale, event.y / scale))
        box = (
            max(0, round(x)),
            max(0, round(y)),
            min(art.width, round(r)),
            min(art.height, round(b)),
        )
        if box[2] <= box[0] or box[3] <= box[1]:
            return
        regions.append(Region(box))
        display(len(regions) - 1)

    def remove():
        if selected is not None:
            regions.pop(selected)
            display(0 if regions else None)

    def accept():
        nonlocal accepted
        commit()
        if not regions or any(not reg.text for reg in regions):
            messagebox.showinfo(
                "Còn thiếu chữ",
                "Thêm khung hoặc điền lời Việt vào từng khung.",
                parent=dlg,
            )
            return
        accepted = True
        dlg.destroy()

    def preview_typeset():
        commit()
        if not regions or any(not reg.text.strip() for reg in regions):
            messagebox.showinfo(
                "Xem thử", "Điền lời Việt vào từng khung trước khi xem.", parent=dlg
            )
            return
        result = art.copy()
        try:
            for reg in regions:
                paint(result, reg)
        except ValueError as exc:
            messagebox.showerror("Xem thử", str(exc), parent=dlg)
            return
        window = tk.Toplevel(dlg)
        window.title(f"Bản xem thử · Trang {number}")
        photo = ImageTk.PhotoImage(result.resize((preview.width(), preview.height())))
        label = ttk.Label(window, image=photo)
        label.image = photo
        label.pack()
        ttk.Button(window, text="Quay lại chỉnh", command=window.destroy).pack(pady=4)
        window.transient(dlg)
        window.grab_set()
        window.wait_window()
        dlg.grab_set()

    ttk.Button(panel, text="Xem thử trang đã dàn chữ", command=preview_typeset).pack(
        fill="x", pady=4
    )
    ttk.Button(panel, text="Xóa khung đang chọn", command=remove).pack(fill="x", pady=5)
    ttk.Button(panel, text="Áp dụng cho trang này", command=accept).pack(fill="x")
    choices.bind("<<ListboxSelect>>", choose)
    canvas.bind("<Button-1>", down)
    canvas.bind("<B1-Motion>", drag)
    canvas.bind("<ButtonRelease-1>", up)
    display(0 if regions else None)
    dlg.wait_window()
    if not accepted:
        raise Cancelled()
    return regions


def _enable_hidpi():
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass


def _open_path(path: Path):
    if sys.platform == "win32":
        os.startfile(str(path))


def gui(initial=None):
    _enable_hidpi()
    root = tk.Tk()
    root.title("Việt Hóa Truyện")
    root.configure(bg="#f4f6fa")
    root.minsize(580, 480)

    style = ttk.Style(root)
    for theme in ("vista", "xpnative", "clam"):
        if theme in style.theme_names():
            style.theme_use(theme)
            break
    style.configure("App.TFrame", background="#f4f6fa")
    style.configure("Card.TFrame", background="#ffffff")
    style.configure("App.TLabel", background="#f4f6fa", foreground="#1f2937", font=("Segoe UI", 10))
    style.configure("Title.TLabel", background="#f4f6fa", foreground="#111827", font=("Segoe UI", 15, "bold"))
    style.configure("Sub.TLabel", background="#f4f6fa", foreground="#6b7280", font=("Segoe UI", 9))
    style.configure("Card.TLabel", background="#ffffff", foreground="#1f2937", font=("Segoe UI", 10))
    style.configure("CardHint.TLabel", background="#ffffff", foreground="#6b7280", font=("Segoe UI", 9))
    style.configure("Card.TCheckbutton", background="#ffffff", foreground="#1f2937", font=("Segoe UI", 9))
    style.configure("TNotebook", background="#f4f6fa", borderwidth=0)
    style.configure("TNotebook.Tab", padding=(14, 6), font=("Segoe UI", 10))

    container = ttk.Frame(root, style="App.TFrame", padding=(22, 18, 22, 18))
    container.pack(fill="both", expand=True)
    container.columnconfigure(0, weight=1)

    ttk.Label(container, text="Việt Hóa Truyện", style="Title.TLabel").grid(
        row=0, column=0, sticky="w"
    )
    ttk.Label(
        container,
        text="Dịch tự động từ link truyện (Kuaikan, Manhuagui, Newtoki, MangaDex, MangaKatana, MangaPark…) hoặc Việt hóa PDF.",
        style="Sub.TLabel",
    ).grid(row=1, column=0, sticky="w", pady=(2, 12))

    ai_settings = load_ai_settings()
    current_pid = ai_settings.get("active_provider", "gemini")
    if current_pid not in AI_PROVIDERS:
        current_pid = "gemini"

    provider_state: dict[str, dict[str, str]] = {}
    for pid, meta in AI_PROVIDERS.items():
        saved_entry = ai_settings.get("providers", {}).get(pid, {})
        key_val = (saved_entry.get("api_key") or "").strip()
        if not key_val:
            for env_name in meta["env_vars"]:
                env_val = os.environ.get(env_name, "").strip()
                if env_val:
                    key_val = env_val
                    break
        provider_state[pid] = {
            "api_key": key_val,
            "model": (saved_entry.get("model") or "").strip(),
            "base_url": (saved_entry.get("base_url") or meta["default_base_url"]).strip(),
        }

    provider_labels = [meta["label"] for meta in AI_PROVIDERS.values()]
    label_to_pid = {meta["label"]: pid for pid, meta in AI_PROVIDERS.items()}

    source_var = tk.StringVar(value=initial or "")
    url_var = tk.StringVar()
    out_dir_var = tk.StringVar(value=str(APP_DIR / "comic_output"))
    provider_label_var = tk.StringVar(value=AI_PROVIDERS[current_pid]["label"])
    model_var = tk.StringVar()
    api_key_var = tk.StringVar()
    base_url_var = tk.StringVar()
    key_title_var = tk.StringVar()
    key_hint_var = tk.StringVar()
    stitch_var = tk.BooleanVar(value=True)
    compact_var = tk.BooleanVar(value=True)
    review_var = tk.BooleanVar(value=False)
    status_var = tk.StringVar(value="Sẵn sàng.")
    show_key = tk.BooleanVar(value=False)

    last_output: list[Path | None] = [None]
    cancel_flag = threading.Event()
    running = False

    tabs = ttk.Notebook(container)
    tabs.grid(row=2, column=0, sticky="ew")

    # --- Tab 1: Link truyện ---
    tab_url = ttk.Frame(tabs, style="Card.TFrame", padding=16)
    tab_url.columnconfigure(0, weight=1)
    tabs.add(tab_url, text="  Từ Link Truyện  ")

    ttk.Label(
        tab_url,
        text="Link chương truyện (Kuaikan, Manhuagui, Newtoki, MangaDex, MangaKatana, MangaPark, web HTML…)",
        style="Card.TLabel",
    ).grid(
        row=0, column=0, columnspan=2, sticky="w"
    )
    url_entry = ttk.Entry(tab_url, textvariable=url_var, font=("Segoe UI", 10))
    url_entry.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 10), ipady=3)

    ai_row = ttk.Frame(tab_url, style="Card.TFrame")
    ai_row.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 8))
    ai_row.columnconfigure(0, weight=1)
    ai_row.columnconfigure(1, weight=1)

    ttk.Label(ai_row, text="AI Agent (API)", style="Card.TLabel").grid(
        row=0, column=0, sticky="w", padx=(0, 8)
    )
    ttk.Label(ai_row, text="Model", style="Card.TLabel").grid(
        row=0, column=1, sticky="w"
    )
    provider_combo = ttk.Combobox(
        ai_row,
        textvariable=provider_label_var,
        values=provider_labels,
        state="readonly",
        font=("Segoe UI", 10),
    )
    provider_combo.grid(row=1, column=0, sticky="ew", pady=(4, 0), padx=(0, 8), ipady=2)

    model_combo = ttk.Combobox(
        ai_row,
        textvariable=model_var,
        font=("Segoe UI", 10),
    )
    model_combo.grid(row=1, column=1, sticky="ew", pady=(4, 0), ipady=2)

    ttk.Label(tab_url, textvariable=key_title_var, style="Card.TLabel").grid(
        row=3, column=0, columnspan=2, sticky="w"
    )
    key_entry = ttk.Entry(tab_url, textvariable=api_key_var, show="*", font=("Segoe UI", 10))
    key_entry.grid(row=4, column=0, sticky="ew", pady=(4, 2), ipady=3)

    def toggle_key():
        key_entry.configure(show="" if show_key.get() else "*")

    eye_chk = ttk.Checkbutton(
        tab_url, text="Hiện", variable=show_key, command=toggle_key, style="Card.TCheckbutton"
    )
    eye_chk.grid(row=4, column=1, padx=(8, 0))
    ttk.Label(tab_url, textvariable=key_hint_var, style="CardHint.TLabel").grid(
        row=5, column=0, columnspan=2, sticky="w", pady=(0, 8)
    )

    base_url_lbl = ttk.Label(
        tab_url, text="Base URL (OpenAI-Compatible)", style="Card.TLabel"
    )
    base_url_lbl.grid(row=6, column=0, columnspan=2, sticky="w")
    base_url_entry = ttk.Entry(tab_url, textvariable=base_url_var, font=("Segoe UI", 9))
    base_url_entry.grid(row=7, column=0, columnspan=2, sticky="ew", pady=(4, 8), ipady=2)

    def _apply_provider_ui(pid: str, resize: bool = False):
        meta = AI_PROVIDERS[pid]
        st = provider_state[pid]
        api_key_var.set(st["api_key"])
        if meta["custom_url"]:
            model_combo.configure(values=meta["default_models"])
            model_var.set(st["model"])
            base_url_var.set(st["base_url"] or meta["default_base_url"])
            base_url_lbl.grid()
            base_url_entry.grid()
        else:
            model_combo.configure(values=["(Tự động)", *meta["default_models"]])
            model_var.set(st["model"] or "(Tự động)")
            base_url_lbl.grid_remove()
            base_url_entry.grid_remove()

        key_title_var.set(meta["key_label"])
        key_hint_var.set(
            "Đã tự nạp API key đã lưu." if st["api_key"] else meta["key_hint"]
        )
        if resize:
            root.update_idletasks()
            req_h = root.winfo_reqheight()
            if root.winfo_height() < req_h:
                root.geometry(f"{max(root.winfo_width(), 640)}x{req_h}")

    def on_provider_change(_event=None):
        nonlocal current_pid
        new_pid = label_to_pid.get(provider_label_var.get(), "gemini")
        if new_pid != current_pid:
            raw_model = model_var.get().strip()
            provider_state[current_pid] = {
                "api_key": api_key_var.get().strip(),
                "model": "" if raw_model == "(Tự động)" else raw_model,
                "base_url": (
                    base_url_var.get().strip()
                    if AI_PROVIDERS[current_pid]["custom_url"]
                    else provider_state[current_pid]["base_url"]
                ),
            }
            current_pid = new_pid
        _apply_provider_ui(current_pid, resize=True)

    provider_combo.bind("<<ComboboxSelected>>", on_provider_change)
    _apply_provider_ui(current_pid, resize=False)

    ttk.Label(tab_url, text="Thư mục lưu kết quả", style="Card.TLabel").grid(
        row=8, column=0, columnspan=2, sticky="w"
    )
    out_entry = ttk.Entry(tab_url, textvariable=out_dir_var, font=("Segoe UI", 9))
    out_entry.grid(row=9, column=0, sticky="ew", pady=(4, 0), ipady=2)

    def browse_out_dir():
        d = filedialog.askdirectory(initialdir=out_dir_var.get() or str(APP_DIR))
        if d:
            out_dir_var.set(d)

    pick_out_btn = ttk.Button(tab_url, text="Đổi…", command=browse_out_dir)
    pick_out_btn.grid(row=9, column=1, padx=(8, 0), pady=(4, 0))

    # --- Tab 2: File PDF có sẵn ---
    tab_pdf = ttk.Frame(tabs, style="Card.TFrame", padding=16)
    tab_pdf.columnconfigure(0, weight=1)
    tabs.add(tab_pdf, text="  Từ File PDF Có Sẵn  ")

    ttk.Label(tab_pdf, text="File PDF nguồn (đã có mục [OCR] và [Dịch])", style="Card.TLabel").grid(
        row=0, column=0, columnspan=2, sticky="w"
    )
    pdf_entry = ttk.Entry(tab_pdf, textvariable=source_var, font=("Segoe UI", 10))
    pdf_entry.grid(row=1, column=0, sticky="ew", pady=(4, 6), ipady=3)

    def browse_pdf():
        f = filedialog.askopenfilename(filetypes=[("PDF", "*.pdf")])
        if f:
            source_var.set(f)

    pick_pdf_btn = ttk.Button(tab_pdf, text="Chọn tệp…", command=browse_pdf)
    pick_pdf_btn.grid(row=1, column=1, padx=(8, 0), pady=(4, 6))
    ttk.Label(
        tab_pdf,
        text="File kết quả sẽ được lưu ngay cạnh file PDF gốc với đuôi “- Việt hóa.pdf”.",
        style="CardHint.TLabel",
    ).grid(row=2, column=0, columnspan=2, sticky="w")

    if initial:
        tabs.select(tab_pdf)

    # --- Tùy chọn gọn ---
    opts_frame = ttk.Frame(container, style="Card.TFrame", padding=(16, 10))
    opts_frame.grid(row=3, column=0, sticky="ew", pady=(10, 0))
    stitch_chk = ttk.Checkbutton(
        opts_frame, text="Nối liền trang (bỏ khoảng hở)", variable=stitch_var, style="Card.TCheckbutton"
    )
    stitch_chk.grid(row=0, column=0, sticky="w", padx=(0, 14))
    compact_chk = ttk.Checkbutton(
        opts_frame, text="Nén JPEG nét cao (nhẹ hơn 6×)", variable=compact_var, style="Card.TCheckbutton"
    )
    compact_chk.grid(row=0, column=1, sticky="w")
    review_chk = ttk.Checkbutton(
        opts_frame,
        text="Duyệt chỉnh từng trang trước khi xuất (nâng cao)",
        variable=review_var,
        style="Card.TCheckbutton",
    )
    review_chk.grid(row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))

    # --- Nút hành động ---
    action_bar = ttk.Frame(container, style="App.TFrame")
    action_bar.grid(row=4, column=0, sticky="ew", pady=(14, 8))
    action_bar.columnconfigure(0, weight=1)

    start_btn = tk.Button(
        action_bar,
        text="Bắt đầu Việt hóa",
        font=("Segoe UI", 11, "bold"),
        bg="#2563eb",
        fg="#ffffff",
        activebackground="#1d4ed8",
        activeforeground="#ffffff",
        relief="flat",
        cursor="hand2",
        padx=18,
        pady=8,
    )
    start_btn.grid(row=0, column=0, sticky="ew")

    cancel_btn = ttk.Button(action_bar, text="Dừng", state="disabled")
    cancel_btn.grid(row=0, column=1, padx=(8, 0), ipady=6)

    # --- Thanh tiến trình & Mở kết quả ---
    pbar = ttk.Progressbar(container, mode="determinate", maximum=100)
    pbar.grid(row=5, column=0, sticky="ew", pady=(2, 6))

    status_lbl = ttk.Label(container, textvariable=status_var, style="Sub.TLabel", wraplength=540)
    status_lbl.grid(row=6, column=0, sticky="w")

    result_bar = ttk.Frame(container, style="App.TFrame")
    result_bar.grid(row=7, column=0, sticky="w", pady=(10, 0))
    open_file_btn = ttk.Button(
        result_bar,
        text="Mở file PDF vừa xuất",
        state="disabled",
        command=lambda: last_output[0] and last_output[0].exists() and _open_path(last_output[0]),
    )
    open_file_btn.pack(side="left")
    open_dir_btn = ttk.Button(
        result_bar,
        text="Mở thư mục kết quả",
        command=lambda: _open_path(
            last_output[0].parent if last_output[0] else Path(out_dir_var.get() or APP_DIR)
        ),
    )
    open_dir_btn.pack(side="left", padx=(8, 0))

    inputs_to_lock = [
        url_entry,
        provider_combo,
        model_combo,
        key_entry,
        eye_chk,
        base_url_entry,
        out_entry,
        pick_out_btn,
        pdf_entry,
        pick_pdf_btn,
        stitch_chk,
        compact_chk,
        review_chk,
        start_btn,
    ]

    def set_busy(is_busy: bool):
        nonlocal running
        running = is_busy
        state = "disabled" if is_busy else "normal"
        for idx_tab in (0, 1):
            tabs.tab(idx_tab, state=state)
        for w in inputs_to_lock:
            w.configure(state=state)
        if not is_busy:
            provider_combo.configure(state="readonly")
        cancel_btn.configure(state="normal" if is_busy else "disabled")
        start_btn.configure(bg="#93c5fd" if is_busy else "#2563eb")
        if is_busy:
            open_file_btn.configure(state="disabled")

    def request_cancel():
        if running:
            cancel_flag.set()
            cancel_btn.configure(state="disabled")
            status_var.set("Đang dừng sau bước hiện tại...")

    cancel_btn.configure(command=request_cancel)
    root.protocol("WM_DELETE_WINDOW", lambda: request_cancel() if running else root.destroy())

    page_prog_re = re.compile(r"Trang\s+(\d+)\s*/\s*(\d+)")
    ocr_prog_re = re.compile(r"(\d+)\s*/\s*(\d+)")

    def execute_task(task):
        cancel_flag.clear()
        set_busy(True)
        pbar.stop()
        pbar.configure(mode="indeterminate", value=0)
        pbar.start(14)
        events: queue.Queue = queue.Queue()
        notices: list[str] = []

        def progress(msg: str):
            if cancel_flag.is_set():
                raise Cancelled()
            events.put(("progress", msg))

        def review_on_main(art, vi, regions, number):
            if cancel_flag.is_set():
                raise Cancelled()
            done = threading.Event()
            box_res: dict = {}
            events.put(("review", (art, vi, regions, number, done, box_res)))
            done.wait()
            if "exc" in box_res:
                raise box_res["exc"]
            return box_res["result"]

        def worker():
            try:
                out_path, msg = task(progress, notices, review_on_main)
                events.put(("done", (out_path, msg)))
            except Cancelled:
                events.put(("cancelled", None))
            except Exception as exc:
                events.put(("error", exc))

        def update_bar(msg: str):
            m = page_prog_re.search(msg) or ocr_prog_re.search(msg)
            if m and int(m.group(2)) > 0:
                cur_n, tot_n = int(m.group(1)), int(m.group(2))
                if str(pbar.cget("mode")) != "determinate":
                    pbar.stop()
                    pbar.configure(mode="determinate", maximum=100)
                pbar.configure(value=min(100, round(cur_n * 100 / tot_n)))

        def finish():
            pbar.stop()
            set_busy(False)

        def poll():
            while True:
                try:
                    kind, payload = events.get_nowait()
                except queue.Empty:
                    break
                if kind == "progress":
                    if payload.startswith("Các trang giữ nguyên:"):
                        notices.append(payload)
                    update_bar(payload)
                    status_var.set(payload)
                elif kind == "review":
                    art, vi, regions, number, done, box_res = payload
                    try:
                        box_res["result"] = review_page(root, art, vi, regions, number)
                    except Exception as exc:
                        box_res["exc"] = exc
                    finally:
                        done.set()
                elif kind == "done":
                    out_path, msg = payload
                    pbar.stop()
                    pbar.configure(mode="determinate", value=100)
                    last_output[0] = out_path
                    if out_path and out_path.exists():
                        open_file_btn.configure(state="normal")
                    status_var.set(msg + ("\n" + notices[-1] if notices else ""))
                    finish()
                    return
                elif kind == "cancelled":
                    pbar.stop()
                    pbar.configure(mode="determinate", value=0)
                    status_var.set("Đã dừng xử lý.")
                    finish()
                    return
                elif kind == "error":
                    pbar.stop()
                    pbar.configure(mode="determinate", value=0)
                    status_var.set("Xảy ra lỗi khi xử lý.")
                    finish()
                    messagebox.showerror("Việt Hóa Truyện", str(payload))
                    return
            root.after(60, poll)

        threading.Thread(target=worker, daemon=True).start()
        root.after(60, poll)

    def start_action():
        active_tab = tabs.index(tabs.select())
        if active_tab == 0:
            url = url_var.get().strip()
            if not url:
                messagebox.showinfo("Thiếu link", "Hãy dán link chương truyện vào ô nhập.")
                url_entry.focus_set()
                return
            pid = label_to_pid.get(provider_label_var.get(), current_pid)
            meta = AI_PROVIDERS[pid]
            entered_key = api_key_var.get().strip()
            raw_model = model_var.get().strip()
            entered_model = "" if raw_model in ("", "(Tự động)") else raw_model
            entered_url = base_url_var.get().strip()

            api_key = entered_key or load_provider_api_key(pid) or ""
            if meta["requires_key"] and not api_key:
                messagebox.showwarning(
                    f"Thiếu {meta['key_label']}",
                    f"Cần {meta['key_label']} để OCR và dịch sang tiếng Việt.\n"
                    f"Hãy dán key vào ô {meta['key_label']} (chỉ cần nhập 1 lần).",
                )
                key_entry.focus_set()
                return
            if meta["custom_url"] and (not entered_url or not entered_model):
                messagebox.showwarning(
                    "Thiếu thông tin Custom API",
                    "Vui lòng nhập đầy đủ Base URL và tên Model cho Custom API.",
                )
                if not entered_url:
                    base_url_entry.focus_set()
                else:
                    model_combo.focus_set()
                return

            provider_state[pid] = {
                "api_key": entered_key or api_key,
                "model": entered_model,
                "base_url": entered_url if meta["custom_url"] else meta["default_base_url"],
            }
            save_ai_settings(
                provider=pid,
                api_key=entered_key,
                model=entered_model,
                base_url=entered_url if meta["custom_url"] else None,
                set_active=True,
                clear_empty_key=(meta["custom_url"] and not entered_key),
            )
            if entered_key:
                key_hint_var.set(f"Đã mã hóa & lưu {meta['key_label']} an toàn cho tài khoản Windows.")
            out_dir = out_dir_var.get().strip() or str(APP_DIR / "comic_output")

            def task(progress, _notices, review_cb):
                res = translate_and_apply(
                    url=url,
                    output_dir=out_dir,
                    make_pdf=True,
                    engine=pid,
                    api_key=api_key or None,
                    model=entered_model or None,
                    base_url=entered_url if meta["custom_url"] else None,
                    apply_viet_hoa=True,
                    stitch=stitch_var.get(),
                    compact=compact_var.get(),
                    progress=progress,
                    review=review_cb,
                    review_all=review_var.get(),
                )
                final_pdf = res.get("viet_hoa_pdf_path") or res.get("translated_pdf_path")
                if final_pdf:
                    p = Path(final_pdf)
                    return p, f"Hoàn tất! Đã lưu: {p.name}"
                return None, "Đã hoàn tất OCR."

            execute_task(task)
        else:
            path = Path(source_var.get().strip())
            if not path.is_file():
                browse_pdf()
                path = Path(source_var.get().strip())
                if not path.is_file():
                    return

            def task(progress, _notices, review_cb):
                output = convert(
                    path,
                    None,
                    progress,
                    review_cb,
                    review_all=review_var.get(),
                    stitch=stitch_var.get(),
                    compact=compact_var.get(),
                )
                return output, f"Hoàn tất! Đã lưu: {output.name}"

            execute_task(task)

    start_btn.configure(command=start_action)

    root.update_idletasks()
    w = max(root.winfo_reqwidth(), 640)
    h = max(root.winfo_reqheight(), 560)
    sx = max(0, (root.winfo_screenwidth() - w) // 2)
    sy = max(0, (root.winfo_screenheight() - h) // 2)
    root.geometry(f"{w}x{h}+{sx}+{sy}")
    root.mainloop()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(
        description="Việt hóa PDF có bảng dịch trên từng trang hoặc tải & dịch trực tiếp từ URL."
    )
    parser.add_argument("pdf", nargs="?")
    parser.add_argument("-o", "--output")
    parser.add_argument(
        "--automatic", action="store_true", help="Dùng OCR kể cả với PDF mẫu."
    )
    parser.add_argument(
        "--url",
        help="Link chapter (Kuaikan, Manhuagui, Newtoki, MangaDex, HTML…) để tải, dịch và Việt hóa.",
    )
    parser.add_argument("--images-dir", help="Thư mục chứa ảnh để OCR, dịch và Việt hóa.")
    parser.add_argument(
        "--output-dir",
        default=str(APP_DIR / "comic_output"),
        help="Thư mục lưu kết quả khi dùng --url hoặc --images-dir.",
    )
    parser.add_argument(
        "--engine",
        choices=["auto", "tesseract", *AI_PROVIDERS.keys()],
        default="auto",
        help="AI Agent / Engine OCR.",
    )
    parser.add_argument("--api-key", default=None, help="API Key cho AI Agent đã chọn.")
    parser.add_argument("--model", default=None, help="Tên model AI tùy chọn.")
    parser.add_argument("--base-url", default=None, help="Base URL cho Custom / OpenAI-Compatible API.")
    parser.add_argument("--max-pages", type=int, default=None)
    parser.add_argument("--no-viet-hoa", action="store_true")
    parser.add_argument("--lossless", action="store_true")
    parser.add_argument("--no-stitch", action="store_true")
    args = parser.parse_args()
    if args.url or args.images_dir:
        try:
            res = translate_and_apply(
                url=args.url,
                images_dir=args.images_dir,
                output_dir=args.output_dir,
                make_pdf=True,
                engine=args.engine,
                api_key=args.api_key,
                model=args.model,
                base_url=args.base_url,
                max_pages=args.max_pages,
                apply_viet_hoa=not args.no_viet_hoa,
                viet_hoa_output=args.output,
                stitch=not args.no_stitch,
                compact=not args.lossless,
            )
            saved = res.get("viet_hoa_pdf_path") or res.get("translated_pdf_path")
            if saved:
                print(f"Đã lưu: {saved}")
        except Exception as exc:
            sys.exit(str(exc))
    elif args.output or args.pdf:
        if not args.pdf:
            parser.error("Thiếu PDF nguồn")
        try:
            saved = convert(
                args.pdf,
                args.output,
                automatic=args.automatic,
                stitch=not args.no_stitch,
                compact=not args.lossless,
            )
            print(f"Đã lưu: {saved}")
        except Exception as exc:
            sys.exit(str(exc))
    else:
        gui(args.pdf)
