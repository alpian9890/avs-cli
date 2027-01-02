# Analisis HTTP tugas AVISO

Tanggal: 2 Januari 2027. Tahap: analisis halaman dan JavaScript, tanpa implementasi runner atau pelaksanaan tugas. Ruang lingkup hanya YouTube views dan surfing website. Like, subscribe, penyelesaian tugas, kunjungan ke target iklan/video, dan pembayaran tidak dijalankan.

Dokumen ini mencatat fase baca/source awal. [Hasil probe tugas](task-probe-results.md) melaporkan probe awal beserta uji ulang yang kemudian memperoleh konfirmasi dan pesan reward pada satu sampel YouTube views serta satu sampel surfing. Source aplikasi belum dilanjutkan dengan implementasi runner.

## Hasil utama

Endpoint start dan konfirmasi ditemukan dari source yang dirujuk halaman aktif. Endpoint tersebut **belum diuji untuk memulai atau menyelesaikan tugas**. Pembacaan daftar tugas melalui sesi aktif berhasil, tetapi kedua halaman tetap mengirim HTML saat diminta sebagai JSON. Belum ada bukti bahwa seluruh alur dapat digantikan dengan HTTP touch dan timer lokal.

Rekomendasi sementara: HTTP untuk transport, parsing HTML terbatas untuk bootstrap daftar/metadata, dan parsing JSON untuk operasi yang memang memakai JSON. Keberhasilan HTTP-only menjadi gerbang validasi tersendiri sebelum runner dibuat. Tidak perlu browser untuk membaca daftar yang diuji; ini tidak membuktikan browser tidak diperlukan pada seluruh cabang tugas.

## Batas dan bukti

- Request live dibatasi pada autentikasi akun yang diizinkan, halaman daftar, dan aset JavaScript AVISO. Tidak ada request start, confirm, refuse, atau interval-click yang dikirim.
- Sesi lama ternyata tidak aktif. Autentikasi ulang memakai credential environment berhasil tanpa kode email; nilai credential dan identitas akun tidak dicantumkan.
- Snapshot HTML autentikasi disimpan sementara secara privat untuk inspeksi. Dokumen ini hanya menyimpan struktur, nama field, pengukuran, dan identitas sumber, tanpa ID tugas aktual, target URL, cookie, sid, hash pengguna, atau token.
- Static analysis tidak menjalankan JavaScript, worker, `eval`, WebSocket, atau target tugas. Semua pernyataan mengenai operasi mutasi di bawah berasal dari source, bukan keberhasilan eksekusi.
- Informasi bertanda observasi hanya berlaku pada sumber dan request yang diperiksa. Endpoint JSON lain atau cabang yang tidak terlihat tidak dinyatakan tidak ada.

| ID | Pengamatan | Jenis bukti |
| --- | --- | --- |
| T01 | Cookie/metadata yang ada belum membuktikan login: halaman YouTube menampilkan form login pada HTTP 200, sedangkan surfing berpindah ke `/login`. | Request live sebelum autentikasi ulang. |
| T02 | Setelah autentikasi ulang terverifikasi, kedua URL daftar mengembalikan HTTP 200 dan struktur tugas. | Request live, sesi aktif. |
| T03 | Sampel GET normal menerima sekitar 43.481 byte HTTP masuk untuk kedua halaman bersama; body terdekompresi masing-masing 333.894 dan 157.255 byte. | Pengukuran satu sampel; bukan batas tetap atau benchmark. |
| T04 | GET kedua halaman dengan `Accept: application/json` dan `X-Requested-With: XMLHttpRequest` tetap menghasilkan `text/html;charset=UTF-8`, bukan JSON. | Request live tambahan; ukuran daftar berubah antar-request. |
| T05 | Bootstrap YouTube mempunyai 45 blok views pada sampel dan handler like yang terpisah. Field views mempunyai ID DOM untuk report, hash, video, dan timer. | Inspeksi struktur HTML privat; jumlah berubah sesuai ketersediaan. |
| T06 | Start views membuka `/go/create-task-view.php` melalui GET. Handler juga memanggil device check dan pemindaian client sebelum membuka tab. | `work-youtube/view.js`, fungsi `start_youtube_new`. |
| T07 | Setelah alur start, pesan antar-tab memperbarui report/hash/video/timer dan URL tugas. Nilai bootstrap tidak boleh dianggap sebagai lease final. | `channelDirectCampaign.onmessage` dalam `work-youtube/view.js`. |
| T08 | Pemeriksaan views menggunakan POST JSON-response pada `/ajax/earnings/ajax-youtube-external.php`; handler membaca `error`, `html`, dan `code`. | Source `viewCheckDirect`; belum ada respons completion live. |
| T09 | Surfing start mengirim form POST ke `/ajax/earnings/ajax-serf.php`; konfirmasinya terpisah di `/ajax/earnings/serf_status.php`. | Modul lazy-loaded `start_surfing.js` dan `ajax_utils.js`. |
| T10 | Konfirmasi surfing memeriksa `success` dan menampilkan `message`; kode JavaScript tambahan dapat hadir dalam `code`. | Source `confirm_surfing.js`; belum diuji live. |
| T11 | Kedua UI mengatur pause/resume timer berdasarkan state tab/fokus. Worker yang dipilih memakai deadline dan pesan lokal. | Source view/surf UI serta dua worker timer; bukan observasi browser berjalan. |
| T12 | YouTube mempunyai pencatatan interval klik tersendiri; keharusan server atas metadata ini belum diketahui. | Source `intervalView.js`; endpoint pencatat tidak dipanggil. |

## Peta endpoint

`complete_task` sebaiknya menjadi nama operasi internal AVS. Tidak ditemukan endpoint AVISO literal bernama `complete_task` pada sumber yang diperiksa.

| Jenis / operasi | Method dan path | Parameter yang terlihat | Respons / status bukti |
| --- | --- | --- | --- |
| Daftar views | `GET /tasks-youtube` | Tidak diperlukan parameter pada request yang diuji. | HTML terverifikasi live, termasuk pada negosiasi AJAX/JSON. |
| Start views | `GET /go/create-task-view.php` | `id`, `tabId`; UI juga dapat menambahkan `show_popup_for_cookie`, `show-notify`, dan opsi alur yang bersyarat. | Membuka alur task; format start, redirect, dan token final belum diobservasi. GET ini berpotensi mengubah state. |
| Confirm/check views | `POST /ajax/earnings/ajax-youtube-external.php` | `task_id`, `report_id`, `video_id`, `timer`, `hash`, `sid`. | Client situs meminta JSON; handler memakai `error`, `html`, `code`. Belum dikirim pada analisis. |
| Operasi YouTube lain | `POST /ajax/earnings/ajax-youtube.php` | Handler generik: `id`, `hash`, `func`; refusal views memakai `func=refuse_to_execute`, `report_id`, `task_id`. | Keberadaan handler tidak membuktikan endpoint ini mengembalikan daftar tugas JSON. Refusal tidak dijalankan. |
| Pencatatan interval klik | `POST /ajax/intervalView.php` | `createIntervalView`, `campaign_id`, `type_work`, koordinat klik, `view_it`, `time`. | Client situs mengharapkan JSON. Kebutuhan dan pengaruhnya belum terverifikasi; tidak dipalsukan atau dikirim. |
| Daftar surfing | `GET /tasks-surf` | Tidak diperlukan parameter pada request yang diuji. | HTML terverifikasi live, termasuk pada negosiasi AJAX/JSON. |
| Start surfing | `POST /ajax/earnings/ajax-serf.php` | `id`, `hash`, `func=go-serf`, `auto_redirect=true`, `tabId`. | Submit form ke tab lain. Respons start dan batas redirect masih perlu observasi terkontrol. |
| Confirm surfing | `POST /ajax/earnings/serf_status.php` | `id`, `func=confirm-serf`, `hash` dari `window.hash_users`, serta `tabId` bila tersedia. | Handler AJAX meminta JSON dan memeriksa `success` serta `message`. Belum dikirim. |
| Refuse surfing | `POST /ajax/earnings/serf_status.php` | `id`, `func=refuse-serf`, `hash`, dan kemungkinan `tabId`. | Ditemukan dari source; bukan operasi yang perlu dijalankan ketika memfilter jenis tugas lokal. |

Hash dan sid di atas diperlakukan sebagai nilai opaque dari sesi/alur server. Analisis ini tidak mencari kelemahan, membuat pengganti, atau memecahkan mekanisme validasinya.

## Struktur daftar dan timer

YouTube views dikenali dari blok `ads-link-<id>` dan handler `start_youtube_new`, bukan dari keberadaan kata YouTube saja. Hidden field yang diamati: `ads_report_id_<id>`, `ads_hash_<id>`, `ads_video_id_<id>`, dan `ads_timer_<id>`. Nilai tidak disalin ke laporan. Sampel timer numerik beragam, 1–240 detik; jangan mengunci durasi ke angka contoh.

Alur start kemudian mengirim data antar-tab dengan key `reportId`, `taskId`, `hash`, `videoId`, `timer`, `tabId`, dan `query`. Report/hash pada halaman awal belum membuktikan tugas telah dimulai; runner harus memperoleh hasil start yang terikat pada tugas dan sesi yang benar.

Source views mempunyai delay awal bernilai 3.000 milidetik sebelum countdown, serta perhitungan batas akhir yang pada jalur tertentu menambah margin satu detik. Kondisi fokus/visibilitas juga memengaruhi pause/resume. Nilai ini adalah perilaku client yang terlihat, bukan spesifikasi lengkap server. Durasi tugas tidak boleh dipotong untuk mengompensasi delay tersebut.

Surfing mempunyai tombol `.start-surfing-btn`, `.confirm-surfing-btn`, `.refuse-surfing-btn`, serta atribut `data-surfing-id`, `data-hash`, `data-timer`, dan `data-url`. Sampel memuat 16 kandidat dan durasi 10–60 detik. URL dan hash tidak dicantumkan. Timer/URL setelah start tetap harus divalidasi terhadap hasil server, bukan hanya atribut daftar.

Pada source surfing, tab daftar yang aktif/terlihat mem-pause timer; ketika tab tersebut tidak aktif timer dapat berjalan. Source YouTube juga menyelaraskan fokus/visibilitas dengan worker. Mengabaikan seluruh state ini belum terbukti setara dengan alur situs. Dua worker timer yang diperiksa tidak menunjukkan pemanggilan langsung `fetch`, `XMLHttpRequest`, atau `WebSocket`; hal itu tidak membuktikan seluruh proses bebas heartbeat atau pemeriksaan tambahan pada halaman start.

Tidak ada bukti bahwa GET/HEAD ke halaman video merupakan pemutaran YouTube. Dokumentasi [YouTube IFrame Player API](https://developers.google.com/youtube/iframe_api_reference) membedakan state pemutaran dan waktu video. Source AVISO yang diperiksa saat ini memakai alur views eksternal/antar-tab; dokumentasi tersebut tidak membuktikan AVISO memakai IFrame API pada cabang ini. Keberhasilan HTTP touch hanya membuktikan request HTTP, sedangkan penerimaan tugas dan pembayaran harus dibuktikan oleh hasil AVISO.

## Temuan referensi seofast

Referensi ditinjau sebagai source lokal, tanpa menjalankan runner atau request:

| Perilaku source | Lokasi | Keputusan rancangan AVS |
| --- | --- | --- |
| `start` default WebApp berbeda dari jalur `--web` legacy. | `src/seofast/cli/start.py:107`, `:864`; `services/webapp.py:610`. | Ambil pola runner, bukan menyalin endpoint atau menganggap kontrak layanan identik. |
| HTTP touch terpisah dari API; HEAD lalu fallback GET terbatas pada kondisi tertentu, tanpa cookie akun. | `src/seofast/client.py:1106`. | Pemisahan cookie dipertahankan. Pilihan HEAD/GET AVISO menunggu kontrak kunjungan; HEAD tidak otomatis setara dengan membuka situs. |
| Durasi penuh dan touch dapat berjalan bersamaan. | `services/youtube.py:139`; `services/webapp.py:732`; `tests/test_youtube.py:210`, `:292`. | Pertahankan durasi penuh. Titik awal timer AVISO harus berdasarkan hasil start yang terbukti. |
| Empty/search dipoll terus setiap 20 detik; error tak dikenal dibatasi. | `cli/start.py:1429`, `:1576`; `tests/test_runner_waiting.py:69`. | Adopsi retry kosong 20 detik, pisahkan dari retry error atau completion. |
| Progress bar 24 blok, persentase/sisa waktu, suspend spinner. | `utils/console.py:50`, `:81`; `cli/start.py:626`. | Adopsi tampilan dengan satu pemilik baris terminal. |
| Lease flock dan penghentian interruptible. | `services/runner_process.py:30`; `cli/start.py:253`. | Satu runner untuk akun/direktori data dan stop yang tidak mempercepat completion. |
| Pending state terutama untuk keputusan manual, bukan journal lengkap semua views. | `services/pending_task.py:116`, `:232`. | AVS membutuhkan journal tugas aktif dan state hasil submit yang belum diketahui. |

Retry umum GET/POST pada referensi tidak langsung cocok untuk operasi mutasi AVISO. HTTP touch referensi juga dapat gagal tanpa menghentikan alur watch; AVS harus menentukan keberhasilan tahap kunjungan sesuai kontrak yang diuji. Fitur raw referensi tidak mencakup redaksi rahasia, sehingga tidak disalin begitu saja.

## Ketidakpastian yang harus ditutup

1. Bentuk respons start views dan surfing, rantai redirect, masa berlaku lease, dan sumber nilai final untuk konfirmasi.
2. Apakah ada jalur daftar JSON yang didukung di luar halaman/script yang diperiksa; sejauh ini dua URL daftar tetap HTML.
3. Persyaratan nyata device check, tab state, interval klik, notifikasi, heartbeat, atau bukti pemutaran/kunjungan di sisi server.
4. Apakah target menerima kunjungan ringan, serta apakah HEAD atau GET dengan pembatasan body memenuhi protokol tugas.
5. Respons konfirmasi sukses/gagal yang nyata, penanda pembayaran, cooldown/no-task, dan arti field yang belum terlihat.
6. Cara rekonsiliasi aman setelah timeout start/confirm. Nama `serf_status.php` sendiri bukan bukti ada operasi status baca yang idempoten.
7. Perilaku HTTP 429/`Retry-After`, sesi kedaluwarsa, CAPTCHA, dan tugas hilang ketika dipilih. Tidak ada cabang ini yang sengaja dipicu.

## Identitas sumber dan batas REA

Sumber primer publik: [views](https://aviso.bz/statica/js/work-youtube/view.js?v=1237.1796914403), [YouTube common](https://aviso.bz/statica/js/work-youtube.js?v=1237), [interval view](https://aviso.bz/statica/js/intervalView.js?v=1237), [surf index](https://aviso.bz/statica/js/surf/index.js?v=1237), [surf start](https://aviso.bz/statica/js/surf/start_surfing.js?v=1237), [surf AJAX](https://aviso.bz/statica/js/surf/ajax_utils.js?v=1237), dan [surf confirm](https://aviso.bz/statica/js/surf/confirm_surfing.js?v=1237).

| Sumber | SHA-256 snapshot |
| --- | --- |
| `work-youtube/view.js` | `3c7669e824b8402a3e0634446068782a8cec106fe6c3dc1565fec6e998f019d9` |
| `work-youtube.js` | `480173a58f25d0dae7f4113fe0088d061bfb546ae053dd3b03b1a08318025f8e` |
| `surf/start_surfing.js` | `00f75f42aeee4a75f095194cddadac4a2f17411db735b03f63ea0304514b6d88` |
| `surf/ajax_utils.js` | `01e47c6edf10c986895dfd254411f2548bbcf2a47628452e7ec4a6be7fbb49f8` |
| `surf/confirm_surfing.js` | `6c56fef7ae0c45dfa38f2cb505fb01f313a3193063d4e3dd58b3fabae5299026` |

REA parent Evidence pertama: `ev_247f5ecadc7fc8635f4f60ba0161028e41d642afb69f27d32a3ebcc335c5872e`. Tujuh file dipilih dari inventori 13 file saat analisis. Parent kedua: `ev_e25bec28da834e7ae33631ea9e6c467e35f8e8c32f610440dc359f9d6e2f3245`, empat modul surfing dipilih dari inventori 14 file pada subdirektori surfing.

Kedua pemeriksaan mem-parse source tanpa menjalankannya; graph bersifat parsial. Ekstraksi route otomatis pada parent pertama menghasilkan nol kandidat dan tidak menjadi bukti endpoint tidak ada: pemanggilan jQuery/dinamis diperiksa langsung pada source. Pemetaan endpoint dan field pada laporan ini didukung oleh lokasi source tersebut; REA tidak mengamati request start/confirm berjalan. Script publik tambahan dan worker diperiksa terpisah, bukan diklaim termasuk semua dalam graph awal.

Sesudah inspeksi, empat snapshot HTML mentah telah dihapus. Dua puluh file JavaScript publik beserta manifest/hash dan catatan ruang lingkup dipertahankan di direktori penelitian privat `/tmp/avs-task-analysis-20270102-4v2f1_ke/`, di luar repository. Cookie tetap hanya pada store sesi aplikasi yang berizin privat; tidak disalin ke dokumen atau source.

Rancangan dan checkpoint berikutnya ada pada [plan task runner](task-runner-plan.md).
