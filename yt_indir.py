#!/usr/bin/env python3
"""YouTube video ve çalma listesi MP4 indirici."""

from __future__ import annotations

import argparse
import importlib.util
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

try:
    import yt_dlp
except ImportError:
    print("'yt-dlp' paketi bulunamadı, pip ile otomatik kuruluyor...")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-U", "yt-dlp"])
        import yt_dlp  # type: ignore[no-redef]
    except Exception as exc:
        print(
            f"Hata: 'yt-dlp' otomatik kurulamadı ({exc}).\n"
            "Elle kurmak için: pip install -r requirements.txt",
            file=sys.stderr,
        )
        sys.exit(1)


QUALITY_MAP: dict[str, int | None] = {
    "best": None,
    "en-iyi": None,
    "2160p": 2160,
    "4k": 2160,
    "1440p": 1440,
    "2k": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
    "360p": 360,
}

INTERACTIVE_QUALITIES: list[tuple[str, str]] = [
    ("best", "En iyi kalite (mevcut en yüksek çözünürlük)"),
    ("2160p", "2160p (4K Ultra HD)"),
    ("1440p", "1440p (2K QHD)"),
    ("1080p", "1080p (Full HD)"),
    ("720p", "720p (HD)"),
    ("480p", "480p (SD)"),
    ("360p", "360p (Düşük)"),
]


def is_valid_youtube_url(url: str) -> bool:
    """Verilen metnin geçerli bir YouTube URL'si olup olmadığını kontrol eder."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    host = (parsed.netloc or "").lower()
    return host in {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
        "www.youtu.be",
    }


def classify_url(url: str) -> tuple[bool, bool]:
    """URL'nin video+liste karışımı mı yoksa saf liste mi olduğunu döndürür.

    Returns:
        (has_video, has_playlist)
    """
    parsed = urlparse(url.strip())
    qs = parse_qs(parsed.query)
    has_list = "list" in qs and bool(qs["list"][0])
    has_video = (
        ("v" in qs and bool(qs["v"][0]))
        or "youtu.be" in parsed.netloc.lower()
        or parsed.path.startswith("/shorts/")
    )
    return has_video, has_list


def build_format_selector(max_height: int | None) -> str:
    """İstenen maksimum çözünürlüğe göre MP4 uyumlu yt-dlp format seçici üretir."""
    if max_height is None:
        return (
            "bestvideo[ext=mp4]+bestaudio[ext=m4a]/"
            "bestvideo+bestaudio/"
            "best[ext=mp4]/best"
        )
    return (
        f"bestvideo[height<={max_height}][ext=mp4]+bestaudio[ext=m4a]/"
        f"bestvideo[height<={max_height}]+bestaudio/"
        f"best[height<={max_height}][ext=mp4]/"
        f"best[height<={max_height}]"
    )


def format_bytes(num_bytes: float | None) -> str:
    """Bayt değerini okunabilir birime çevirir."""
    if not num_bytes or num_bytes <= 0:
        return "?"
    units = ["B", "KB", "MB", "GB"]
    size = float(num_bytes)
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


class DownloadProgress:
    """yt-dlp ilerleme bilgilerini tek satırda temiz şekilde gösterir."""

    def __init__(self) -> None:
        self._last_title: str = ""

    def hook(self, d: dict[str, Any]) -> None:
        status = d.get("status")
        info = d.get("info_dict") or {}
        title = info.get("title") or Path(d.get("filename", "")).name

        if status == "downloading":
            if title and title != self._last_title:
                self._last_title = title
                print(f"\nİndiriliyor: {title}")

            percent = (d.get("_percent_str") or "").strip()
            speed = (d.get("_speed_str") or "").strip()
            eta = (d.get("_eta_str") or "").strip()
            downloaded = format_bytes(d.get("downloaded_bytes"))
            total = format_bytes(
                d.get("total_bytes") or d.get("total_bytes_estimate")
            )

            parts = [p for p in [percent, f"{downloaded}/{total}", speed, f"Kalan: {eta}" if eta else ""] if p]
            line = " | ".join(parts)
            print(f"\r  {line:<70}", end="", flush=True)

        elif status == "finished":
            print(f"\r  İndirme tamamlandı, MP4 birleştiriliyor/hazırlanıyor...{' ' * 20}")

        elif status == "error":
            print(f"\n  Hata oluştu: {title}")


def detect_js_runtimes() -> dict[str, dict[str, str | None]]:
    """Sistemde kurulu JavaScript çalışma zamanlarını yt-dlp formatında döndürür."""
    runtimes: dict[str, dict[str, str | None]] = {}
    for name in ("deno", "node", "bun", "quickjs"):
        found = shutil.which(name)
        if found:
            runtimes[name] = {"path": found}
    return runtimes


def check_dependencies() -> list[str]:
    """Eksik sistem bileşenlerinin listesini döndürür (yt-dlp, ffmpeg, js_runtime)."""
    missing: list[str] = []
    if importlib.util.find_spec("yt_dlp") is None:
        missing.append("yt-dlp")
    if shutil.which("ffmpeg") is None:
        missing.append("ffmpeg")
    if not detect_js_runtimes():
        missing.append("node")
    return missing


def install_missing_dependencies(
    log_fn: Callable[[str], None] = print,
) -> tuple[bool, list[str]]:
    """Eksik bileşenleri otomatik kurmayı dener.

    Returns:
        (all_ok, remaining_missing)
    """
    missing = check_dependencies()
    if not missing:
        log_fn("Tüm gerekli bileşenler (yt-dlp, ffmpeg, JavaScript runtime) zaten kurulu.")
        return True, []

    if "yt-dlp" in missing:
        log_fn("Kuruluyor: yt-dlp (pip)...")
        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install", "-U", "yt-dlp"])
            log_fn("yt-dlp kuruldu.")
        except Exception as exc:
            log_fn(f"Hata: yt-dlp kurulamadı ({exc}).")

    brew_deps = [dep for dep in ("ffmpeg", "node") if dep in missing]
    if brew_deps:
        if sys.platform == "darwin" and shutil.which("brew"):
            for dep in brew_deps:
                log_fn(f"Kuruluyor: {dep} (Homebrew)...")
                try:
                    proc = subprocess.run(
                        ["brew", "install", dep],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    if proc.returncode == 0:
                        log_fn(f"{dep} başarıyla kuruldu.")
                    else:
                        err = (proc.stderr or proc.stdout or "").strip()
                        log_fn(f"Hata: {dep} kurulamadı: {err}")
                except Exception as exc:
                    log_fn(f"Hata: {dep} kurulurken istisna oluştu: {exc}")
        elif sys.platform == "win32" and shutil.which("winget"):
            pkg_map = {"ffmpeg": "Gyan.FFmpeg", "node": "OpenJS.NodeJS.LTS"}
            for dep in brew_deps:
                log_fn(f"Kuruluyor: {dep} (winget)...")
                subprocess.run(
                    ["winget", "install", "--id", pkg_map[dep], "-e", "--silent"],
                    check=False,
                )
        else:
            log_fn(
                "Otomatik paket yöneticisi (Homebrew / winget) bulunamadı. "
                f"Lütfen şu araçları elle kurun: {', '.join(brew_deps)}"
            )

    remaining = check_dependencies()
    return len(remaining) == 0, remaining


def build_base_ydl_opts(
    *,
    max_height: int | None,
    outtmpl: str,
    download_playlist: bool,
    cookies_from_browser: str | None = None,
    cookie_file: Path | None = None,
) -> dict[str, Any]:
    """CLI ve GUI için ortak yt-dlp ayar sözlüğünü oluşturur."""
    opts: dict[str, Any] = {
        "format": build_format_selector(max_height),
        "merge_output_format": "mp4",
        "outtmpl": outtmpl,
        "noplaylist": not download_playlist,
        "ignoreerrors": download_playlist,
        "cachedir": False,
        "windowsfilenames": True,
        "retries": 5,
        "fragment_retries": 5,
    }

    js_runtimes = detect_js_runtimes()
    if js_runtimes:
        opts["js_runtimes"] = js_runtimes
        opts["remote_components"] = ["ejs:github"]

    if cookies_from_browser:
        if ":" in cookies_from_browser:
            b_name, b_profile = cookies_from_browser.split(":", 1)
            opts["cookiesfrombrowser"] = (b_name.strip().lower(), b_profile.strip())
        else:
            opts["cookiesfrombrowser"] = (cookies_from_browser.strip().lower(),)

    if cookie_file:
        opts["cookiefile"] = str(cookie_file)

    return opts


def download_youtube(
    url: str,
    quality: str = "best",
    output_dir: Path = Path("indirilenler"),
    playlist_mode: str = "auto",
    cookies_from_browser: str | None = None,
    cookie_file: Path | None = None,
) -> int:
    """Verilen YouTube linkini veya çalma listesini MP4 olarak indirir.

    Args:
        url: YouTube video veya çalma listesi URL'si.
        quality: Kalite anahtarı (best, 2160p, 1440p, 1080p, 720p, 480p, 360p).
        output_dir: Kayıt klasörü.
        playlist_mode: 'auto', 'yes' (tüm liste) veya 'no' (tek video).
        cookies_from_browser: Çerez alınacak tarayıcı adı (ör. chrome, safari, firefox).
        cookie_file: Netscape formatında cookies.txt dosya yolu.

    Returns:
        Çıkış kodu (0 = başarılı, 1 = hata).
    """
    if not is_valid_youtube_url(url):
        print(f"Hata: Geçerli bir YouTube URL'si değil -> {url}", file=sys.stderr)
        return 1

    normalized_quality = quality.strip().lower()
    if normalized_quality not in QUALITY_MAP:
        valid = ", ".join(["best", "2160p", "1440p", "1080p", "720p", "480p", "360p"])
        print(f"Hata: Geçersiz kalite '{quality}'. Seçenekler: {valid}", file=sys.stderr)
        return 1

    if shutil.which("ffmpeg") is None:
        print(
            "Uyarı: 'ffmpeg' sistemde bulunamadı. Video ve ses birleştirme "
            "gerektiren yüksek kalitelerde (1080p+) sorun yaşanabilir.",
            file=sys.stderr,
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    has_video, has_list = classify_url(url)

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

    if cookie_file and not cookie_file.is_file():
        print(f"Hata: Çerez dosyası bulunamadı -> {cookie_file}", file=sys.stderr)
        return 1

    max_height = QUALITY_MAP[normalized_quality]
    progress = DownloadProgress()

    ydl_opts = build_base_ydl_opts(
        max_height=max_height,
        outtmpl=outtmpl,
        download_playlist=download_playlist,
        cookies_from_browser=cookies_from_browser,
        cookie_file=cookie_file,
    )
    ydl_opts.update(
        {
            "progress_hooks": [progress.hook],
            "quiet": True,
            "no_warnings": False,
        }
    )

    print(f"Hedef klasör : {output_dir.resolve()}")
    print(f"Seçilen kalite: {normalized_quality}")
    print(f"Mod          : {'Çalma listesi' if download_playlist else 'Tek video'}")

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if info is None:
                print("\nHata: Video/liste bilgisi alınamadı.", file=sys.stderr)
                return 1
            if "entries" in info:
                entries = list(info.get("entries") or [])
                ok_count = sum(1 for e in entries if e is not None)
                fail_count = len(entries) - ok_count
                print(
                    f"\nTamamlandı: {ok_count} video indirildi"
                    + (f", {fail_count} video indirilemedi." if fail_count else ".")
                )
            else:
                print(f"\nTamamlandı: {info.get('title', 'Video')}")
        return 0
    except yt_dlp.utils.DownloadError as exc:
        print(f"\nİndirme hatası: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nİşlem kullanıcı tarafından iptal edildi.", file=sys.stderr)
        return 130


def run_interactive() -> int:
    """Kullanıcıdan adım adım bilgi alarak etkileşimli indirme yapar."""
    print("=== YouTube MP4 İndirici ===")
    url = input("YouTube video veya çalma listesi linkini girin: ").strip()
    if not url:
        print("Link girilmedi, çıkılıyor.")
        return 1

    if not is_valid_youtube_url(url):
        print("Hata: Geçerli bir YouTube linki girin (youtube.com veya youtu.be).", file=sys.stderr)
        return 1

    has_video, has_list = classify_url(url)
    playlist_mode = "auto"
    if has_video and has_list:
        choice = input(
            "Bu link bir çalma listesinin parçası. Tüm listeyi indirmek ister misiniz? [e/H]: "
        ).strip().lower()
        playlist_mode = "yes" if choice in {"e", "evet", "y", "yes"} else "no"

    print("\nKalite seçin:")
    for idx, (_, label) in enumerate(INTERACTIVE_QUALITIES, start=1):
        print(f"  {idx}. {label}")

    raw_q = input("Seçiminiz (1-7, varsayılan 1): ").strip()
    if not raw_q:
        quality = "best"
    elif re.fullmatch(r"[1-7]", raw_q):
        quality = INTERACTIVE_QUALITIES[int(raw_q) - 1][0]
    elif raw_q.lower() in QUALITY_MAP:
        quality = raw_q.lower()
    else:
        print("Geçersiz seçim, varsayılan olarak 'best' kullanılıyor.")
        quality = "best"

    raw_out = input("Kayıt klasörü (varsayılan: indirilenler): ").strip()
    output_dir = Path(raw_out) if raw_out else Path("indirilenler")

    raw_browser = input(
        "Üyelere özel videolar / 403 hatası için tarayıcı çerezi (chrome, safari, firefox - boş bırakılabilir): "
    ).strip()
    cookies_from_browser = raw_browser or None

    print()
    return download_youtube(
        url=url,
        quality=quality,
        output_dir=output_dir,
        playlist_mode=playlist_mode,
        cookies_from_browser=cookies_from_browser,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="YouTube video veya çalma listelerini istenen kalitede MP4 olarak indirir."
    )
    parser.add_argument(
        "url",
        nargs="?",
        help="YouTube video veya çalma listesi URL'si (boş bırakılırsa etkileşimli mod açılır)",
    )
    parser.add_argument(
        "-q",
        "--quality",
        default="best",
        help="Maksimum kalite: best, 2160p (4k), 1440p (2k), 1080p, 720p, 480p, 360p (varsayılan: best)",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="indirilenler",
        help="İndirilen dosyaların kaydedileceği klasör (varsayılan: indirilenler)",
    )
    parser.add_argument(
        "--cookies-from-browser",
        metavar="TARAYICI",
        help="Üyelere özel videolar ve 403 hataları için tarayıcıdan çerez al (ör. chrome, safari, firefox)",
    )
    parser.add_argument(
        "--cookies",
        metavar="DOSYA",
        help="Netscape formatında cookies.txt dosyası kullan",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--playlist",
        action="store_true",
        help="Linkte liste varsa tüm çalma listesini indir",
    )
    group.add_argument(
        "--no-playlist",
        action="store_true",
        help="Linkte liste parametresi olsa bile sadece tek videoyu indir",
    )
    parser.add_argument(
        "--setup",
        action="store_true",
        help="Eksik sistem bileşenlerini (yt-dlp, ffmpeg, node) kontrol et ve otomatik kur",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.setup:
        ok, remaining = install_missing_dependencies()
        return 0 if ok else 1
    if not args.url:
        return run_interactive()

    playlist_mode = "auto"
    if args.playlist:
        playlist_mode = "yes"
    elif args.no_playlist:
        playlist_mode = "no"

    return download_youtube(
        url=args.url,
        quality=args.quality,
        output_dir=Path(args.output),
        playlist_mode=playlist_mode,
        cookies_from_browser=args.cookies_from_browser,
        cookie_file=Path(args.cookies) if args.cookies else None,
    )


if __name__ == "__main__":
    sys.exit(main())
