#!/usr/bin/env python3
"""YouTube video ve çalma listesi MP4 indirici (Tkinter görsel arayüz)."""

from __future__ import annotations

import queue
import re
import shutil
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

import yt_dlp

from yt_indir import (
    QUALITY_MAP,
    build_base_ydl_opts,
    check_dependencies,
    classify_url,
    format_bytes,
    install_missing_dependencies,
    is_valid_youtube_url,
)

COOKIE_EXTENSION_URL = (
    "https://chromewebstore.google.com/detail/"
    "get-cookies-txt-locally/cclelndahbckbenkjhflpdbgdldlbecc"
)

QUALITY_OPTIONS: list[tuple[str, str]] = [
    ("En iyi kalite", "best"),
    ("2160p (4K Ultra HD)", "2160p"),
    ("1440p (2K QHD)", "1440p"),
    ("1080p (Full HD)", "1080p"),
    ("720p (HD)", "720p"),
    ("480p (SD)", "480p"),
    ("360p (Düşük)", "360p"),
]

DEFAULT_CHROME_PROFILE = "chrome:/Users/veysel/Library/Application Support/Google/Chrome/Default"

BROWSER_OPTIONS: list[str] = [
    DEFAULT_CHROME_PROFILE,
    "Yok",
    "chrome",
    "chrome:Profile 1",
    "safari",
    "firefox",
    "brave",
    "edge",
    "chromium",
]
ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*m")


def find_default_cookie_file() -> Path | None:
    """Proje klasörü veya İndirilenler içindeki en güncel cookies.txt dosyasını bulur."""
    candidates: list[Path] = []
    local_cookie = Path("cookies.txt")
    if local_cookie.is_file():
        candidates.append(local_cookie.resolve())

    downloads_dir = Path.home() / "Downloads"
    if downloads_dir.is_dir():
        for pattern in ("cookies.txt", "*cookies*.txt"):
            for item in downloads_dir.glob(pattern):
                if item.is_file():
                    candidates.append(item)

    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


class DownloadCancelledError(Exception):
    """Kullanıcı arayüzden indirmeyi iptal ettiğinde fırlatılır."""


class YouTubeDownloaderGUI:
    """YouTube MP4 indirici için Tkinter masaüstü arayüzü."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("YouTube MP4 İndirici")
        self.root.minsize(680, 560)

        self.event_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.cancel_event = threading.Event()
        self.worker_thread: threading.Thread | None = None

        self.url_var = tk.StringVar()
        self.quality_var = tk.StringVar(value=QUALITY_OPTIONS[0][0])
        self.playlist_mode_var = tk.StringVar(value="auto")
        self.output_var = tk.StringVar(value=str(Path("indirilenler").resolve()))
        found_cookie = find_default_cookie_file()
        self.browser_var = tk.StringVar(value="Yok" if found_cookie else DEFAULT_CHROME_PROFILE)
        self.cookie_file_var = tk.StringVar(value=str(found_cookie) if found_cookie else "")
        self.status_var = tk.StringVar(value="Hazır")
        self.progress_var = tk.DoubleVar(value=0.0)

        self._build_ui()
        self._poll_events()
        self.root.after(250, self._check_startup_dependencies)

    def _build_ui(self) -> None:
        main = ttk.Frame(self.root, padding=16)
        main.grid(row=0, column=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main.columnconfigure(1, weight=1)
        main.rowconfigure(7, weight=1)

        # URL
        ttk.Label(main, text="YouTube Linki:").grid(row=0, column=0, sticky="w", pady=(0, 8))
        url_frame = ttk.Frame(main)
        url_frame.grid(row=0, column=1, sticky="ew", pady=(0, 8))
        url_frame.columnconfigure(0, weight=1)
        self.url_entry = ttk.Entry(url_frame, textvariable=self.url_var)
        self.url_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ttk.Button(url_frame, text="Yapıştır", command=self._paste_url).grid(row=0, column=1)

        # Kalite
        ttk.Label(main, text="Kalite (MP4):").grid(row=1, column=0, sticky="w", pady=4)
        quality_combo = ttk.Combobox(
            main,
            textvariable=self.quality_var,
            values=[label for label, _ in QUALITY_OPTIONS],
            state="readonly",
            width=28,
        )
        quality_combo.grid(row=1, column=1, sticky="w", pady=4)

        # Liste modu
        ttk.Label(main, text="İndirme Modu:").grid(row=2, column=0, sticky="w", pady=4)
        mode_frame = ttk.Frame(main)
        mode_frame.grid(row=2, column=1, sticky="w", pady=4)
        ttk.Radiobutton(mode_frame, text="Otomatik", variable=self.playlist_mode_var, value="auto").pack(side="left", padx=(0, 12))
        ttk.Radiobutton(mode_frame, text="Tek Video", variable=self.playlist_mode_var, value="no").pack(side="left", padx=(0, 12))
        ttk.Radiobutton(mode_frame, text="Tüm Çalma Listesi", variable=self.playlist_mode_var, value="yes").pack(side="left")

        # Kayıt klasörü
        ttk.Label(main, text="Kayıt Klasörü:").grid(row=3, column=0, sticky="w", pady=4)
        out_frame = ttk.Frame(main)
        out_frame.grid(row=3, column=1, sticky="ew", pady=4)
        out_frame.columnconfigure(0, weight=1)
        ttk.Entry(out_frame, textvariable=self.output_var).grid(row=0, column=0, sticky="ew", padx=(0, 8))
        ttk.Button(out_frame, text="Klasör Seç...", command=self._choose_output_dir).grid(row=0, column=1, padx=(0, 6))
        ttk.Button(out_frame, text="Aç", command=self._open_output_dir).grid(row=0, column=2)

        # Çerez ayarları
        ttk.Label(main, text="Tarayıcı Çerezi:").grid(row=4, column=0, sticky="w", pady=4)
        cookie_frame = ttk.Frame(main)
        cookie_frame.grid(row=4, column=1, sticky="ew", pady=4)
        cookie_frame.columnconfigure(2, weight=1)
        ttk.Combobox(
            cookie_frame,
            textvariable=self.browser_var,
            values=BROWSER_OPTIONS,
            width=28,
        ).grid(row=0, column=0, padx=(0, 10))
        ttk.Label(cookie_frame, text="veya cookies.txt:").grid(row=0, column=1, padx=(0, 6))
        ttk.Entry(cookie_frame, textvariable=self.cookie_file_var).grid(row=0, column=2, sticky="ew", padx=(0, 6))
        ttk.Button(cookie_frame, text="Dosya...", command=self._choose_cookie_file).grid(row=0, column=3, padx=(0, 6))
        ttk.Button(cookie_frame, text="Otomatik Bul", command=self._auto_find_cookie_file).grid(row=0, column=4, padx=(0, 6))
        ttk.Button(cookie_frame, text="Eklenti Rehberi", command=self._open_cookie_guide).grid(row=0, column=5)

        # İşlem butonları
        btn_frame = ttk.Frame(main)
        btn_frame.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(12, 8))
        self.start_btn = ttk.Button(btn_frame, text="İndirmeyi Başlat", command=self._start_download)
        self.start_btn.pack(side="left", padx=(0, 8))
        self.cancel_btn = ttk.Button(btn_frame, text="İptal Et", command=self._cancel_download, state="disabled")
        self.cancel_btn.pack(side="left", padx=(0, 8))
        self.setup_btn = ttk.Button(btn_frame, text="Bileşenleri Kontrol Et / Kur", command=self._run_setup_ui)
        self.setup_btn.pack(side="right")

        # İlerleme çubuğu ve durum
        prog_frame = ttk.Frame(main)
        prog_frame.grid(row=6, column=0, columnspan=2, sticky="ew", pady=(4, 8))
        prog_frame.columnconfigure(0, weight=1)
        self.progress_bar = ttk.Progressbar(prog_frame, variable=self.progress_var, maximum=100.0)
        self.progress_bar.grid(row=0, column=0, sticky="ew")
        ttk.Label(prog_frame, textvariable=self.status_var).grid(row=1, column=0, sticky="w", pady=(4, 0))

        # Log alanı
        log_frame = ttk.LabelFrame(main, text="Kayıtlar", padding=6)
        log_frame.grid(row=7, column=0, columnspan=2, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log_text = tk.Text(log_frame, height=12, wrap="word", state="disabled")
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=scrollbar.set)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

    def _paste_url(self) -> None:
        try:
            text = self.root.clipboard_get().strip()
            if text:
                self.url_var.set(text)
        except tk.TclError:
            pass

    def _choose_output_dir(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.output_var.get() or ".")
        if selected:
            self.output_var.set(selected)

    def _open_output_dir(self) -> None:
        path = Path(self.output_var.get().strip() or "indirilenler")
        path.mkdir(parents=True, exist_ok=True)
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        elif sys.platform == "win32":
            subprocess.Popen(["explorer", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])

    def _choose_cookie_file(self) -> None:
        selected = filedialog.askopenfilename(
            title="cookies.txt Seç",
            filetypes=[("Metin Dosyaları", "*.txt"), ("Tüm Dosyalar", "*.*")],
        )
        if selected:
            self.cookie_file_var.set(selected)
            self.browser_var.set("Yok")

    def _auto_find_cookie_file(self) -> None:
        found = find_default_cookie_file()
        if found:
            self.cookie_file_var.set(str(found))
            self.browser_var.set("Yok")
            self._append_log(f"Çerez dosyası bulundu: {found}")
        else:
            messagebox.showinfo(
                "Bulunamadı",
                "Proje klasöründe veya İndirilenler (Downloads) klasöründe cookies.txt bulunamadı.",
            )

    def _open_cookie_guide(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("cookies.txt Eklenti Rehberi")
        win.resizable(False, False)
        frame = ttk.Frame(win, padding=16)
        frame.pack(fill="both", expand=True)

        ttk.Label(
            frame,
            text=(
                "Üyelere özel videolar için YouTube çerezlerini dışa aktarma:\n\n"
                "1. Aşağıdaki butonla Chrome'da 'Get cookies.txt LOCALLY' eklentisini kurun.\n"
                "2. YouTube'a (üyeliğinizin açık olduğu hesapla) girin.\n"
                "3. Eklenti simgesine tıklayıp 'Export' ile cookies.txt dosyasını indirin.\n"
                "4. 'cookies.txt Bul' butonuna tıklayın (İndirilenler'den otomatik seçilir)."
            ),
            justify="left",
        ).pack(anchor="w", pady=(0, 12))

        btns = ttk.Frame(frame)
        btns.pack(fill="x")
        ttk.Button(
            btns,
            text="1. Eklenti Sayfasını Aç",
            command=lambda: webbrowser.open(COOKIE_EXTENSION_URL),
        ).pack(side="left", padx=(0, 6))
        ttk.Button(
            btns,
            text="2. YouTube'u Aç",
            command=lambda: webbrowser.open("https://www.youtube.com"),
        ).pack(side="left", padx=(0, 6))
        ttk.Button(
            btns,
            text="3. cookies.txt Bul",
            command=lambda: (self._auto_find_cookie_file(), win.destroy()),
        ).pack(side="left")

    def _check_startup_dependencies(self) -> None:
        missing = check_dependencies()
        if not missing:
            return
        names = ", ".join(missing)
        if messagebox.askyesno(
            "Eksik Bileşenler",
            f"Sistemde şu bileşenler eksik görünüyor: {names}\n\n"
            "Otomatik olarak kurulmasını ister misiniz?",
        ):
            self._run_setup_ui()

    def _run_setup_ui(self) -> None:
        missing = check_dependencies()
        if not missing:
            self._append_log("Tüm gerekli bileşenler (yt-dlp, ffmpeg, JavaScript runtime) kurulu.")
            messagebox.showinfo("Hazır", "Tüm gerekli bileşenler sisteminizde kurulu.")
            return

        self.setup_btn.configure(state="disabled")
        self.status_var.set("Eksik bileşenler kuruluyor...")
        self._append_log(f"--- Eksik bileşenler kuruluyor: {', '.join(missing)} ---")

        def worker() -> None:
            ok, remaining = install_missing_dependencies(
                log_fn=lambda msg: self.event_queue.put(("log", msg))
            )
            self.event_queue.put(("setup_done", (ok, remaining)))

        threading.Thread(target=worker, daemon=True).start()

    def _append_log(self, message: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", message + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _set_running(self, running: bool) -> None:
        self.start_btn.configure(state="disabled" if running else "normal")
        self.cancel_btn.configure(state="normal" if running else "disabled")

    def _start_download(self) -> None:
        url = self.url_var.get().strip()
        if not is_valid_youtube_url(url):
            messagebox.showerror("Geçersiz Link", "Lütfen geçerli bir YouTube video veya liste linki girin.")
            return

        output_dir = Path(self.output_var.get().strip() or "indirilenler")
        cookie_path_str = self.cookie_file_var.get().strip()
        cookie_file = Path(cookie_path_str) if cookie_path_str else None
        if cookie_file and not cookie_file.is_file():
            messagebox.showerror("Hata", f"Çerez dosyası bulunamadı:\n{cookie_file}")
            return

        quality_map = dict(QUALITY_OPTIONS)
        quality_key = quality_map.get(self.quality_var.get(), "best")
        browser = self.browser_var.get().strip()
        cookies_from_browser = None if not browser or browser == "Yok" else browser
        playlist_mode = self.playlist_mode_var.get()

        self.cancel_event.clear()
        self.progress_var.set(0.0)
        self.status_var.set("Hazırlanıyor...")
        self._set_running(True)
        self._append_log(f"--- İndirme başlatıldı ({quality_key}) ---")

        if shutil.which("ffmpeg") is None:
            self._append_log("Uyarı: 'ffmpeg' bulunamadı; yüksek kalitelerde birleştirme sorunlu olabilir.")

        self.worker_thread = threading.Thread(
            target=self._download_worker,
            args=(url, quality_key, output_dir, playlist_mode, cookies_from_browser, cookie_file),
            daemon=True,
        )
        self.worker_thread.start()

    def _cancel_download(self) -> None:
        self.cancel_event.set()
        self.status_var.set("İptal ediliyor...")
        self._append_log("İptal isteği gönderildi...")

    def _download_worker(
        self,
        url: str,
        quality_key: str,
        output_dir: Path,
        playlist_mode: str,
        cookies_from_browser: str | None,
        cookie_file: Path | None,
    ) -> None:
        output_dir.mkdir(parents=True, exist_ok=True)
        _, has_list = classify_url(url)

        if playlist_mode == "no":
            download_playlist = False
        elif playlist_mode == "yes":
            download_playlist = True
        else:
            download_playlist = has_list

        if download_playlist:
            outtmpl = str(output_dir / "%(playlist_title)s" / "%(playlist_index)02d - %(title)s.%(ext)s")
        else:
            outtmpl = str(output_dir / "%(title)s.%(ext)s")

        last_title = {"value": ""}

        def progress_hook(d: dict[str, Any]) -> None:
            if self.cancel_event.is_set():
                raise DownloadCancelledError("İndirme kullanıcı tarafından iptal edildi.")

            status = d.get("status")
            info = d.get("info_dict") or {}
            title = info.get("title") or Path(d.get("filename", "")).name

            if status == "downloading":
                if title and title != last_title["value"]:
                    last_title["value"] = title
                    self.event_queue.put(("log", f"İndiriliyor: {title}"))

                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes") or 0
                pct = (downloaded / total * 100.0) if total else 0.0
                speed = (d.get("_speed_str") or "").strip()
                eta = (d.get("_eta_str") or "").strip()

                status_text = (
                    f"{pct:.1f}% | {format_bytes(downloaded)}/{format_bytes(total)}"
                    + (f" | {speed}" if speed else "")
                    + (f" | Kalan: {eta}" if eta else "")
                )
                self.event_queue.put(("progress", (pct, status_text)))

            elif status == "finished":
                self.event_queue.put(("progress", (100.0, "MP4 birleştiriliyor/hazırlanıyor...")))

        class GuiLogger:
            def __init__(self, q: queue.Queue[tuple[str, Any]]) -> None:
                self.q = q

            def debug(self, msg: str) -> None:
                pass

            def warning(self, msg: str) -> None:
                self.q.put(("log", f"Uyarı: {ANSI_ESCAPE_RE.sub('', msg)}"))

            def error(self, msg: str) -> None:
                self.q.put(("log", f"Hata: {ANSI_ESCAPE_RE.sub('', msg)}"))

        ydl_opts = build_base_ydl_opts(
            max_height=QUALITY_MAP[quality_key],
            outtmpl=outtmpl,
            download_playlist=download_playlist,
            cookies_from_browser=cookies_from_browser,
            cookie_file=cookie_file,
        )
        ydl_opts.update(
            {
                "progress_hooks": [progress_hook],
                "logger": GuiLogger(self.event_queue),
            }
        )

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if info is None:
                    self.event_queue.put(("done", (False, "Video veya liste bilgisi alınamadı.")))
                    return
                if "entries" in info:
                    entries = list(info.get("entries") or [])
                    ok_count = sum(1 for e in entries if e is not None)
                    fail_count = len(entries) - ok_count
                    msg = f"Tamamlandı: {ok_count} video indirildi" + (
                        f", {fail_count} video indirilemedi." if fail_count else "."
                    )
                    self.event_queue.put(("done", (True, msg)))
                else:
                    self.event_queue.put(("done", (True, f"Tamamlandı: {info.get('title', 'Video')}")))
        except DownloadCancelledError as exc:
            self.event_queue.put(("done", (False, str(exc))))
        except Exception as exc:
            self.event_queue.put(("done", (False, f"İndirme hatası: {exc}")))

    def _poll_events(self) -> None:
        try:
            while True:
                kind, payload = self.event_queue.get_nowait()
                if kind == "log":
                    self._append_log(payload)
                elif kind == "progress":
                    pct, text = payload
                    self.progress_var.set(pct)
                    self.status_var.set(text)
                elif kind == "setup_done":
                    ok, remaining = payload
                    self.setup_btn.configure(state="normal")
                    if ok:
                        self.status_var.set("Kurulum tamamlandı")
                        messagebox.showinfo("Kurulum Tamamlandı", "Tüm eksik bileşenler başarıyla kuruldu.")
                    else:
                        self.status_var.set("Bazı bileşenler kurulamadı")
                        messagebox.showwarning(
                            "Eksik Kalanlar",
                            f"Şu bileşenler otomatik kurulamadı: {', '.join(remaining)}",
                        )
                elif kind == "done":
                    success, message = payload
                    self._set_running(False)
                    self.status_var.set(message)
                    self._append_log(message)
                    if success:
                        self.progress_var.set(100.0)
                        messagebox.showinfo("Tamamlandı", message)
                    else:
                        messagebox.showwarning("Durduruldu / Hata", message)
        except queue.Empty:
            pass
        finally:
            self.root.after(100, self._poll_events)


def main() -> None:
    root = tk.Tk()
    YouTubeDownloaderGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
