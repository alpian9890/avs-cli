# Rancangan dan checkpoint `avs start`

Status: implementasi source `0.3.1` menambahkan halaman persetujuan durasi YouTube dan login ulang otomatis sebelum tugas dimulai. Runtime memakai standard library, dua tipe task, timer penuh, jeda akhir 1 detik, journal dan renderer satu baris. Build executable tetap hanya melalui GitHub Actions. Dasar observasi dan batasnya ada pada [analisis HTTP tugas](task-http-analysis.md).

## Kontrak MVP

```text
avs start --surfing
avs start --youtube-views
avs start --surfing --retry-delay 20
avs start --youtube-views --max-tasks 1
```

- Wajib tepat satu tipe. `avs start` tanpa tipe dan penggunaan kedua tipe sekaligus menghasilkan usage error. Pemilihan tipe tidak memakai default tersembunyi.
- `--youtube-views` hanya menerima kandidat yang teridentifikasi sebagai views. Like, subscribe, dan tipe tidak dikenal dikeluarkan dari antrean lokal tanpa mengirim operasi skip/refuse pada server.
- Satu runner foreground dan satu tugas aktif untuk akun/direktori data, termasuk lintas dua tipe ini. Tidak ada paralelisasi task, daemon, systemd, atau proxy rotation. Login ulang otomatis tersedia ketika belum ada lease aktif.
- Tugas kosong adalah keadaan normal. Default menunggu 20 detik sebelum membaca daftar berikutnya, berulang sampai dihentikan. `--retry-delay` hanya mengatur kondisi kosong; bukan retry start/complete.
- `--max-tasks` memberi batas percobaan tugas yang dimulai, bukan hanya tugas yang sukses. Ini menjaga uji satu tugas tidak mencoba banyak tugas ketika gagal. Tanpa flag tersebut runner terus berjalan.
- Durasi berasal dari lease/hasil start yang divalidasi. Timer dan delay wajib tidak dikurangi. Tidak ada klaim sukses hanya karena timer lokal habis.
- Flag tampilan yang sudah ada tetap dipakai. Untuk MVP, `--json` mempertahankan satu hasil ringkasan akhir tanpa animasi; streaming JSONL ke stdout bukan bagian scope ini.

## Gerbang kelayakan HTTP

Protokol baca halaman dan source sudah terpetakan, tetapi HTTP-only start–visit–complete belum terbukti. Jangan mengaktifkan adapter berdasarkan dugaan bahwa GET/HEAD target dan menunggu pasti cukup.

Setiap adapter memerlukan bukti hasil start, durasi final, kunjungan yang diwajibkan, respons completion yang sah, dan cara menangani hasil tidak pasti. Kalau server meminta interaksi browser, verifikasi manual, CAPTCHA, atau bukti pemutaran yang tidak tersedia lewat HTTP, kembalikan kondisi `unsupported`/`interaction_required` dengan pesan server. Jangan membuat bukti klik/pemutaran, mengganti token, atau mengabaikan pemeriksaan tersebut.

Kebutuhan WebSocket/notifikasi pada start juga perlu dibuktikan. Bila wajib, keputusan transport harus dibahas kembali; belum boleh menjanjikan runner murni request–response untuk cabang itu.

## Struktur yang diusulkan

```text
src/aviso/
  cli/main.py                   parser dan dispatch command
  cli/start.py                  lifecycle command dan hasil akhir
  services/task_runner.py       loop satu tugas, stop, retry kosong, journal
  services/task_visit.py        kunjungan target lewat transport terpisah
  tasks/
    models.py                   kandidat, lease, outcome, error terklasifikasi
    adapter.py                  dua protokol start/confirm yang telah diamati
    messages.py                 teks server, sanitasi dan redaksi rahasia
  parsers/
    tasks.py                    daftar dua tipe, scalar metadata dan instruksi
  stores/task_journal.py        state tugas aktif dan rekonsiliasi
  ui/task_progress.py           bar durasi, event tugas, dan koordinasi spinner
```

Adapter bertanggung jawab atas protokol AVISO; runner tidak mengetahui nama field HTML atau `func` endpoint. Parser tidak mengirim request; renderer tidak menjalankan service. Tidak ada framework/plugin engine tambahan.

Objek utama:

| Objek | Isi dan batas |
| --- | --- |
| `TaskCandidate` | ID/type, descriptor bootstrap, durasi indikatif dan judul/target yang aman untuk ditampilkan. Belum membuktikan tugas dimulai. |
| `TaskLease` | Hasil start yang terikat ke akun/sesi, task/report, token opaque, target yang tervalidasi, durasi final, delay dan expiry yang diketahui. |
| `TaskOutcome` | Status server `confirmed/rejected/unknown`, pesan asli yang sudah disanitasi, receipt/nominal bila benar-benar diberikan. |

Kontrak adapter: membaca kandidat, memulai tugas, menafsirkan hasil konfirmasi, serta rekonsiliasi bila ada operasi baca yang terbukti. `complete_task` adalah operasi internal yang dipetakan ke endpoint masing-masing, bukan URL baru yang diasumsikan ada.

## State dan pemulihan

```mermaid
flowchart TD
    A[Validasi sesi dan ambil runner lock] --> B[Baca dan filter daftar]
    B -->|kosong| W[Tunggu 20 detik atau cooldown server]
    W --> B
    B -->|ada kandidat| C[Journal starting lalu start satu kali]
    C -->|hasil start sah| D[Lease dan kunjungan yang diwajibkan]
    D --> E[Tunggu durasi penuh serta delay wajib]
    E --> F[Journal submitting lalu confirm satu kali]
    F -->|konfirmasi sah| G[Catat outcome dan ringkasan]
    G --> B
    C -->|timeout atau ambigu| U[Outcome unknown]
    F -->|timeout atau ambigu| U
    U --> R[Rekonsiliasi lewat operasi baca yang terbukti]
    R -->|belum dapat dipastikan| S[Hentikan dan simpan state]
    R -->|hasil diketahui| G
```

Urutan kunjungan dan awal timer pada diagram adalah rancangan konservatif; detail akhirnya harus mengikuti protokol hasil observasi. Touch gagal atau hasil start tidak sah tidak diteruskan menjadi completion seolah tugas berhasil.

Journal berada di `$HOME/.aviso/tasks/active.json`, mode `0600`, direktori `0700`. Isinya mencatat tipe/tugas, identitas akun dan snapshot sesi yang diperlukan, fase, lease/expiry, timestamp audit, serta outcome. Token opaque yang diperlukan untuk resume hanya disimpan privat dan dibersihkan setelah tidak diperlukan; credential login tidak disalin ke journal.

State minimal: `starting`, `started`, `visiting`, `waiting`, `submitting`, `confirmed`, `rejected`, `interrupted`, `outcome_unknown`. Commit journal dilakukan sebelum request mutasi; ini membuat crash setelah request tidak dianggap seolah tugas belum pernah dimulai. Journal tidak memberikan jaminan exactly-once dari server; ia mencegah replay otomatis yang tidak aman.

Gunakan `flock` pada `$HOME/.aviso/tasks/runner.lock`; pertahankan inode lock. Lock runner terpisah dari lock store sesi agar pembacaan/flush singkat tidak deadlock. Tolak runner kedua pada direktori data yang sama dengan pesan jelas.

Timer aktif memakai deadline monotonic dan stop event. Wall clock hanya untuk audit/recovery, bukan untuk mempercepat deadline. Setelah restart, jangan menebak sisa waktu atau memakai monotonic proses lama. Resume memerlukan rekonsiliasi lease dan syarat timer server yang terbukti. Jika belum ada jalur tersebut, hentikan dengan state tersimpan, bukan start/submit ulang.

Ctrl+C/SIGTERM menghentikan wait dengan cepat, membersihkan renderer, flush usage dan journal, serta melepaskan lock. Tidak mengirim confirm/refuse sebagai efek samping penghentian. Sesi kedaluwarsa pada load/daftar dapat diperbarui otomatis menggunakan credential environment/file dengan batas satu percobaan sampai pembacaan berikutnya berhasil. Binding, cookie dan metadata dimuat ulang setelah login. Journal pending diperiksa sebelum login otomatis. Perubahan akun/UA saat lease aktif tetap menghentikan runner; start/confirm tidak direplay setelah login.

## Request dan retry

Pertahankan koneksi API AVISO: IPv4-first, keep-alive, cache DNS, kompresi, timeout, verifikasi TLS, progress elapsed dan usage yang sudah tersedia.

Client perlu menambahkan kebijakan replay berdasarkan **operasi**, bukan method HTTP saja. GET pembacaan daftar dapat diulang dengan aman sesuai batas retry; GET `/go/create-task-view.php` adalah start sehingga tidak boleh ikut kebijakan retry GET generik. POST start, confirm, dan operasi state lain juga tidak dikirim ulang otomatis setelah hasilnya ambigu.

| Kondisi | Kebijakan MVP |
| --- | --- |
| Daftar benar-benar kosong | Tunggu 20 detik lalu baca ulang; tidak dihitung sebagai kegagalan jaringan. |
| Cooldown server / HTTP 429 | Hormati waktu server atau `Retry-After`; jangan melakukan polling lebih cepat dari batas yang berlaku. |
| Gagal baca daftar sementara | Backoff terbatas dan interruptible; tampilkan sebab serta waktu retry. Pisahkan counter ini dari task kosong. |
| Start/confirm timeout | `outcome_unknown`; rekonsiliasi sebelum tindakan lanjutan. Tanpa status baca yang terbukti, hentikan. |
| Respons tidak dikenal | Simpan diagnostik tersanitasi dan hentikan setelah batas kecil yang jelas; bukan loop 20 detik tanpa batas. |
| Sesi berakhir saat load/daftar | Login ulang sekali dengan credential tersedia, baca ulang binding, dan jangan mengubah file credential. |
| Sesi berakhir saat lease aktif / CAPTCHA / interaksi wajib | Hentikan atau tandai unsupported dengan pesan server; jangan auto-login di tengah lease. |
| Task hilang sebelum start | Catat kondisi yang eksplisit dan perbarui daftar bila server membuktikan tidak ada start yang diterima. |

Kunjungan target memakai komponen terpisah dengan cookie jar kosong dan tanpa Authorization, sid, hash, atau Referer sensitif AVISO. Jangan melonggarkan pembatasan same-origin `Client` utama untuk seluruh domain. Redirect pada bridge AVISO dan perpindahan ke target dipisahkan secara eksplisit; respons start tidak diikuti ke domain lain dengan cookie/header akun.

Target hanya HTTP/HTTPS, redirect dan body dibatasi, serta resolusi alamat diperiksa pada setiap tujuan. URL lokal/private, skema nonweb, dan credential dalam URL ditolak. Koneksi target mempunyai batas pool sendiri; jangan membiarkan host iklan merusak pool API. Pilihan HEAD atau GET harus cocok dengan protokol yang divalidasi, bukan dipilih hanya demi menghemat byte.

Setiap request/hop/retry, termasuk kunjungan target, menyumbang usage `start` melalui tracker yang sama. Pembacaan body yang dihentikan dini harus menutup respons/koneksi dengan benar dan tetap menghitung byte yang diketahui. Overhead DNS/TCP/TLS tetap di luar estimasi HTTP seperti kontrak usage saat ini.

## Pesan server dan terminal

Pesan bahasa asli dari field `message`, teks `html`, atau body error yang dapat dikenali ditampilkan jelas. Jangan mengganti semua kegagalan menjadi pesan generik, menerjemahkan tanpa diminta, atau menyamakan HTTP 200 dengan task dibayar.

Sebelum tampil/log: redact credential, cookie, sid, token/hash, URL/query sensitif dan field sejenis; ubah HTML menjadi teks; hapus escape/control terminal; batasi panjang dengan penanda truncation. `code` balasan diperlakukan sebagai data. AVS tidak menjalankan `eval`, JavaScript server, atau instruksi yang terkandung dalam respons.

Diagnostik dapat memuat operation, HTTP status, klasifikasi hasil, pesan asli yang aman, dan konteks task yang tidak sensitif. Bila format debug diperlukan, gunakan JSONL privat dengan redaksi dan retensi terbatas. Istilah raw berarti isi pesan yang dipertahankan, bukan header/cookie atau seluruh respons autentikasi tanpa filter.

Contoh layout ilustratif, bukan hasil tugas live:

```text
Task: <id>  Type: surfing  Duration: 60s
[██████░░░░░░░░░░░░░░░░░░] 25%  00:15 / 01:00  remaining 00:45
Server: <pesan asli yang sudah disanitasi>
Task result: confirmed | rejected | unknown
Net usage: IN ... OUT ... TOTAL ...
```

Adopsi bar 24 blok referensi. Satu renderer menguasai baris aktif: spinner request dan timer bergantian melalui suspend/resume, tanpa newline per detik. Warna kualitas jaringan tetap memakai ambang yang sudah ada. Bar durasi tidak dipakai sebagai bukti server menerima task. Non-TTY menampilkan transisi penting saja; mode JSON tidak mengeluarkan ANSI/spinner.

Perbaikan `0.3.1`: kandidat views berdurasi 240 detik memperlihatkan halaman tambahan dengan tombol `btn__notice` dan query `btn_confirm_redirect=1`, sesudah instruksi umum. Adapter mengikuti transisi ini sekali sebelum mengekstrak lease. Pada `0.3.0`, baris kandidat/durasi tampil sebelum lease; mulai `0.3.1`, baris `Task` baru tampil setelah lease tervalidasi. Semua link lanjutan divalidasi terhadap origin AVISO, task ID dan tab ID; halaman berulang tidak menghasilkan loop start. Fixture sintetis mencakup durasi penuh 240 detik, delay awal dan guard 1 detik.

Ringkasan sesi: tipe, jumlah tugas dimulai, confirmed/rejected/unknown, jumlah empty-poll, lama berjalan, dan total usage. Nominal penghasilan hanya ditampilkan jika server memberikan nilai/receipt yang dapat diverifikasi. Jangan mengarang nominal dari reward daftar atau menambahnya hanya karena timer habis.

## Konfigurasi yang diusulkan

Default pada validator/config, dengan kompatibilitas config lama yang belum mempunyai section ini:

```toml
[tasks]
retry_empty_seconds = 20
```

Durasi tugas, token, URL target, dan credential tidak menjadi nilai konfigurasi tetap. Timeout/retry operasional lain bisa memakai setting HTTP yang sudah ada atau konstanta internal terlebih dahulu; jangan menambah banyak opsi sebelum protokolnya terbukti.

## Checkpoint dan kriteria keluar

| Tahap | Status | Kriteria keluar |
| --- | --- | --- |
| R0 — Scope dan referensi | Selesai | Dua tipe, filter views, tidak mengerjakan like/subscribe, UI referensi dan retry kosong 20 detik dipetakan. |
| R1 — Pemetaan baca/source | Selesai dalam batas pemeriksaan | Sesi aktif dan daftar diuji; header AJAX/JSON diuji; endpoint dan field didokumentasikan dengan bukti serta unknown. |
| R2 — Validasi protokol live terbatas | Dua sampel alur sukses terverifikasi; cabang lain masih terbuka | [Hasil uji ulang](task-probe-results.md): YouTube 1 detik dan surfing 10 detik memakai durasi penuh, delay awal situs, serta jeda akhir 1 detik. Server mengonfirmasi keduanya dan menyatakan reward 0.022/0.017 руб.; saldo tampilan juga meningkat. Surfing memakai URL tujuan langsung dari pembungkus `href.li`. Hasil satu sampel per tipe tidak mencakup semua subtype, challenge, cooldown, atau rekonsiliasi timeout. |
| R3 — Kontrak dan fixture | Tersedia untuk dua alur yang diamati | Fixture sintetis mencakup precheck, instruksi, metadata start, confirm serta penolakan. Nilai real akun/token tidak menjadi fixture. Hasil ambigu memblokir sesi berikutnya; rekonsiliasi server otomatis belum tersedia. |
| R4 — Kerangka runner offline | Source tersedia; diverifikasi dengan tes sintetis | Parser command eksklusif, adapter, journal, lease lock, timer monotonic, stop, dan retry kosong diuji tanpa task live. Catatan pending tidak diresume otomatis; override lokal memerlukan flag eksplisit setelah pemeriksaan server. |
| R5 — Integrasi dan UI | Source tersedia; diverifikasi dengan tes terkontrol | Client memakai retry per operasi; target tanpa cookie akun; progress satu baris, pesan aman, dan usage terintegrasi. Fixture dan server loopback memeriksa durasi, timeout, single-submit, redirect, serta stdout JSON. |
| R6 — Uji terbatas dan build | Menunggu R5 | Uji akun berizin dibatasi jumlah task, hasil server tidak ambigu, lalu build/smoke di GitHub Actions native AMD64/ARM64. Download dan cek checksum ARM64 setelah workflow sukses. Tidak ada build lokal. |

Tes offline yang diperlukan: variasi markup, views bercampur like/sub, field/token hilang, halaman login berkode 200, empty-poll lebih dari tiga kali, cooldown, timer penuh dan initial delay, interrupt, jam sistem berubah, isolasi cookie lintas-origin, mutating GET tanpa replay, timeout completion tanpa double-submit, state journal atomik, lease lock lintas proses, redaksi respons, serta stdout JSON yang bersih. Gunakan home/bin sementara dan server loopback; jangan memakai cookie/credential nyata sebagai fixture.

Source `0.3.0` dibuat setelah hasil probe dilaporkan dan pengguna mengizinkan implementasi, build Actions, pengunduhan ARM64 serta pemasangan lokal. Detail operasi dan keterbatasan tersedia pada README. Uji akun/task dari binary terpasang selanjutnya dilakukan pengguna; source checks dan smoke binary tidak memakai credential AVISO.
