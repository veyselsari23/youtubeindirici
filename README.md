# YouTube MP4 İndirici

Verilen YouTube video linkini veya çalma listesini (playlist) seçilen kalitede `.mp4` formatında indirir.

## Gereksinimler

- Python 3.10+
- `yt-dlp` (`pip install -r requirements.txt`)
- `ffmpeg` (1080p ve üzeri video+ses akışlarını MP4 olarak birleştirmek için)

## Kullanım

### 1. Etkileşimli Mod (Argümansız)

```bash
python3 yt_indir.py
```

Program sizden sırasıyla linki, kaliteyi ve kayıt klasörünü ister.

### 2. Komut Satırı Modu

Tek video indirme (varsayılan en iyi kalite):
```bash
python3 yt_indir.py "https://www.youtube.com/watch?v=VIDEO_ID"
```

Belirli kalitede indirme (`best`, `2160p`/`4k`, `1440p`/`2k`, `1080p`, `720p`, `480p`, `360p`):
```bash
python3 yt_indir.py "https://www.youtube.com/watch?v=VIDEO_ID" -q 1080p -o ./videolar
```

Çalma listesi indirme:
```bash
python3 yt_indir.py "https://www.youtube.com/playlist?list=LIST_ID" -q 720p
```

Video linki içinde `list=` parametresi varken sadece tek videoyu indirme:
```bash
python3 yt_indir.py "https://www.youtube.com/watch?v=VIDEO_ID&list=LIST_ID" --no-playlist -q 1080p
```

Üyelere özel videolar veya `HTTP Error 403: Forbidden` hataları için tarayıcı çerezlerini kullanma:
```bash
python3 yt_indir.py "https://www.youtube.com/playlist?list=LIST_ID" --cookies-from-browser chrome -q 1080p
```
(`chrome`, `safari`, `firefox`, `brave`, `edge` veya `--cookies cookies.txt` kullanabilirsiniz.)

### 3. Görsel Arayüz (GUI)

Masaüstü penceresi üzerinden link yapıştırıp kalite, klasör ve tarayıcı çerezi seçerek indirmek için:

```bash
python3 yt_gui.py
```

### 4. Eksik Bileşenleri Otomatik Kontrol ve Kurulum

Eksik araçları (`yt-dlp`, `ffmpeg`, `node`) kontrol edip otomatik kurmak için:

```bash
python3 yt_indir.py --setup
```

Görsel arayüz (`yt_gui.py`) de açılışta eksikleri kontrol eder ve **Bileşenleri Kontrol Et / Kur** ile **Eklenti Rehberi** butonlarını sunar.
