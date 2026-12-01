# Galeri Object Storage (MinIO + Flask + SQLite)

Aplikasi web galeri foto sederhana berbasis **MinIO** (S3-compatible Object Storage), **Flask**, dan **SQLite**. Setiap file gambar disimpan di bucket MinIO beserta *user metadata* (`x-amz-meta-*`), sementara indeks metadata dan pencarian cepat dikelola di SQLite. Antarmuka mendukung format JPG, PNG, WEBP, serta konversi otomatis HEIC/HEIF (iPhone) ke JPEG dengan mempertahankan metadata EXIF.

---

## Struktur Proyek

```text
./
├── docker-compose.yml    # Konfigurasi container MinIO (API 9000, Console 9001)
├── .env.example          # Contoh konfigurasi environment
├── .env                  # Konfigurasi aktif (tidak masuk git)
├── .gitignore
├── requirements.txt      # Dependensi Python (versi terpin)
├── config.py             # Pembacaan variabel konfigurasi .env
├── storage.py            # Klien S3 boto3 dan operasi objek/metadata MinIO
├── database.py           # Skema dan query terparameterisasi SQLite
├── app.py                # Route Flask, validasi gambar/EXIF, sinkronisasi storage-DB
├── templates/            # Template Jinja2 (base, index, upload, detail, edit)
├── static/
│   ├── css/input.css     # Sumber tema & komponen Tailwind CSS v4
│   ├── css/output.css    # Hasil kompilasi CSS (siap pakai tanpa bin/)
│   └── js/               # Alpine.js & Lucide Icons lokal (tanpa internet)
└── README.md
```

---

## Panduan Instalasi & Menjalankan dari Nol (macOS Apple Silicon)

### 1. Prasyarat
Pastikan dua perangkat berikut sudah terpasang dan berjalan di macOS:
- **Docker Desktop** dalam keadaan menyala (`docker info` dan `docker compose version` berjalan normal).
- **Python 3.12** (misalnya lewat Homebrew: `brew install python@3.12`, cek dengan `python3.12 --version`).
- Pastikan port `9000`, `9001`, dan `5001` sedang kosong.

### 2. Salin File Konfigurasi `.env`
Salin contoh konfigurasi menjadi `.env`:

```bash
cp .env.example .env
```

Sesuaikan nilai `FLASK_SECRET_KEY`, `MINIO_ROOT_USER`, atau `MINIO_ROOT_PASSWORD` di dalam `.env` bila diperlukan.

### 3. Jalankan Object Storage MinIO
Nyalakan layanan MinIO menggunakan Docker Compose:

```bash
docker compose up -d
```

Periksa status container dan pastikan statusnya **`healthy`**:

```bash
docker compose ps
```

*(Catatan: pada eksekusi pertama, Docker Compose akan membangun image rilis resmi `minio/minio:RELEASE.2025-04-22T22-12-26Z` dari biner rilis GitHub MinIO yang diverifikasi SHA-256).*

### 4. Buka MinIO Web Console
1. Buka browser ke `http://localhost:9001`.
2. Login memakai nilai `MINIO_ROOT_USER` dan `MINIO_ROOT_PASSWORD` yang tertulis di file `.env` Anda.

### 5. Buat Virtual Environment Python & Pasang Dependensi
Gunakan `python3.12` untuk membuat virtual environment dan memasang seluruh paket:

```bash
python3.12 -m venv venv
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 6. Unduh Tailwind CLI & Kompilasi CSS (Opsional)
File `static/css/output.css` sudah disertakan sehingga aplikasi langsung berjalan tanpa langkah ini. Bila Anda mengubah tampilan atau `static/css/input.css`, unduh Tailwind Standalone CLI untuk macOS arm64 dan kompilasi ulang:

```bash
mkdir -p bin
curl -sL -o bin/tailwindcss https://github.com/tailwindlabs/tailwindcss/releases/latest/download/tailwindcss-macos-arm64
chmod +x bin/tailwindcss
./bin/tailwindcss -i static/css/input.css -o static/css/output.css --minify
```

### 7. Jalankan Aplikasi Flask
Pastikan virtual environment aktif dan MinIO sudah berjalan, lalu jalankan:

```bash
source venv/bin/activate
python app.py
```

Saat dijalankan pertama kali, aplikasi otomatis menginisialisasi `gallery.db` dan membuat bucket `photos` di MinIO. Buka aplikasi di:

- **Galeri Foto:** `http://localhost:5001`
- **Cek Kesehatan Layanan:** `http://localhost:5001/health`

---

## 8. Cara Menguji Fitur

1. **Upload Foto:**
   - Klik menu **Upload** (`http://localhost:5001/upload`).
   - Pilih atau seret file gambar (`JPG`, `PNG`, `WEBP`, atau `HEIC`). File `HEIC` otomatis dikonversi ke `JPEG` kualitas 90 dengan mempertahankan EXIF.
   - Isi **Judul**, **Deskripsi**, **Tag** (pisahkan dengan koma), dan **Kategori**, lalu klik **Upload**.
2. **Cek Bucket & Metadata Objek di MinIO Console:**
   - Buka `http://localhost:9001` → menu **Object Browser** → klik bucket **`photos`**.
   - Masuk ke folder tahun/bulan (`photos/YYYY/MM/`) dan klik objek gambar yang baru diupload untuk melihat informasi objek beserta header metadata `x-amz-meta-title`, `x-amz-meta-tags`, `x-amz-meta-category`, `x-amz-meta-original-filename`, dan `x-amz-meta-uploaded-at`.
   - Metadata yang sama juga ditampilkan langsung dari panggilan `head_object` pada halaman **Detail Foto** di aplikasi.
3. **Pencarian Berdasarkan Metadata:**
   - Di halaman **Galeri** (`http://localhost:5001`), gunakan kolom kata kunci (mencari judul, deskripsi, tag, dan nama file asli), filter **Kategori**, serta rentang tanggal **Dari** dan **Sampai**.
4. **Edit Metadata:**
   - Buka detail salah satu foto → klik **Edit metadata**.
   - Ubah judul, deskripsi, tag, atau kategori → klik **Simpan perubahan**.
   - Perubahan tersimpan di SQLite (`updated_at` terisi) sekaligus memperbarui metadata objek di MinIO (`copy_object` dengan `MetadataDirective='REPLACE'`) tanpa mengubah isi biner maupun `ETag` gambar.
5. **Hapus Foto:**
   - Pada halaman detail foto, klik **Hapus foto** dan konfirmasi pada dialog. Objek gambar di bucket MinIO dan baris metadata di SQLite keduanya terhapus.

---

## 9. Menjalankan Kembali di Hari Lain & Cara Mematikan

### Menjalankan kembali
```bash
docker compose up -d
source venv/bin/activate
python app.py
```

### Mematikan aplikasi dan container MinIO
1. Tekan `Ctrl + C` pada terminal yang menjalankan `python app.py`.
2. Hentikan container MinIO proyek ini tanpa menyentuh data yang sudah tersimpan di `./minio-data`:
   ```bash
   docker compose down
   ```
