---
level: 3
kategori_utama: "Pendapatan"
hierarki:
  l1_kode: "4"
  l1_nama: "Pendapatan"
  l2_kode: "41"
  l2_nama: "PAD"
  l3_kode: null
  l3_nama: null
nilai_di_basis_data: "414. Lain-Lain PAD yang Sah"
kode_unik: "4.41.414"
status_definisi: "implisit"
kualitas_data:
  kelengkapan_sumber: "sedang"
  konsistensi: "tinggi"
---

## 1) Ringkasan 3 kalimat (maks)

“Lain-Lain PAD yang Sah” adalah kelompok residual PAD yang menampung penerimaan selain pajak daerah, retribusi, dan hasil pengelolaan kekayaan daerah yang dipisahkan, mencakup antara lain hasil penjualan/pemanfaatan BMD, jasa giro, bunga, denda, komisi/potongan, pengembalian, dan pendapatan BLUD. PP 12/2019 memberikan daftar dasar objek; Permendagri 15/2024 memperbarui/merinci objek dan mengaktifkan beberapa objek baru seperti Pungutan bagi Wisatawan Asing, hasil pengelolaan Dana Abadi Daerah (DAD), dan hasil pengelolaan Dana Cadangan. Pada pemetaan kueri, istilah seperti “jasa giro”, “denda keterlambatan”, “selisih kurs”, “komisi”, “pengembalian”, “BLUD”, atau “pungutan wisatawan asing” diarahkan ke akun 414.

## 2) Daftar Sumber (beri ID)

- [S1] PP_12_2019 (Pengelolaan Keuangan Daerah)
- [S2] PERMENDAGRI_15_2024 (Pedoman Penyusunan APBD) — pembatasan/penambahan kategori

## 3) Kutipan Verbatim per Sumber

**[S1] PP_12_2019 — Pasal 31 ayat (4)**

> Lain-lain pendapatan asli Daerah yang sah sebagaimana dimaksud pada ayat (1) huruf d terdiri atas:  
> a. hasil penjualan BMD yang tidak dipisahkan;  
> b. hasil pemanfaatan BMD yang tidak dipisahkan;  
> c. hasil kerja sama daerah;  
> d. jasa giro;  
> e. hasil pengelolaan dana bergulir;  
> f. pendapatan bunga;  
> g. penerimaan atas tuntutan ganti kerugian Keuangan Daerah;  
> h. penerimaan komisi, potongan, atau bentuk lain sebagai akibat penjualan, tukar-menukar, hibah, asuransi, dan/atau pengadaan barang dan jasa termasuk penerimaan atau penerimaan lain sebagai akibat penyimpanan uang pada bank, penerimaan dari hasil pemanfaatan barang daerah atau dari kegiatan lainnya merupakan Pendapatan Daerah;  
> i. penerimaan keuntungan dari selisih nilai tukar rupiah terhadap mata uang asing;  
> j. pendapatan denda atas keterlambatan pelaksanaan pekerjaan;  
> k. pendapatan denda pajak daerah;  
> l. pendapatan denda retribusi daerah;  
> m. pendapatan hasil eksekusi atas jaminan;  
> n. pendapatan dari pengembalian;  
> o. pendapatan dari BLUD; dan  
> p. pendapatan lainnya sesuai dengan ketentuan peraturan perundang-undangan.

**[S2] PERMENDAGRI_15_2024 — hal. 33–35 (kerangka & objek yang diaktifkan)**

> a. Lain-lain PAD yang sah merupakan penerimaan daerah selain pajak daerah, retribusi daerah, dan hasil pengelolaan kekayaan daerah yang dipisahkan.  
> b. Lain-lain PAD yang sah diurai kedalam objek yang terdiri atas: […]  
> 24. Pungutan Bagi Wisatawan Asing\*\*  
> 25. Hasil Pengelolaan DAD**  
> 26. Hasil Pengelolaan Dana Cadangan\*\*  
> keterangan: \*\* = kodefikasi dan nomenklatur yang diaktifkan.

**[S2] PERMENDAGRI_15_2024 — hal. 34–35 (penjelasan penambahan tertentu)**

> 1. Pungutan bagi Wisatawan Asing merupakan sumber pendanaan yang diterima Provinsi Bali selain pendanaan sesuai dengan ketentuan peraturan perundang-undangan yang berdasarkan Pasal 8 ayat (3) huruf (a) Undang-Undang Nomor 15 Tahun 2023 tentang Provinsi Bali.
> 2. Hasil pengelolaan DAD:  
>    a) merupakan sumber penerimaan dari pengelolaan Dana Abadi yang diinvestasikan bebas dari risiko penerimaan yang dikelola oleh BUD atau BLUD serta menjadi pendapatan daerah berdasarkan Pasal 165 ayat (3) Undang-Undang Nomor 1 Tahun 2022;  
>    b) hasil pengelolaan DAD dimanfaatkan untuk meningkatkan dan/atau memperluas pelayanan publik yang menjadi prioritas daerah; […]

## 4) Ringkasan Terkait (bukan definisi langsung)

Objek 414 bersifat heterogen; untuk analitik biasanya dikelompokkan dalam klaster: BMD (penjualan/pemanfaatan/denda pemanfaatan), jasa keuangan (jasa giro, bunga, selisih kurs), sanksi/denda (keterlambatan, pajak, retribusi, pelanggaran Perda—jika diatur), komisi/potongan, BLUD, pengembalian/tuntutan ganti rugi, serta objek khusus yang diaktifkan (PWA Bali, hasil pengelolaan DAD/Dana Cadangan). Kueri publik seperti “pendapatan jasa giro”, “denda keterlambatan proyek”, “selisih kurs”, “pendapatan BLUD”, atau “pungutan wisatawan asing Bali” dipetakan ke 414. Untuk PWA dan DAD, hasilnya sangat spesifik wilayah/kondisi sehingga perlu filter lokasi/tahun dan merujuk regulasi pelaksana daerah.

## 5) Ketentuan & Pengecualian (jika ada)

- Klasifikasi 414 dipakai hanya bila penerimaan bukan pajak, bukan retribusi, dan bukan hasil kekayaan daerah yang dipisahkan; jika memenuhi salah satu dari tiga kategori tersebut, jangan catat di 414.
- Objek bertanda \*\* pada Permendagri 15/2024 (PWA, hasil pengelolaan DAD, hasil pengelolaan Dana Cadangan) dinyatakan diaktifkan; penerapan tetap tunduk pada dasar hukum spesifik (mis. PWA hanya untuk Provinsi Bali).
- Denda pajak/retribusi, pengembalian, dan tuntutan ganti rugi termasuk 414 sesuai PP 12/2019, namun pencatatan mengikuti dokumen sumber dan ketentuan teknis akuntansi pemerintah daerah yang berlaku.
