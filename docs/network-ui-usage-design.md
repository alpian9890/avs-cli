# Desain koneksi, tampilan request, usage, dan user-agent

Status: spesifikasi MVP dengan implementasi source awal dan pengujian offline tersedia. Pengujian executable onefile menunggu GitHub Actions; tidak ada build lokal. Dokumen ini melengkapi [arsitektur utama](mvp-architecture.md), [checkpoint](mvp-checkpoints.md), dan [contoh konfigurasi](config.example.toml).

## Keputusan utama

MVP memiliki tujuh command: `install`, `uninstall`, `login`, `status`, `env`, `usage`, dan `useragent`. `env` memeriksa status credential lokal dengan mask tetap tanpa membuat client HTTP; `login` hanya memunculkan prompt credential yang belum tersedia. Transport menggunakan HTTP/1.1 persisten berbasis standard library. Semua request server melewati satu jalur client, menghasilkan event terukur, dan memakai satu presenter terminal milik CLI. Konfigurasi nonrahasia disimpan pada `$HOME/.aviso/config.toml`; kredensial dan state sesi tetap memiliki file terpisah.

Desain mengikuti perilaku yang diperiksa pada `/root/seofast-referer/src/seofast/`: DNS IPv4-first dengan cache 300 detik, pool koneksi `http.client`, TLS context bersama, gzip/deflate, spinner 100 ms, ambang warna 2/5 detik, dan laporan penggunaan harian WIB dengan retensi 30 hari. Reuse koneksi AVS diuji dengan server loopback; pemilihan family dan SNI diuji lewat mock terkontrol. Belum ada benchmark executable atau pengujian live kode AVS baru terhadap AVISO.

## Koneksi dan penggunaan ulang

1. Cari koneksi idle untuk origin HTTPS dan konteks sesi yang sama. Gunakan kembali koneksi bila masih layak; default hanya satu koneksi idle per origin pada MVP berurutan.
2. Bila perlu membuka koneksi, resolver mencari alamat IPv4 terlebih dahulu. Coba kandidat IPv4 yang tersedia dalam anggaran connect, kemudian IPv6 bila fallback diaktifkan. Tidak melakukan monkey-patch resolver global.
3. Simpan hasil DNS dalam memori selama 300 detik. Kegagalan koneksi membuang kandidat gagal dan menyegarkan resolusi bila diperlukan. Cache tidak ditulis ke disk dan tidak mematok IP CDN secara permanen.
4. Pakai hostname `aviso.bz` untuk Host, SNI, dan verifikasi sertifikat, meskipun socket terhubung ke alamat IP numerik. TLS context dipakai bersama dalam proses, verifikasi TLS tetap aktif, dan protokol yang digunakan HTTP/1.1. `TCP_NODELAY` diaktifkan bila didukung.
5. Baca respons sampai selesai sebelum koneksi dikembalikan ke pool. Body terpotong, timeout, pembatalan, limit respons terlampaui, atau `Connection: close` menyebabkan koneksi dibuang. Usia idle diperiksa sebelum reuse; default maksimum idle 30 detik.
6. Advertise `gzip, deflate` dan lakukan dekompresi dengan batas ukuran. Hitung body terkompresi untuk statistik trafik. Reuse koneksi berlaku di dalam satu proses CLI, termasuk rangkaian login; proses CLI berikutnya dapat menggunakan ulang cookie, tetapi membuka koneksinya sendiri.

Header keep-alive disertai penggunaan ulang socket yang nyata. Tidak ada ping/poll tambahan untuk menilai kualitas koneksi. Request pertama masih memerlukan DNS/TCP/TLS bila belum ada koneksi; kecepatan aktual perlu diukur pada jaringan target.

Default connect timeout 5 detik dan read timeout 15 detik. Keduanya timeout operasi socket, bukan janji batas total request; resolusi DNS mengikuti perilaku resolver OS dan harus diuji pada target. Pilihan alamat berbagi anggaran connect agar banyak kandidat tidak memperpanjangnya tanpa batas.

GET yang aman memiliki satu retry untuk seluruh operasi, di luar hop redirect yang dibatasi tersendiri. Pemulihan socket stale memakai anggaran retry yang sama. Backoff awal 0,5 detik. POST login/kode verifikasi tidak dikirim ulang otomatis setelah hasil pengiriman tidak pasti. Redirect tetap dibatasi origin HTTPS dan maksimal lima hop; POST tidak otomatis diulang ke tujuan redirect. Ketentuan autentikasi yang sudah ditetapkan tetap berlaku.

## Event request dan pemisahan modul

```mermaid
flowchart LR
    S[Service] --> C[Client: cookie, redirect, kompresi]
    C --> T[Transport: DNS, TLS, pool]
    C --> E[Event request dan metrik numerik]
    E --> P[Presenter satu baris di stderr]
    E --> U[Usage tracker dalam memori]
    U --> D[Store harian lokal]
```

`client.py` menerbitkan event mulai/selesai untuk setiap attempt dan hasil satu operasi request. Observer menerima label aman, method, status, elapsed, IP family, status reuse, dan angka byte. Request body, header cookie/auth, query URL, email, password, kode verifikasi, dan token tidak masuk event tampilan atau usage.

Transport dan service tidak mencetak spinner atau mengimpor modul terminal. CLI memasang observer/presenter saat menyusun dependency. Timer memakai clock monotonic. Durasi request mencakup koneksi dan pembacaan body; durasi operasi juga mencakup retry/backoff. Waktu menunggu pengguna mengisi email/password/OTP tidak dihitung sebagai waktu jaringan.

## Satu baris untuk seluruh proses request

Contoh berikut adalah bentuk tampilan dengan angka ilustratif, bukan hasil benchmark:

```text
⠹ GET /settings ... 0.8s | IPv4 | keep-alive reused
```

Saat request itu selesai, baris yang sama diganti menjadi:

```text
✓ GET /settings 0.8s | ↓ IN 8.20 KiB | ↑ OUT 0.65 KiB | HTTP 200
```

Request berikutnya mengganti baris yang sama lagi. Tidak ada newline untuk setiap frame, retry, redirect, atau request selesai dalam mode TTY normal. Ringkasan tiap request terlihat sampai aktivitas berikutnya; tidak ada jeda buatan yang memperlambat proses hanya untuk menahan tampilan.

Saat command akan menulis hasil akun atau menampilkan prompt, presenter menghentikan animasi dan membersihkan baris sementara. Sesudah hasil command, tampilkan satu footer agregat:

```text
[net] 3 req | ↓ IN 24.60 KiB | ↑ OUT 1.95 KiB | total 26.55 KiB | 1.4s
```

Angka `req` pada footer menghitung attempt HTTP, termasuk hop redirect dan retry. Total waktu pada footer merupakan penjumlahan waktu attempt jaringan; untuk MVP berurutan ini mudah dibandingkan antarpemanggilan. Waktu tersebut tidak memasukkan prompt atau penulisan laporan lokal.

Implementasi presenter memiliki satu pemilik baris dan lock output, repaint sekitar 10 kali/detik, penghapusan sisa karakter, serta pemotongan label sesuai lebar terminal agar tidak membungkus. Label cukup method dan path publik yang sudah disaring; query dibuang. Gunakan karakter ASCII jika terminal tidak mendukung Unicode. Ctrl+C/error menghentikan thread spinner dan memulihkan baris/warna melalui cleanup.

Mode tampilan:

| Kondisi | Perilaku |
| --- | --- |
| TTY normal | Spinner dan elapsed pada satu baris bersama, selesai diganti IN/OUT, lalu satu footer per command. |
| `NO_COLOR` atau `--color never` | Animasi dapat tetap berjalan pada TTY yang mendukungnya; tanpa escape warna. |
| `TERM=dumb` atau non-TTY | Tanpa animasi/cursor-control; satu ringkasan akhir command jika ada request. |
| `--no-spinner` | Tanpa animasi; ringkasan akhir tetap dapat ditampilkan. |
| `--quiet` | Tanpa spinner dan footer; pencatatan usage tetap berjalan. |
| `--json` | stdout hanya satu dokumen JSON; tanpa spinner/footer manusia. Metadata jaringan tersedia sebagai objek `network` pada command yang melakukan request. |
| `usage`, bare `useragent`, UA custom, atau tindakan lokal tanpa request | Tanpa spinner jaringan dan tanpa footer nol byte. |
| Pemeriksaan Chrome Stable saat instalasi/login baru atau `useragent --latest/reset` | Client Google terpisah; spinner dan IN/OUT dicatat pada command pemanggil. |

Hasil command berada pada stdout; progress dan footer manusia pada stderr. Error atau warning lokal tetap bisa muncul pada stderr dalam mode JSON, tanpa mencampuri dokumen JSON stdout.

## Warna indikator

| Kondisi attempt | Warna |
| --- | --- |
| Elapsed < 2,0 detik, attempt pertama | Hijau |
| 2,0 ≤ elapsed < 5,0 detik, attempt pertama | Kuning |
| Elapsed ≥ 5,0 detik atau sedang retry | Merah |
| Gangguan transport/timeout | Merah, dengan indikator gagal |

Warna menunjukkan durasi dan kondisi request yang diamati. HTTP status ditampilkan terpisah: respons autentikasi HTTP 401 yang cepat tetap memiliki elapsed cepat, dengan status error yang jelas. Ambang waktu menjadi konfigurasi dan harus memenuhi `0 < good_max_seconds < medium_max_seconds`. Semua indikator tetap memiliki teks/simbol sehingga dapat dipahami tanpa warna.

## Definisi IN/OUT

Satuan penyimpanan adalah byte integer. Tampilan memakai B, KiB, MiB, dan GiB dengan basis 1024.

- **IN / received:** body respons yang benar-benar dibaca sebelum dekompresi, ditambah estimasi status line dan header respons.
- **OUT / sent:** body request yang terkirim ditambah estimasi request line dan semua header efektif, termasuk header otomatis yang relevan. Penghitung hanya menyimpan panjangnya.
- **TOTAL:** IN + OUT; nilai agregat dapat diturunkan dari dua counter tersebut.
- Setiap attempt/hop dihitung satu kali. Ringkasan operasi dan footer tidak direkam lagi sebagai trafik tambahan.
- Request gagal setelah sebagian transfer tetap menyumbang byte yang diketahui. Pengiriman parsial yang tidak dapat diukur tepat ditandai `partial_measurements`; tidak menambah konstanta byte fiktif. DNS/TLS gagal sebelum pengiriman HTTP menghasilkan nol byte HTTP.

Nama metode pengukuran pada data/JSON: `http_estimate_v1`. Pengukuran ini mencakup trafik HTTP aplikasi AVS dengan body terkompresi. Overhead DNS, TCP/IP, TLS record/handshake, retransmisi, serta trafik aplikasi lain berada di luar counter. Help laporan menjelaskan basis tersebut; angka tidak diberi label sebagai kuota tagihan operator.

## Penyimpanan usage harian

Default hari adalah WIB, `Asia/Jakarta`, mengikuti referensi. Tanggal dihitung menurut timezone laporan, bukan asumsi timezone shell. Setiap attempt dimasukkan ke hari ketika attempt selesai/gagal; attempt yang melintasi tengah malam masuk ke tanggal selesai tersebut.

```text
$HOME/.aviso/usage/                         0700
├── .usage.lock                            0600
└── Asia/Jakarta/                           0700 pada setiap direktori
    └── YYYY-MM-DD.json                     0600
```

Timezone menjadi namespace agar perubahan zona laporan tidak mencampur bucket lama dan baru. Nama zona divalidasi sebagai identifier zona yang didukung, tanpa traversal/symlink keluar dari direktori usage. UTC didukung; Asia/Jakarta memiliki fallback UTC+7 bila data zona OS tidak tersedia. Zona lain yang tidak tersedia menghasilkan error konfigurasi yang jelas.

Record harian berisi `schema_version`, `date`, `timezone`, `measurement`, jumlah `requests`, `bytes_received`, `bytes_sent`, `total_elapsed_ms`, jumlah retry, redirect, error transport/HTTP, partial measurement, `updated_at`, serta `by_command`. Nama command hanya nama tetap seperti `login` atau `status`, tanpa argumen atau identitas akun. Angka hanya mencakup aktivitas AVS yang melewati client terpusat pada akun lokal ini.

Counter diakumulasi dalam memori; tidak ada penulisan disk pada setiap frame spinner atau chunk body. Flush delta setelah operasi request selesai, sebelum prompt panjang, dan pada cleanup command. Delta dibucket menurut tanggal event asalnya, sehingga flush sesudah tengah malam tidak memindahkan trafik kemarin ke hari ini. Lock lintas proses dan rename atomik melindungi read-modify-write. Cursor delta maju setelah commit diketahui berhasil; gunakan identitas batch/writer untuk mengenali commit yang sudah diterapkan saat flush diulang.

Jika penyimpanan gagal, jangan mengganti data lama dengan nol atau mengulang request server. Pertahankan delta pending dalam proses dan laporkan satu warning bahwa statistik belum tersimpan lengkap. File rusak dipertahankan untuk diagnosis; writer menolak menimpanya dengan record kosong. Crash/SIGKILL sebelum flush dapat kehilangan delta yang belum committed; laporan merupakan statistik aplikasi dengan batas ketahanan tersebut.

Retensi default 30 hari per namespace. Pembersihan berjalan bersama jalur penulisan dan hanya menyentuh record harian AVS yang tervalidasi. Pembacaan `avs usage` tetap lokal dan read-only. Backup `.aviso` mencakup konfigurasi dan riwayat usage; `uninstall --keep-data` juga mempertahankannya.

## Command `avs usage`

```text
avs usage
avs usage --date YYYY-MM-DD
avs usage --days 7
avs usage --json
```

Bare command menampilkan hari ini saja: tanggal, timezone, jumlah request, IN, OUT, TOTAL, dan rincian per command bila ada. Tidak menghubungi AVISO dan tidak memerlukan login. `--date` memilih satu tanggal, `--days` memilih rentang kalender terakhir, dan keduanya saling eksklusif. File hari ini belum ada berarti nol penggunaan; file ada tetapi rusak berarti error, bukan nol.

Output juga menyebut basis estimasi HTTP dan lokasi penyimpanan. `--json` mempertahankan angka byte mentah serta timezone, rentang tanggal, dan `measurement` untuk pemrosesan skrip. Riwayat diambil dari namespace timezone konfigurasi aktif.

## Command `avs useragent`

```text
avs useragent
avs useragent --latest
avs useragent set "<user-agent>"
avs useragent reset
avs useragent --json
```

Bare command menampilkan nilai efektif, sumbernya, lokasi konfigurasi, dan kecocokannya dengan sesi yang ada, tanpa request. `set` menyimpan UA custom pada `[http].user_agent`. `--latest` atau `reset` menghapus override file, memeriksa Google VersionHistory, dan memperbarui profil default. Tidak ada login AVISO otomatis. Environment/flag dengan prioritas lebih tinggi tetap dihormati.

Profil default tetap `Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/<version> Mobile Safari/537.36`. Hanya versi Chrome yang diganti dari endpoint Google VersionHistory `android/stable`, dengan pengurutan numerik `version desc` dan satu hasil. Tidak menggunakan versi desktop/Chrome for Testing sebagai versi Android. Cache di `browser-version.json` berlaku 24 jam; instalasi binary atau login baru memperbaruinya bila diperlukan. Cache terakhir dan snapshot bawaan menjadi fallback offline dengan label sumber yang jelas. Bare `useragent`, `status`, dan `login --verify` tidak memicu pembaruan, sehingga versi tidak berubah pada setiap request sesi.

Konfigurasi baru menggunakan `user_agent = "auto"`; UA eksplisit tetap menjadi override manual, termasuk nilai generik dari konfigurasi lama sampai pengguna menjalankan `reset`. Metadata diambil melalui client HTTPS dengan cookie jar kosong yang terpisah dari AVISO, timeout singkat, serta tanpa replay kredensial. Request metadata ikut progress dan usage. Validasi UA custom menerima ASCII printable yang tidak kosong, maksimum 1.024 byte, dan menolak CR/LF serta karakter kontrol. Tidak ada pengacakan profil atau suffix tambahan.

Nilai efektif dipakai konsisten pada semua request dan field `userAgent` dalam descriptor login. Konfigurasi menjadi sumber pengaturan; metadata sesi hanya menyimpan snapshot `auth_user_agent` saat sesi berhasil dibuat. Identifier client lokal tidak dirotasi otomatis ketika string UA berubah.

Perubahan efektif UA mulai berlaku pada pemanggilan command berikutnya. Bila berbeda dari snapshot sesi aktif, simpan cookie lama tetapi tandai perlu login ulang; command akun tidak mengirim cookie tersebut memakai UA baru sampai login baru berhasil. Pending 2FA juga harus cocok dengan UA asalnya; `login --verify` menolak mismatch dan memberi petunjuk untuk memulihkan UA atau memulai login baru. Ini mencegah perubahan header diam-diam di tengah sesi. Override UA sementara tunduk pada pemeriksaan yang sama.

Jika `AVISO_USER_AGENT` atau flag CLI masih mengoverride nilai file, command menjelaskan bahwa nilai tersimpan dan nilai efektif berbeda. `set` dan `reset` tidak menghapus environment pengguna.

## Kontrak `config.toml`

Lihat [contoh TOML lengkap](config.example.toml). Tiga kelompok konfigurasi: `[http]`, `[ui]`, dan `[usage]`, dengan `schema_version` di tingkat atas. Semua nilai contoh adalah nilai desain awal yang akan diuji saat implementasi; file itu bukan konfigurasi akun live.

Prioritas nonrahasia: flag CLI yang didukung → OS environment yang didukung → `config.toml` → default binary. Pemetaan environment MVP yang diperlukan adalah `AVISO_USER_AGENT`; kredensial tetap memakai jalur `AVISO_EMAIL`/`AVISO_PASSWORD` terpisah dari TOML. Opsi tampilan CLI seperti `--quiet`, `--no-spinner`, dan `--color` hanya berlaku pada proses tersebut. Tidak semua key otomatis menjadi nama environment/flag.

`avs install` membuat template bila file belum ada dan mempertahankan file yang sudah ada. Jika binary dijalankan sebelum instalasi, tindakan pertama yang menulis konfigurasi/state dapat menginisialisasi direktori dan template. Command pembacaan lokal menggunakan default bila file belum ada tanpa perlu membuat file.

Pembaca menggunakan `tomllib` dengan baseline Python 3.12+ untuk AVS. Modul tersebut hanya membaca TOML. Untuk MVP berskema tetap, penulis menghasilkan TOML kanonik untuk tipe/key yang didukung, membaca ulang hasilnya, dan memeriksa kesamaan nilai sebelum atomic replace. Seluruh nilai pengaturan lain yang sudah diparse dipertahankan; komentar/formatting dapat ditulis ulang mengikuti template. Tidak memakai regex penggantian key bebas atau mengklaim `tomllib` memiliki fungsi dump. Key/schema yang belum didukung atau file invalid ditolak sebelum penulisan agar tidak dibuang diam-diam.

File `config.toml` dibuat dengan izin `0600` di direktori `0700`, memakai lock dan penulisan atomik yang sama prinsipnya dengan store lain. Settings dibaca sebagai snapshot pada awal command. Kredensial, cookie, dan OTP tidak diterima sebagai key TOML. Batas angka/enum divalidasi: timeout positif, retry GET terbatas, interval spinner masuk akal, retensi positif, `color` salah satu `auto/always/never`, dan ambang warna berurutan. Tidak ada opsi menonaktifkan verifikasi TLS di template MVP.

## Kriteria verifikasi implementasi

- Dua GET berurutan benar-benar memakai satu koneksi yang layak; respons tidak lengkap dan socket stale ditangani sesuai kebijakan method/retry.
- Prioritas IPv4/fallback IPv6, cache expiry, Host/SNI, timeout, dan close koneksi diuji dengan server/transport terkontrol tanpa akun asli.
- Semua request, retry, redirect, dan kegagalan menerbitkan event; satu baris tetap dipakai, prompt tidak bercampur animasi, dan stdout JSON bersih.
- Perhitungan body gzip versus hasil decode, IN/OUT, partial transfer, dan agregasi per-command/hari konsisten tanpa penghitungan ganda.
- Dua proses yang memperbarui statistik tidak kehilangan delta; flush ulang, pergantian tanggal WIB, file korup, dan disk tidak dapat ditulis teruji.
- `useragent set`, prioritas environment, persistensi TOML, nilai mengandung kutip/backslash, dan mismatch UA sesi tidak menghapus data lain. Bare command tetap lokal; `--latest/reset` memakai metadata Android Stable tervalidasi, cache/fallback, dan client terpisah.

Rujukan source: `client.py` (`resolve_host_cached`, `_acquire_conn`, `_send_single_hop`, estimator byte), `utils/progress.py`, `usage_store.py`, `cli/usage.py`, dan footer `cli/main.py` pada project referensi. Dokumentasi API Python diperiksa melalui Context7 setelah resolusi `/python/cpython`, ditambah [HTTP client](https://docs.python.org/3/library/http.client.html), [socket](https://docs.python.org/3/library/socket.html), dan [TOML standard library](https://docs.python.org/3/library/tomllib.html).

Metadata Chrome mengadaptasi helper `fetch_latest_browser_versions` pada `services/dev_profile.py` referensi, dengan profil Pixel tetap dan fallback cache Android. Kontrak endpoint/pengurutan diperiksa melalui Context7 `/websites/developer_chrome` dan [referensi VersionHistory resmi](https://developer.chrome.com/docs/web-platform/versionhistory/reference). Snapshot fallback saat revisi: Android Stable `160.0.8195.60`, diverifikasi pada 2 Januari 2027; nilai tersebut tidak diklaim sebagai versi terbaru saat jaringan tidak tersedia.
