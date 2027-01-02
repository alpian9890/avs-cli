# avs-cli

Client AVISO berbasis HTTPS, tanpa browser, dengan delapan command:
`install`, `uninstall`, `login`, `status`, `start`, `env`, `usage`, dan `useragent`.

Source MVP dan pengujian offline tersedia. Binary belum dibangun pada workspace
lokal. Kompilasi dan verifikasi binary hanya dilakukan di GitHub Actions.

## Pengembangan lokal

Gunakan Python 3.12+ dari source, tanpa membangun executable:

```bash
PYTHONPATH=src python3 -B -m aviso --help
PYTHONPATH=src python3 -B -m aviso install --dry-run
PYTHONPATH=src python3 -B -m unittest discover -s tests -v
```

Runtime aplikasi menggunakan standard library. Source `install --dry-run`
menampilkan owner dan tujuan tanpa menulis file. Self-install yang sebenarnya
memerlukan executable hasil Actions; source tidak memasang interpreter/launcher
Python sebagai pengganti binary.

## Binary melalui GitHub Actions

[Build Linux single binaries](.github/workflows/build.yml) dapat dipicu lewat
`workflow_dispatch` pada tab Actions atau push tag `v*`. Workflow source check
terpisah berjalan pada push `main` dan pull request. Pembuatan file workflow di
lokal tidak menjalankan workflow di GitHub; source perlu didorong ke repository
sebelum workflow tersedia di sana.

Build matrix memakai runner native:

| Target | Runner | Artefak executable |
| --- | --- | --- |
| Linux AMD64 | `ubuntu-24.04` | `avs-linux-amd64` |
| Linux ARM64 | `ubuntu-24.04-arm` | `avs-linux-arm64` |

Setiap target menghasilkan satu executable Nuitka onefile yang dapat dijalankan
tanpa instalasi Python terpisah. Upload menggunakan artefak file langsung,
dengan file SHA-256 terpisah. Tidak ada credential AVISO pada job build. Versi
dependency build dipin di [requirements-build.txt](requirements-build.txt), dan
GitHub Actions dipin ke commit yang diverifikasi. Python memakai jalur 3.12
dengan patch yang disediakan setup-python; ini belum merupakan build bit-for-bit
reproducible.

Script build menolak lingkungan di luar GitHub Actions dan arsitektur runner yang
tidak cocok. Jangan menjalankannya di lokal. Setelah kompilasi pada runner,
script memeriksa arsitektur ELF dan menjalankan smoke test binary dengan home/bin
sementara, tanpa akun AVISO. Tes mencakup self-copy outer binary, owner, konfigurasi,
dan uninstall dengan backup. Tidak ada langkah publikasi GitHub Release otomatis.

Baseline builder adalah Ubuntu 24.04/glibc. Kompatibilitas distro lebih tua,
Alpine/musl, atau Android/Termux memerlukan target/pengujian tersendiri.
[Build awal AMD64/ARM64](https://github.com/alpian9890/avs-cli/actions/runs/53246932579)
telah lulus kompilasi, pemeriksaan ELF, dan smoke test onefile pada kedua runner.
Setiap revisi binary tetap harus lulus workflow yang sama.

## Instalasi binary

Unduh artefak sesuai CPU. Contoh ARM64:

```bash
chmod 755 avs-linux-arm64
./avs-linux-arm64 install --dry-run
./avs-linux-arm64 install
```

Untuk instalasi sebagai root dari pengguna biasa:

```bash
sudo -H ./avs-linux-arm64 install
```

Root memasang ke `/usr/local/bin/avs`; non-root ke `$HOME/.local/bin/avs`.
Home root dipakai saat `sudo` sehingga konfigurasi tidak tercampur dengan akun
lokal pemanggil. Installer menampilkan owner/UID dan merekamnya pada
`$HOME/.aviso/install.json`. Konfigurasi yang sudah ada dipertahankan saat
pemasangan ulang. Opsi `--bin-dir DIR` tersedia untuk lokasi khusus atau tes
terisolasi. Bila direktori binary belum ada pada PATH, tambahkan sesuai shell.

Jika file checksum juga diunduh ke direktori yang sama:

```bash
sha256sum --check avs-linux-arm64.sha256
```

## Login dan status

```bash
avs login
avs login --email example@mail.com
avs login --email example@mail.com --password '<password>'
avs login --non-interactive
avs login --verify
avs status
avs status --json
```

`avs login` langsung memakai `AVISO_EMAIL` dan `AVISO_PASSWORD` yang sudah
tersedia di environment Linux, termasuk pada terminal interaktif. Prioritasnya
flag eksplisit, environment, lalu file privat `env`; password dari environment
atau file hanya dipakai bila email sumber tersebut cocok dengan email terpilih.
Jika belum lengkap, terminal hanya meminta field yang kosong; password prompt
tetap tersembunyi. Mode noninteraktif menolak input tidak lengkap. Verifikasi
email tetap diminta terpisah bila diwajibkan server. Flag password didukung,
tetapi nilainya dapat tercatat pada riwayat shell/argumen proses.

Jika AVISO meminta kode email, mode interaktif meminta kode tersebut. Mode
noninteraktif menyimpan sesi pending dan keluar dengan code 4. Sediakan
`AVISO_2FA_CODE` melalui environment proses berikutnya, lalu jalankan
`avs login --verify`; kode tidak disimpan ke disk. Tidak ada pengiriman ulang POST
atau eksekusi JavaScript respons server otomatis. CAPTCHA atau alur yang belum
dikenali menghasilkan pesan jelas dan menghentikan autentikasi.

Password tidak disimpan secara default. `--save-password` menyimpannya setelah
login lengkap berhasil; pada alur verifikasi yang diselesaikan dalam proses
terpisah, password tidak dibawa oleh state pending. File `env` berizin `0600`
tetap plaintext. Cookie aktif/pending dipisahkan dan sesi lama dipertahankan
sampai login baru berhasil. Digest mengikat cookie ke metadata akun; commit
dua file yang terputus keras akan ditolak saat dibaca jika tidak cocok.

`status` membaca ID, nickname, rank, dan saldo utama dari halaman akun. Email
berasal dari email login yang terikat ke ID terverifikasi, dengan provenance
`login`; endpoint profil JSON lengkap belum ditemukan dalam analisis awal.
Jika sesi tidak tersedia atau kedaluwarsa, `status` dan `start` mencoba login
ulang otomatis dengan pasangan `AVISO_EMAIL` dan `AVISO_PASSWORD`: environment
Linux mengambil prioritas atas file privat `$HOME/.aviso/env`. Tidak ada prompt
email/password dan file `env` tidak diubah oleh login otomatis. Tanpa pasangan
credential lengkap, command menampilkan petunjuk login. Nama variabel password
adalah `AVISO_PASSWORD`.

Satu kegagalan sesi hanya memicu satu percobaan login. Jika verifikasi email
diperlukan, sesi pending dipertahankan; sediakan `AVISO_2FA_CODE` lalu ulangi
command atau lanjutkan dengan `avs login --verify`. Pengulangan command pada
pending yang sama tidak mengirim login/kode email baru. CAPTCHA tetap memerlukan
interaksi pengguna.

## Mengerjakan tugas

```bash
avs login
avs start --youtube-views --max-tasks 1
avs start --surfing --max-tasks 1
avs start --youtube-views
avs start --surfing --retry-delay 20 --debug
```

`start` wajib memilih tepat satu tipe. YouTube hanya memilih views; like dan
subscribe tidak dimulai atau ditolak lewat endpoint lain. Runner memakai sesi
tersimpan dan UA yang sama. Sesi kedaluwarsa pada pembacaan daftar diperbarui
otomatis sebelum memulai tugas, kemudian binding daftar dibaca kembali. Perubahan
identitas akun atau sesi ketika tugas aktif tetap menghentikan runner. Login ulang
tidak mengulang request start/confirm yang hasilnya belum pasti.

Durasi berasal dari nilai per tugas, dengan timer respons start sebagai
pemeriksaan tambahan. Jika keduanya berbeda, waktu tunggu memakai nilai yang
lebih panjang tanpa mengubah timer konfirmasi yang diberikan server. Teks
instruksi umum “10 detik” tidak menjadi timer. Delay awal situs (3 detik pada
alur yang diuji) tetap dijalankan, kemudian durasi penuh, lalu jeda tambahan
**1 detik** sebelum confirm. Clock monotonic dipakai agar perubahan jam sistem
tidak mempersingkat waktu.

Alur views mengikuti precheck resource, instruksi, halaman persetujuan durasi
tambahan bila diberikan (`btn_confirm_redirect=1`), lalu metadata start yang
dikenal, tanpa mengeksekusi JavaScript balasan. Setiap transisi diikuti paling
banyak sekali, dan link harus terikat pada origin, ID tugas, serta tab yang sama.
Baris `Task: … Duration: …` ditampilkan setelah metadata start dan URL tujuan
berhasil divalidasi, sebelum HTTP touch dan timer. Kunjungan target adalah HTTP
touch dengan body maksimal 1.024 byte, tanpa cookie/Authorization akun.
Pembungkus `href.li` yang memuat URL tujuan secara literal dibuka menjadi URL
tujuan tersebut; HTTP/HTTPS dan redirect terbatas didukung. Tidak ada transfer
media video atau klaim pencatatan view oleh YouTube. Protokol ini memperoleh
konfirmasi dan pesan reward AVISO pada [probe satu sampel per tipe](docs/task-probe-results.md).

Saat tidak ada tugas baru, runner menunggu 20 detik lalu memeriksa kembali.
`[tasks].retry_empty_seconds` pada TOML mengubah default; `--retry-delay`
mengambil prioritas. Tugas yang sudah diproses tidak dimulai ulang dalam satu
sesi command. Antrean diperbarui bila habis atau berumur lima menit. Respons
429 menghormati cooldown server. `--max-tasks` membatasi jumlah percobaan
start, termasuk tugas yang ditolak/dibatalkan, bukan hanya keberhasilan.

TTY menampilkan progress bar 24 blok, persen dan sisa waktu pada satu baris,
bergantian dengan spinner request. Pesan asli server ditampilkan sebagai teks
setelah rahasia, markup aktif dan escape terminal dibersihkan. Seluruh request
API, precheck, target, redirect dan retry dicatat pada usage command `start`.
Reward ringkasan adalah jumlah yang **dinyatakan server**, bukan pengukuran
perubahan saldo yang dapat memiliki presisi/cache berbeda.

Ctrl+C/SIGTERM menghentikan runner dan keluar dengan code 130. `--json`
menghasilkan satu ringkasan akhir tanpa animasi. `--debug` menulis event aman
ke `$HOME/.aviso/tasks/events.jsonl` berizin `0600`, dengan satu rotasi setelah
sekitar 1 MiB. Tidak ada respons autentikasi mentah pada log.

Satu lock mencegah dua runner pada direktori data yang sama. Task aktif dicatat
secara atomik pada `$HOME/.aviso/tasks/active.json` (`0600`). Start/confirm
tidak direplay otomatis setelah hasil ambigu, termasuk GET start YouTube.
Jika ada catatan belum selesai, command berikutnya berhenti. Periksa task pada
AVISO terlebih dahulu; setelah memastikan statusnya, `--discard-pending`
mengarsipkan catatan lokal terakhir dan mengizinkan sesi baru. Flag ini tidak
membatalkan atau mengonfirmasi task di server. Resume otomatis dan rekonsiliasi
completion yang ambigu belum tersedia.

Kunjungan surfing yang gagal mencoba pembatalan normal yang sudah terverifikasi;
hasil batal ditampilkan dan tidak dihitung sebagai task selesai. Pada views,
pembatalan setelah kegagalan kunjungan belum terverifikasi sehingga runner
mempertahankan journal dan berhenti. CAPTCHA, response schema yang berubah,
atau alur lain yang belum dikenal juga menghentikan operasi tersebut.

## Status environment

```bash
avs env
avs env --json
```

Command ini menampilkan status file `$HOME/.aviso/env` tanpa request server.
Instalasi atau `avs env` membuat file privat berizin `0600` bila belum ada,
dengan kedua key berikut bernilai kosong:

```dotenv
AVISO_EMAIL=""
AVISO_PASSWORD=""
```

File lama yang belum memiliki salah satu key dilengkapi tanpa mengganti nilai
yang sudah tersimpan. Nilai terisi selalu ditampilkan sebagai `********`,
termasuk email; nilai kosong ditandai `kosong`. Output teks maupun JSON juga
memperlihatkan status environment Linux, sumber credential yang akan dipakai
login, dan kelengkapan pasangan tersebut. Mask tidak mengungkap panjang nilai.
Nilai dari environment Linux tidak disalin oleh `avs env`. Setelah login
terverifikasi, email disimpan; password hanya disimpan dengan `--save-password`,
dan selain itu key `AVISO_PASSWORD` tetap ada dengan nilai kosong.

## Koneksi dan penggunaan data

Transport memprioritaskan IPv4, mendukung fallback IPv6, cache DNS, reuse koneksi
HTTP/1.1/TLS, serta kompresi gzip/deflate. Reuse berlaku dalam satu proses CLI.
Request menggunakan satu baris spinner/elapsed: hijau `<2s`, kuning `2–<5s`, merah
`>=5s` atau retry. Sesudah request, baris yang sama menampilkan IN/OUT. Satu footer
agregat dipertahankan pada akhir command; stdout JSON tetap bersih.

```bash
avs usage
avs usage --date 2027-01-02
avs usage --days 7
avs usage --json
```

Usage bersifat lokal, tanpa login atau request server. Hari default WIB
(`Asia/Jakarta`), retensi 30 hari, data di `$HOME/.aviso/usage/Asia/Jakarta/`.
IN/OUT menggunakan estimasi HTTP: header + body sebelum dekompresi. Overhead
DNS/TCP/TLS, retransmisi, serta aplikasi lain di luar counter ini. Request gagal,
retry, dan hop redirect tetap dicatat berdasarkan byte yang diketahui. File rusak
dipertahankan, bukan direset menjadi nol.

## User-agent dan konfigurasi

```bash
avs useragent
avs useragent --latest
avs useragent set '<user-agent-custom>'
avs useragent reset
```

Default UA menggunakan profil tetap berikut, dengan token versi yang diperbarui:

```text
Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/<android-stable-version> Mobile Safari/537.36
```

`[http].user_agent = "auto"` memilih profil default tersebut. Instalasi binary dan
login baru memeriksa [Google VersionHistory Android Stable](https://developer.chrome.com/docs/web-platform/versionhistory/reference)
bila cache belum ada atau berumur lebih dari 24 jam. `avs useragent --latest`
atau `reset` mengembalikan profil default dan memaksa pemeriksaan baru. Hanya
token `Chrome/...` yang diganti; model Pixel, Android, WebKit, dan Safari tetap.
Pembacaan `avs useragent`, `avs status`, dan kelanjutan `login --verify` tidak
memperbarui versi lewat jaringan.

Cache berada di `$HOME/.aviso/browser-version.json` berizin `0600`. Saat offline,
gunakan cache terakhir atau snapshot bawaan yang terverifikasi; sumber
`live/cache/stale-cache/bundled` ditampilkan pada output useragent. Fallback
dibedakan dari versi yang baru diverifikasi. Pemeriksaan metadata memakai client
HTTPS dan cookie jar terpisah, tidak membawa cookie/kredensial AVISO, serta tetap
dicatat sebagai usage command yang menjalankannya.

Pengaturan efektif mengikuti flag CLI, `AVISO_USER_AGENT`, lalu UA manual pada
`config.toml`, kemudian profil auto. UA custom dipertahankan. Konfigurasi lama
yang berisi string eksplisit `Mozilla/5.0` tetap dianggap override manual;
jalankan `avs useragent reset` untuk memakai default baru. Setter menulis TOML
secara atomik dan mempertahankan nilai lain; komentar/formatting dapat dihasilkan
ulang. Semua request dan descriptor login memakai UA yang konsisten. Perubahan
UA mengharuskan login ulang sebelum cookie dengan snapshot UA lama digunakan;
cookie lama tetap disimpan.

[Contoh konfigurasi lengkap](docs/config.example.toml) memuat `[http]`, `[ui]`,
dan `[usage]`. Direktori data menggunakan `0700`, file konfigurasi/kredensial/state
`0600`. Kredensial/cookie/OTP tidak menjadi key TOML. `--no-spinner`, `--quiet`,
`--color`, dan `--json` tersedia untuk mengatur output; pencatatan usage tetap
berjalan ketika spinner dinonaktifkan.

## Uninstall dan backup

```bash
avs uninstall
avs uninstall --yes
avs uninstall --yes --backup
avs uninstall --keep-data
```

Tanpa `--yes`, prompt `Do you want to uninstall this app? [y/N]` muncul dan
menawarkan backup. Default menghapus binary terverifikasi dan data `.aviso`
akun lokal saat ini. `--keep-data` mempertahankan data; `--yes` melewati prompt
dan hanya membuat backup bila `--backup`/`--backup-path` diberikan.

Backup berada di `$HOME/.aviso-backups/` secara default, berizin `0600`, dan
diverifikasi sebelum penghapusan. Arsip memuat rahasia sesi tanpa enkripsi.
Kegagalan backup membatalkan penghapusan. Binary yang berubah, tujuan yang tidak
terverifikasi, dan symlink ditolak agar file lain tidak ikut terhapus.

Exit code: `0` berhasil/pembatalan biasa, `1` kegagalan operasional, `2` input tidak
valid, `3` perlu login, `4` perlu verifikasi tambahan, `130` dibatalkan dengan Ctrl+C.

Dokumen lanjutan: [arsitektur](docs/mvp-architecture.md),
[analisis HTTP](docs/aviso-http-analysis.md),
[jaringan/UI/usage](docs/network-ui-usage-design.md), dan
[checkpoint implementasi](docs/mvp-checkpoints.md).
