# Rancangan MVP avs-cli

Status: implementasi source MVP tersedia, dengan pengujian offline. Kompilasi dan smoke test executable hanya dijalankan pada GitHub Actions; [build awal kedua arsitektur telah lulus](https://github.com/alpian9890/avs-cli/actions/runs/53246932579). Temuan layanan ada di [analisis HTTP](aviso-http-analysis.md), spesifikasi jaringan ada di [desain tambahan](network-ui-usage-design.md), dan status validasi ada di [checkpoint](mvp-checkpoints.md).

## Keputusan teknologi yang direkomendasikan

Implementasi memakai Python 3.12+ dan standard library, dengan distribusi Nuitka onefile melalui GitHub Actions. Baseline tersebut menyediakan pembaca TOML. Pola project referensi `/root/seofast-referer` diadaptasi untuk pemisahan CLI/service, transport, parser, dan data home pengguna. Builder AVS menggunakan jalur Python 3.12, dependency build berversi tetap pada `requirements-build.txt`, dan Actions yang dipin ke commit. Aturan lokal untuk coding/pengujian source saja tercantum di `AGENTS.md`; build VPS/QEMU/lokal tidak digunakan oleh AVS.

| Aspek | Python + Nuitka | TypeScript + Node.js SEA |
| --- | --- | --- |
| Distribusi satu file per target | Didukung oleh mode onefile. | Didukung melalui Single Executable Applications setelah kode disiapkan untuk SEA. |
| Hubungan dengan project referensi | Pola CLI, penyimpanan, serta build dapat diadaptasi secara selektif. | Perlu implementasi ulang dan pipeline bundling/SEA baru. |
| HTTP dan parser status kecil | Dapat memakai standard library. | Dapat dibuat juga; pilihan transport, cookie jar, dan bundling perlu ditetapkan. |
| Build dua arsitektur | Hanya GitHub Actions: runner native `ubuntu-24.04` dan `ubuntu-24.04-arm`. | Dua target executable; dokumentasi SEA membatasi cache/snapshot saat build lintas platform. |
| Ringan dalam praktik | Harus diukur pada binary hasil build. | Harus diukur pada binary hasil build. |

Rekomendasi Python didasarkan pada kesesuaian alur kerja dan pengurangan pekerjaan porting. Belum ada benchmark yang membuktikan salah satu pilihan lebih kecil atau lebih hemat RAM untuk aplikasi ini.

Target rilis berupa dua artefak:

```text
avs-linux-amd64
avs-linux-arm64
```

Setelah instalasi, nama executable menjadi `avs`. Pengguna target tidak perlu memasang Python secara terpisah. Onefile tetap memiliki persyaratan ABI/sistem dan proses ekstraksi runtime; baseline distro, sertifikat TLS, serta lingkungan temp harus diuji. Dukungan awal ditujukan ke Linux glibc; Alpine/musl dan Android/Termux memerlukan validasi atau target tersendiri.

Rujukan: [Nuitka: mode distribusi dan arsitektur](https://nuitka.net/user-documentation/user-manual.html), [Nuitka: portabilitas Linux dan lokasi executable onefile](https://nuitka.net/user-documentation/common-issue-solutions.html), serta [Node.js SEA v24.22.2](https://github.com/nodejs/node/blob/v24.22.2/doc/api/single-executable-applications.md). Dokumentasi Node.js diambil melalui Context7 setelah resolusi library `/nodejs/node`.

## Batas MVP

Delapan command: `avs install`, `avs uninstall`, `avs login`, `avs status`, `avs start`, `avs env`, `avs usage`, dan `avs useragent`. Runner `start` mendukung surfing dan YouTube views berdasarkan probe terkontrol. Setiap request menggunakan progress satu baris dan pengukuran IN/OUT. Konfigurasi nonrahasia berada di `$HOME/.aviso/config.toml`. Struktur runner, batas protokol, dan journal ada pada [rancangan runner](task-runner-plan.md).

## Pembagian tanggung jawab

```mermaid
flowchart TD
    CLI[CLI: delapan command, prompt, output] --> SVC[Services: akun, instalasi, usage, useragent, tasks]
    SVC --> HTTP[HTTP client + cookie jar + transport persisten]
    SVC --> PARSE[Parser auth dan akun]
    SVC --> STORE[Stores: credentials, session, metadata]
    HTTP --> AVISO[aviso.bz melalui HTTPS]
    HTTP --> EVENTS[Event request dan metrik numerik]
    EVENTS --> UI[Presenter satu baris di stderr]
    EVENTS --> USAGE[Tracker dan store usage harian]
    STORE --> HOME[Direktori akun pengguna]
    USAGE --> HOME
```

CLI mengurus input/output dan memasang observer request. Service mengatur alur dan mengembalikan model hasil atau error terstruktur. Client mengurus cookie, redirect, dan kompresi; transport mengurus DNS IPv4-first, TLS, pool koneksi HTTP/1.1, dan timeout. Parser mengubah respons menjadi model tanpa melakukan request. Store mengurus persistensi tanpa prompt. Event numerik dipakai bersama oleh presenter dan tracker usage; modul jaringan tidak mencetak ke terminal. Instalasi, backup, laporan usage, dan pengaturan user-agent tidak memerlukan koneksi AVISO.

Gunakan `argparse`, `getpass`, `http.client`, `socket`, `ssl`, `http.cookiejar`, `html.parser`, `decimal`, `tomllib`, dan fasilitas filesystem standard library bila cukup. `urllib` tetap dapat dipakai untuk URL/form serta adapter cookie, sementara request jaringan memakai koneksi persisten yang benar-benar direuse. Ambil secara selektif pola transport/progress/usage referensi; runner, proxy, dan fitur lain mengikuti kebutuhan tahap berikutnya.

Struktur implementasi awal (file `__init__.py` subpackage diringkas):

```text
avs-cli/
├── AGENTS.md
├── pyproject.toml
├── README.md
├── .gitignore
├── requirements-build.txt
├── .github/workflows/
│   ├── ci.yml
│   └── build.yml
├── docs/
│   ├── aviso-http-analysis.md
│   ├── mvp-architecture.md
│   ├── mvp-checkpoints.md
│   ├── network-ui-usage-design.md
│   └── config.example.toml
├── src/aviso/
│   ├── __init__.py
│   ├── __main__.py
│   ├── config.py
│   ├── browser.py
│   ├── paths.py
│   ├── errors.py
│   ├── client.py
│   ├── transport.py
│   ├── telemetry.py
│   ├── cli/
│   │   └── main.py
│   ├── services/
│   │   ├── auth.py
│   │   ├── account.py
│   │   ├── installation.py
│   │   └── useragent.py
│   ├── parsers/
│   │   ├── auth.py
│   │   └── account.py
│   ├── stores/
│   │   ├── credentials.py
│   │   ├── session.py
│   │   └── usage.py
│   ├── ui/
│   │   └── progress.py
│   └── utils/
│       └── files.py
├── tests/
│   ├── helpers.py  # Respons sintetis, tanpa snapshot akun asli
│   ├── test_auth.py
│   ├── test_client.py
│   ├── test_config_session.py
│   ├── test_cli_progress_build.py
│   ├── test_usage.py
│   ├── test_useragent.py
│   └── test_installation.py
└── scripts/
    ├── smoke_binary.py
    └── build/
        ├── entrypoint.py
        └── build_linux.py
```

Package internal `aviso`, executable publik `avs`. Origin layanan tetap di client dan path autentikasi berada dalam service/parser autentikasi; tidak menjadi URL bebas pada konfigurasi. Model akun menyimpan ID, nickname, rank, saldo Decimal, mata uang, email beserta sumbernya, serta waktu verifikasi. Nilai yang belum diketahui tidak diubah menjadi angka nol atau data contoh. Penggabungan handler CLI lokal dan helper backup pada tahap MVP menjaga jumlah modul sesuai implementasi yang tersedia.

## Direktori dan kredensial

```text
$HOME/.aviso/              0700
├── config.toml           0600, konfigurasi HTTP, tampilan, dan usage
├── env                   0600, email dan password bila dipilih untuk disimpan
├── cookies.txt           0600, cookie jar sesi aktif
├── account.json          0600, ID terverifikasi + email/provenance + snapshot auth_user_agent
├── client.json           0600, identifier lokal dan descriptor client konsisten
├── browser-version.json  0600, cache versi Chrome Android Stable dari Google
├── install.json          0600, metadata pemasangan lokal
├── pending-cookies.txt   0600, hanya saat verifikasi belum selesai
├── pending-login.json    0600, metadata pending tanpa password/kode verifikasi
├── usage/                0700, statistik per timezone dan tanggal
│   ├── .usage.lock       0600
│   └── Asia/Jakarta/     0700, contoh namespace default WIB
│       └── YYYY-MM-DD.json  0600
└── .lock                 0600, koordinasi penulisan antarproses
```

Direktori mengikuti home akun lokal yang menjalankan aplikasi. Pada penggunaan root normal: `/root/.aviso`, dengan binary `/usr/local/bin/avs`. Instalasi global tidak membuat semua pengguna berbagi cookie root. Konteks `sudo` harus diperiksa agar home, pemilik file, dan akun efektif konsisten; aplikasi menampilkan direktori yang dipilih sebelum perubahan lokal.

Default yang direkomendasikan: simpan cookie sesi dan email login setelah akun terverifikasi. Password hanya disimpan jika `--save-password` dipilih. Bila dipilih, simpan sebagai `AVISO_PASSWORD` di file `env`; email sebagai `AVISO_EMAIL`. Izin `0600` membatasi akses pengguna lain, tetapi file tetap plaintext dan dapat dibaca pemilik/root. Jangan menyebutnya terenkripsi. Password tidak dimasukkan ke binary atau dienkripsi dengan kunci yang disimpan berdampingan. Integrasi penyimpanan kunci OS dapat dipertimbangkan di luar MVP.

File `env` dibaca sebagai data dengan parser terbatas untuk key yang dikenal, tanpa `source`, ekspansi shell, atau eksekusi. File kredensial, cookie, backup, log, dan snapshot akun tidak masuk Git atau artefak build. Variabel environment sensitif juga tidak dicetak oleh debug/error.

`avs env` membuat atau melengkapi kedua key `AVISO_EMAIL` dan `AVISO_PASSWORD` dengan default string kosong, tanpa mengganti nilai yang sudah ada atau menyalin environment Linux. Instalasi juga menyiapkan default tersebut. Semua penulisan credential mempertahankan kedua key; password yang tidak dipilih untuk disimpan menjadi kosong. Output teks/JSON hanya memuat mask tetap `********` atau nilai kosong, status file/environment, sumber pasangan efektif, dan kelengkapan login. Pemilihan sumber dipakai bersama oleh `env` dan `login` agar laporannya konsisten. Command lokal ini tidak membuat client HTTP.

Penulisan menggunakan file sementara dengan izin ketat sejak dibuat, flush/fsync yang sesuai, lalu rename atomik pada direktori yang sama. Jangan mengikuti symlink pada tujuan sensitif. Gunakan lock saat mengganti sesi/metadata agar dua command tidak mencampur akun. Metadata email hanya digunakan bila ID-nya cocok dengan akun dari cookie aktif. Cookie mengikuti aturan domain, path, Secure, dan expiry; token tidak diratakan menjadi header global untuk host lain.

## Konfigurasi nonrahasia

`$HOME/.aviso/config.toml` memuat kelompok `[http]`, `[ui]`, dan `[usage]` seperti [contoh konfigurasi](config.example.toml). Prioritas pengaturan adalah CLI yang didukung, OS environment yang didukung, TOML, lalu default binary. Default HTTP memprioritaskan IPv4, mengaktifkan keep-alive, cache DNS 300 detik, dan kompresi. Default tampilan memakai spinner 100 ms dengan ambang hijau/kuning/merah 2/5 detik. Usage memakai WIB dan retensi 30 hari.

File dibuat bila belum ada pada instalasi atau tindakan pertama yang membutuhkan penulisan, tanpa menimpa konfigurasi yang sudah ada. `tomllib` membaca konfigurasi; writer kanonik berskema tetap mempertahankan nilai key yang didukung dan memvalidasi hasil sebelum atomic replace. Komentar/formatting dapat dihasilkan ulang. File invalid atau key yang belum didukung ditolak sebelum penulisan. Detail timeout, persistensi, prioritas UA, dan penanganan sesi ada di [spesifikasi tambahan](network-ui-usage-design.md).

## Perilaku `avs login`

```text
avs login
avs login --email example@mail.com --password '<password>'
avs login --email example@mail.com
avs login --non-interactive
avs login --save-password
avs login --verify
```

Bare `avs login` memakai pasangan credential lengkap dari environment Linux atau file `env` tanpa prompt, termasuk pada terminal interaktif. Prompt hanya meminta field yang belum tersedia, dengan password tersembunyi. Flag memiliki prioritas; mengganti email tidak boleh mengambil password akun lain. Argumen `--password` tetap didukung sesuai kebutuhan; input interaktif lebih sesuai untuk menghindari password tertulis pada riwayat shell/argumen proses. Prompt kode verifikasi email tetap terpisah bila diminta server.

Mode noninteraktif memakai pasangan `AVISO_EMAIL`/`AVISO_PASSWORD` dari environment atau file `env`, dengan input CLI eksplisit memiliki prioritas. Jangan menggabungkan password tersimpan untuk akun lain ketika email diganti. Input yang belum lengkap pada non-TTY menghasilkan error, bukan prompt yang menggantung.

Alur login mengambil form awal dan cookie, mengirim kredensial dengan descriptor client lokal yang konsisten, lalu menangani hasil terstruktur. Descriptor disimpan agar identitas client tidak berubah acak pada setiap login. Ini tidak menjamin AVISO tidak akan meminta verifikasi baru. Tindakan yang dibaca dari field `code` dibatasi ke pola dan tujuan yang diizinkan; balasan situs tidak dieksekusi sebagai program.

Jika verifikasi email diminta, proses interaktif meminta kodenya tanpa echo. Mode noninteraktif dapat membaca `AVISO_2FA_CODE` sekali dari environment; kode tidak pernah dipersistenkan. Jika belum ada kode, simpan sesi pending dengan izin ketat, beri status `verification_required`, dan keluar. `avs login --verify` melanjutkan sesi pending yang sama, sehingga tidak perlu memulai login baru dan mengirim kode ulang. Pending dibatasi masa simpan lokal dan tetap tunduk pada masa berlaku server.

Sesi aktif lama tetap terpisah dari sesi pending. Setelah verifikasi akhir menghasilkan identitas akun yang sah, simpan cookie aktif dan metadata akun yang cocok beserta snapshot UA login, kemudian bersihkan state pending. Login ditolak atau proses terputus tidak boleh menimpa sesi aktif dengan cookie yang belum terverifikasi. Prompt kredensial/OTP menghentikan spinner sementara; waktu input pengguna tidak menjadi waktu request atau metrik usage.

Jangan mengulangi otomatis POST kredensial atau kode setelah timeout yang hasilnya belum diketahui. CAPTCHA atau skema verifikasi yang belum didukung menghasilkan keadaan yang jelas untuk pengguna.

## Perilaku `avs status`

Command memakai cookie aktif dan mengambil satu halaman akun dengan kompresi HTTP. UA efektif harus cocok dengan snapshot sesi sebelum cookie dikirim. Empat field akun dibaca menggunakan selector hasil analisis. Email berasal dari metadata login yang cocok dengan ID, dengan provenance tersimpan. Mulai `0.3.1`, sesi tidak tersedia/kedaluwarsa atau UA berubah dapat diperbarui otomatis memakai pasangan credential environment/file privat. Percobaan dibatasi sekali sebelum pembacaan akun berhasil; credential file tidak ditulis ulang. Login ulang mempertahankan UA efektif, memvalidasi identitas akun sebelum menyimpan sesi pengganti, dan mendukung verifikasi pending tanpa mengirim login berulang.

Contoh format berikut memakai placeholder:

```text
ID: <account-id>
Ник: <nickname>
Статус: <rank>
Balance: <main-balance>
Email: <login-email-or-dash>
Dir: /root/.aviso
Binary: /usr/local/bin/avs
```

Jika belum dipasang, `Binary` menampilkan lokasi executable yang sedang dijalankan. Tambahkan `--json` agar skrip dapat membaca hasil tanpa memparse tampilan terminal; saldo diserialisasi sebagai string desimal dan email memiliki atribut sumber. Output JSON memiliki objek `account` dan `network`, tanpa animasi atau footer manusia. Credential, cookie, dan OTP tidak masuk output status.

Bedakan `not_authenticated`, `verification_required`, `network_error`, dan `unexpected_response`. Status saldo tidak diganti nol saat request atau parsing gagal. Perubahan markup adalah error parser, bukan otomatis kesimpulan bahwa akun logout.

## Perilaku `avs usage` dan `avs useragent`

`avs usage` membaca penggunaan hari ini pada timezone konfigurasi, default WIB, tanpa request server. Tampilkan jumlah attempt HTTP, IN, OUT, TOTAL, dan rincian per command. `--date`, `--days`, dan `--json` menyediakan pemilihan rentang/output. Counter menggunakan byte integer dengan body sebelum dekompresi dan estimasi header; basis `http_estimate_v1` dijelaskan pada help/laporan. Usage merupakan trafik AVS milik akun lokal, dengan statistik disimpan di `$HOME/.aviso/usage/`.

`avs useragent` menampilkan nilai efektif dan sumbernya. Default adalah profil Android 14 / Pixel 8 Pro yang diberikan pengguna, dengan versi Chrome Android Stable dari Google VersionHistory; konfigurasi baru memakai `[http].user_agent = "auto"`. Instalasi binary dan login baru memperbarui cache yang lebih tua dari 24 jam. `avs useragent --latest` dan `reset` memulihkan default serta memaksa pembaruan; bare command tetap membaca lokal. `set "<value>"`, environment, dan flag CLI mempertahankan UA custom. Metadata publik Google memakai client/jar terpisah dan tetap tercatat di spinner/usage. Offline memakai cache atau versi bawaan terverifikasi dengan sumber fallback yang jelas. Jika UA efektif berubah dari snapshot sesi, cookie dipertahankan tetapi perlu login ulang; `login --verify` tidak melakukan pembaruan otomatis. Input UA ditolak bila kosong, melebihi 1.024 byte, atau mengandung karakter kontrol/non-ASCII.

Setiap request server memiliki spinner dan elapsed pada satu baris sementara. Setelah selesai, baris yang sama memuat IN/OUT dan status; request berikutnya menggantinya lagi. Pada akhir command, satu footer total ditulis ke stderr setelah output utama. Mode non-TTY/JSON, warna, pengukuran parsial, serta flush harian dijelaskan lengkap pada [desain jaringan dan usage](network-ui-usage-design.md).

## Perilaku `avs install`

Root memasang binary ke `/usr/local/bin/avs`; non-root ke `$HOME/.local/bin/avs`. Direktori data tetap `$HOME/.aviso` milik akun lokal. Jika direktori binary belum ada di PATH, tampilkan petunjuk; tidak perlu menyunting file shell pengguna otomatis.

Installer menyalin executable distribusi yang sebenarnya, bukan interpreter atau payload sementara hasil ekstraksi Nuitka. Penentuan lokasi executable mengikuti perilaku onefile yang didokumentasikan dan diuji dari direktori kerja berbeda. Pemanggilan dari source tidak boleh diam-diam membuat launcher yang memerlukan Python lalu menyatakannya sebagai instalasi binary mandiri.

Salin ke file sementara di direktori target, set mode `0755`, lalu rename atomik. Simpan metadata instalasi, tangani source=target sebagai keadaan idempoten, dan pertahankan data akun, `config.toml`, serta usage saat pemasangan ulang. Buat konfigurasi default hanya jika belum ada. Tolak tujuan berupa symlink atau file lain yang tidak dapat dikenali sebagai instalasi AVS. Jangan menjalankan `sudo` otomatis. `--dry-run` menampilkan lokasi dan tindakan tanpa menulis.

## Perilaku `avs uninstall`

```text
avs uninstall
avs uninstall --backup
avs uninstall --yes
avs uninstall --yes --backup
avs uninstall --keep-data
```

Tampilkan target binary dan direktori data. Mode interaktif meminta persis `Do you want to uninstall this app? [y/N]`; Enter atau jawaban negatif membatalkan. Setelah persetujuan, tawarkan backup sebelum penghapusan. `--backup` memilih backup tanpa pertanyaan tambahan tentang backup. Terminal noninteraktif memerlukan `--yes`.

Kontrak penghapusan dibuat eksplisit: default menghapus binary terpasang dan direktori `.aviso` akun lokal saat ini. `--keep-data` mempertahankan direktori akun. `--yes` melewati semua pertanyaan; backup hanya dilakukan bila `--backup` diberikan. Tidak ada penelusuran atau penghapusan `.aviso` milik akun lokal lain.

Backup ditempatkan di luar direktori yang akan dihapus, misalnya `$HOME/.aviso-backups/aviso-<UTC-timestamp>.tar.gz`. Direktori backup `0700`, arsip `0600`. Arsip memuat rahasia sesi dan bukan enkripsi. Jangan mengikuti symlink keluar dari sumber backup. Verifikasi arsip dapat dibaca dan berisi file yang diharapkan sebelum penghapusan apa pun; kegagalan backup membatalkan uninstall. Opsi `--backup-path` dapat disediakan dengan validasi bahwa hasilnya berada di luar target penghapusan.

Tentukan dan validasi semua target serta kewenangan sebelum mulai menghapus. Metadata instalasi tidak boleh menjadi instruksi untuk menghapus sembarang path. Hanya binary AVS yang teridentifikasi dan direktori data yang telah dipastikan milik konteks pengguna tersebut yang dihapus. Jika penghapusan parsial tetap terjadi akibat kegagalan filesystem, laporkan file yang telah terhapus dan yang masih ada.

## Error, transport, dan validasi

Exit code yang diusulkan: `0` berhasil atau pembatalan interaktif yang bersih, `1` kegagalan operasional, `2` argumen/input tidak valid, `3` belum terautentikasi, dan `4` verifikasi tambahan diperlukan. Error yang ditulis ke stderr tidak menyertakan request body, header autentikasi, URL bertoken, isi file env, atau raw HTML akun.

Transport memverifikasi TLS, memprioritaskan IPv4 dengan fallback yang dapat dikonfigurasi, menggunakan pool koneksi HTTP/1.1, membatasi ukuran respons, mendukung dekompresi, dan memiliki timeout. GET yang aman memperoleh paling banyak satu retry secara default, termasuk pemulihan socket stale dalam anggaran yang sama. Semua attempt, redirect, dan byte yang diketahui masuk metrik satu kali. Origin kredensial tetap pada AVISO yang diizinkan. JSON autentikasi yang diuji perlu ditangani walaupun MIME-nya `text/html`, tanpa menganggap semua respons HTML sebagai JSON atau mengeksekusi field `code`.

Validasi berfokus pada sesi pending versus aktif, snapshot UA sesi, penulisan atomik dan permission, pemisahan identitas akun, saldo utama versus iklan, reuse koneksi, hitungan trafik, pergantian hari WIB, konkurensi penulisan usage, dan backup/uninstall pada direktori sandbox pengujian. Periksa bahwa prompt/JSON tidak bercampur spinner dan pembaruan UA mempertahankan pengaturan lain. Semua fixture harus sintetis atau disanitasi sebelum masuk repository. Pengujian offline tidak memakai akun asli.
