# Hasil probe tugas AVISO

Tanggal: 2 Januari 2027. Tahap: probe protokol terbatas sesudah analisis source. Tidak ada implementasi command `avs start`, perubahan source aplikasi, build, atau push pada tahap ini.

## Verifikasi perbaikan `0.3.1`

Sesudah implementasi `0.3.0`, laporan pengguna pada tugas views 240 detik
direproduksi: sesudah instruksi umum, AVISO memberikan halaman persetujuan durasi
dengan link `btn__notice` dan `btn_confirm_redirect=1`. Respons tersebut belum
memuat `channel_send_direct`/metadata lease. Adapter lama berhenti pada tahap ini;
durasi yang sudah tampil berasal dari daftar kandidat, bukan hasil start final.

Adapter yang diperbaiki mengikuti link sesuai task/tab dan origin yang sama,
sekali, lalu menerima lease. Pengujian nyata dibatasi satu kandidat 240 detik
lain karena kandidat laporan awal sudah tidak tersedia pada pembacaan terbaru.
HTTP touch berhasil, delay awal situs 3 detik dipertahankan, timer utama terukur
**240,001118 detik**, dan guard konfirmasi **1,000879 detik**. Satu POST konfirmasi
mendapat HTTP 200 dengan `error: false`; pesan server menyatakan reward
**0.194 руб.** Ini hasil satu sampel, bukan jaminan seluruh tugas/alur didukung.

Pemeriksaan hasil juga menemukan nilai cookie preferensi UI yang pendek ikut
menyamarkan digit nominal. `0.3.1` mengecualikan preferensi publik tersebut dari
daftar rahasia autentikasi dan mengekstrak reward numerik sebelum penyamaran
pesan. Cookie autentikasi dan credential tetap dirahasiakan. Respons asli
dipakai untuk validasi privat, tidak disalin ke repository.

Journal gagal lama dicadangkan lalu diarsipkan secara lokal. Reward sampel baru
tidak diatribusikan kepada tugas lama, dan tidak ada konfirmasi yang dikirim
untuk tugas lama. Bukti privat berada di `/tmp/avs-031-240s-test-ee0bvxy9/`.

## Hasil terbaru — uji ulang sesuai durasi asli

Uji ulang dilakukan atas arahan pengguna: YouTube views lebih dahulu, kemudian surfing. Masing-masing memakai satu kandidat. Nilai durasi halaman cocok dengan timer pada respons start untuk kedua sampel. Pesan instruksi umum tidak digunakan sebagai timer.

| Sampel | Durasi halaman / respons start | Delay awal situs | Jeda sesudah durasi | Respons confirm | Reward menurut pesan server |
| --- | --- | --- | --- | --- | --- |
| YouTube views | 1 / 1 detik | 3 detik | 1 detik | HTTP 200, `error: false` | `0.022 руб.` |
| Surfing | 10 / 10 detik | 3 detik | 1 detik | HTTP 200, `success: true` | `0.017 руб.` |

Kedua request confirm dikirim satu kali. Waktu diukur dengan clock monotonic setelah HTTP touch: YouTube menunggu 4,000210 detik untuk durasi + delay awal, lalu 1,000191 detik untuk jeda akhir; surfing menunggu 13,000195 detik, lalu 1,000174 detik. Tidak ada pengurangan durasi.

Pesan server YouTube setelah HTML diubah menjadi teks dan whitespace dirapikan:

```text
Задача выполнена. На ваш счет начислено 0.022 руб.
```

Pesan server surfing dengan pemrosesan teks yang sama:

```text
Задача выполнена. На ваш счет начислено 0.017 руб.
```

Total yang dinyatakan pada pesan server adalah **0.039 руб.** Tampilan saldo utama, yang dibaca dengan dua angka desimal, naik **0.04 руб.** dari sebelum YouTube hingga setelah surfing. Pembacaan tepat sesudah confirm YouTube belum menunjukkan perubahan; pembacaan berikutnya naik 0.02 руб., lalu pembacaan sesudah surfing naik lagi 0.02 руб. Presisi tampilan saldo berbeda dari presisi reward di pesan server.

### Observasi alur YouTube

Precheck resource IFrame API menghasilkan HTTP 200. Halaman instruksi memberikan cookie preferensi `show_instruction_view` dan link mulai yang nyata. Probe menerapkan nilai cookie yang diberikan halaman dan mengikuti link itu sebagai tahap protokol, tanpa menjalankan JavaScript. Ini transisi setelah instruksi, bukan replay start setelah timeout.

Respons sesudah link mulai memberikan metadata `reportId`, `taskId`, `hash`, `videoId`, `timer`, `tabId`, dan `query`. Timer spesifik tugas bernilai 1 detik, sesuai halaman. Nilai opaque hanya dipakai dalam sesi probe privat.

HTTP touch target mendapat HTTP 200. Setelah timer penuh, delay awal client situs, dan jeda akhir 1 detik, satu POST ke `/ajax/earnings/ajax-youtube-external.php` menghasilkan JSON dengan key `code`, `error`, dan `html`; `error` bernilai `false`. Kode pada respons tidak dieksekusi. Header respons tetap `text/html; charset=UTF-8` meskipun body dapat diparse sebagai JSON.

### Observasi alur surfing

Respons start memberi timer 10 detik dan delay awal 3.000 milidetik. URL tujuan akhir tersedia di dalam pembungkus `href.li`; probe memakai URL itu langsung, sebagaimana diminta pengguna, tanpa mengirim request ke `href.li` pada putaran ini.

Tujuan memakai `http://`, lalu mengembalikan HTTP 301 ke HTTPS. Request HTTPS berikutnya menghasilkan HTTP 200. Kunjungan tidak membawa cookie atau Authorization AVISO; body yang dibaca dibatasi 1.024 byte. Validasi lokal awal pada helper sempat belum mendukung skema HTTP, tetapi belum mengirim request ke target. Dukungan kunjungan HTTP ditambahkan hanya pada helper sementara; lease yang sama diteruskan tanpa mengirim ulang start.

Sesudah durasi dan jeda penuh, satu POST dengan `func=confirm-serf` ke `/ajax/earnings/serf_status.php` menghasilkan JSON `success: true` dan pesan reward di atas. Tugas tidak dibatalkan karena konfirmasinya diterima.

### Batas kesimpulan uji ulang

Alur HTTP-only memperoleh konfirmasi dan pesan reward AVISO pada **satu sampel per tipe**. Ini tidak membuktikan semua tugas, seluruh subtype views, CAPTCHA, cooldown, sesi kedaluwarsa, atau pemulihan timeout memiliki perilaku yang sama. Probe hanya melakukan HTTP touch halaman dan membaca resource JavaScript sebagai data; tidak mentransfer media video atau membuktikan pencatatan view oleh YouTube.

Jurnal putaran uji ulang berada di `/tmp/avs-task-probe-20270102-r3/`. Ringkasan tersanitasi ada pada `sanitized-results.json`, sedangkan respons mentah/token tetap privat. Source aplikasi dan binary tetap tidak berubah. Sesuai arahan pengguna, pekerjaan berhenti pada pelaporan hasil, sebelum desain logika lanjutan dan implementasi.

## Ringkasan probe awal — sebelum uji ulang

| Tipe | Hasil yang dibuktikan | Batas probe |
| --- | --- | --- |
| Surfing | Start diterima sebagai HTML yang membawa metadata timer/redirect. Kunjungan redirector ditolak HTTP 403. Pembatalan melalui operasi normal AVISO berhasil. | Konfirmasi selesai tidak dikirim karena kunjungan tidak berhasil. |
| YouTube views | Ada precheck akses resource IFrame API, kemudian halaman instruksi umum. Angka 10 detik pada instruksi merupakan template menurut pengujian pengguna, bukan durasi per tugas. | Probe dihentikan pada instruksi; alur start berikutnya dan completion belum diuji. |

Hasil probe awal di bawah belum membuktikan alur HTTP-only start–visit–complete. Batas ini kemudian dilengkapi oleh hasil uji ulang di atas. Catatan awal dipertahankan sebagai riwayat observasi, bukan status terbaru.

## Ruang lingkup dan pencatatan

- Menggunakan akun yang sudah diizinkan, melalui salinan sesi/config privat pada direktori sementara. Sesi lama sudah tidak aktif; login pada salinan sesi berhasil tanpa verifikasi email tambahan.
- Satu kandidat dipilih per tipe. Tidak ada like/subscribe, pengiriman metadata klik palsu, CAPTCHA solving, perubahan timer, atau eksekusi JavaScript balasan.
- Request state dicatat sebelum dikirim. Tidak ada replay otomatis setelah timeout atau pengiriman confirm berulang.
- Cookie/Authorization AVISO tidak dibawa ke redirector surfing atau resource YouTube.
- Durasi awal pada daftar diperlakukan sebagai indikasi, bukan otoritas durasi final.
- Nilai account/task ID, credential, cookie, sid, hash, token, dan URL target lengkap tidak dicantumkan dalam laporan ini.

## Surfing

### 1. Start

`POST /ajax/earnings/ajax-serf.php`, dengan operasi `func=go-serf`, mengembalikan HTTP 200 dan Content-Type `text/html; charset=UTF-8`.

Respons bukan JSON. Halamannya mempunyai metadata untuk `BroadcastChannel` `channel_send_surf` dan redirect ke target. Key payload yang diamati: `reportId`, `taskId`, `timer`, `description`, `url`, `tabId`, dan `startDelayMs`. Respons sampel memberikan `timer=10` detik serta `startDelayMs=3000` milidetik.

Pesan tampilan server: `Перенаправление на сайт...`.

### 2. Kunjungan target

Satu GET tanpa cookie/Authorization akun dikirim ke **`https://href.li/?<URL-tujuan>`**, redirector pada URL yang diberikan server. Hasilnya HTTP **403**, Content-Type `text/html`. Maksimal 1.024 byte body dibaca. Respons 403 diterima pada request ke host `href.li`, bukan `aviso.bz`; host tujuan akhir belum dihubungi karena tidak ada redirect lanjutan yang berhasil diamati.

Probe berhenti sebelum countdown dan konfirmasi. Tidak ada request `func=confirm-serf` yang dikirim. Karena kunjungan gagal, probe tidak mengklaim tugas selesai atau dibayar. HTTP 403 pada sampel ini juga tidak membuktikan semua target surfing selalu ditolak dari lingkungan ini.

### 3. Pembatalan normal

Untuk melepas tugas percobaan, dikirim satu `POST /ajax/earnings/serf_status.php` dengan `func=refuse-serf` dan metadata sesi/task yang tersedia.

Server mengembalikan HTTP 200, header Content-Type `text/html; charset=UTF-8`, tetapi body dapat diparse sebagai JSON:

```json
{"success": true, "message": "Вы отказались от выполнения"}
```

Artinya tugas dibatalkan. Ini respons pembatalan yang nyata, bukan respons keberhasilan penyelesaian tugas. Tidak ada klaim kredit atau pembayaran.

## YouTube views

### 1. Precheck sebelum alur start

GET pertama ke `/go/create-task-view.php` mengembalikan HTTP 200 HTML yang memuat konfigurasi `window.YT_CHECK` dan `/statica/js/check-work-youtube.js`.

Script tersebut mencoba memuat resource `https://www.youtube.com/iframe_api`. Pada alur client, keberhasilan pemuatan meneruskan halaman yang sama dengan parameter `yt_checked=1`. Probe tidak langsung menambahkan parameter itu tanpa memeriksa resource.

GET ke resource IFrame API menghasilkan HTTP 200, `text/javascript; charset=utf-8`, sebanyak 993 byte. Request tidak membawa cookie AVISO. Resource dibaca sebagai data; script tidak dieksekusi dan tidak ada video/media yang diputar. Keberhasilan request resource ini bukan bukti player browser berhasil berjalan.

### 2. Halaman instruksi

Tahap lanjutan URL yang sama dengan parameter precheck mengembalikan HTTP 200 HTML berupa instruksi. Pesan utama server:

> Откройте YouTube-видео и посмотрите не менее 10 секунд.

Halaman juga menampilkan instruksi memulai video, melewati iklan, kembali ke AVISO, kemudian mengonfirmasi. Teks instruksi itu sendiri bukan bukti adanya pemeriksaan playback tertentu di sisi server.

Kandidat probe mempunyai nilai timer per tugas 1 detik. Probe sempat menafsirkan angka 10 pada instruksi sebagai batas minimum dan berhenti sebelum tahap start berikutnya. **Interpretasi tersebut dikoreksi:** pengguna menguji tugas berdurasi 1 dan 15 detik secara langsung, dan kedua tugas tetap menampilkan instruksi 10 detik yang sama. Pengamatan dua tugas ini berasal dari pengguna, bukan dari eksekusi probe.

Durasi mengikuti nilai tugas yang sebenarnya pada halaman tugas. Angka 10 dalam template tidak menggantikan durasi 1 atau 15 detik, tidak menjadi tambahan minimum, dan tidak membuktikan bahwa nilai timer halaman salah. Respons start yang memuat timer spesifik tetap perlu diamati untuk melengkapi pemetaan alur.

### 3. Titik berhenti dan pemeriksaan baca

Probe berhenti pada halaman instruksi akibat interpretasi di atas. Tidak menekan aksi lanjut, mengirim confirm, atau menjalankan refusal dengan report ID yang belum diperoleh. Keputusan berhenti ini tidak boleh dijadikan bukti bahwa HTTP-only pasti tidak didukung atau bahwa setiap tugas harus berjalan minimal 10 detik.

GET baca ulang `/tasks-youtube` berhasil. Pada struktur pending yang diamati, terdapat nol tabel views pending dan kandidat yang dipilih tidak ada pada bagian pending tersebut. Ini bukti tampilan halaman saat pemeriksaan, bukan klaim akses langsung ke seluruh state database server.

## Respons dan kondisi yang belum diperoleh pada probe awal

1. Respons completion sukses/gagal yang sah untuk surfing maupun YouTube views.
2. Bukti kredit/receipt setelah penyelesaian tugas.
3. Lease final YouTube sesudah aksi mulai dari halaman instruksi, termasuk durasi final, report ID, hash, target dan expiry.
4. Syarat penyelesaian YouTube yang benar-benar diperiksa server setelah mengikuti durasi per tugas; teks template tidak cukup untuk menyimpulkan adanya pemeriksaan tertentu.
5. Perilaku target surfing lain, cooldown/no-task nyata, dan rekonsiliasi timeout completion.

## Keadaan akhir probe awal

- Surfing: kunjungan ditolak, pembatalan dikonfirmasi `success=true`.
- YouTube views: berhenti pada instruksi akibat interpretasi yang kemudian dikoreksi; confirm tidak dikirim dan tahap start berikutnya belum diamati.
- Jumlah request completion: **0**.
- Source aplikasi, konfigurasi project, workflow, dan binary tidak diubah. Hasil ini dilaporkan terlebih dahulu untuk pembahasan desain selanjutnya.

Bukti mentah dan jurnal probe disimpan di `/tmp/avs-task-probe-20270102-r2/`, direktori `0700` dengan file sensitif `0600`, di luar repository. Helper probe sementara berada di `/tmp/`, bukan bagian source aplikasi. Dokumen ini hanya memuat hasil yang disanitasi.
