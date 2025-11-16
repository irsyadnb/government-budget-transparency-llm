---
level: 2
kategori_utama: "Pendapatan"
hierarki:
  l1_kode: "4"
  l1_nama: "Pendapatan"
  l2_kode: null
  l2_nama: null
  l3_kode: null
  l3_nama: null
nilai_di_basis_data: "43. Pendapatan Lainnya"
kode_unik: "4.43"
status_definisi: "eksplisit"
alias:
  - lain-lain Pendapatan Daerah yang sah
kualitas_data:
  kelengkapan_sumber: "tinggi"
  konsistensi: "tinggi"
---

## 1) Ringkasan 3 kalimat (maks)

Kelompok “Pendapatan Lainnya” menampung penerimaan di luar PAD (41x) dan TKDD (42x), yang pada level L3 terdiri dari 431 (Hibah), 432 (Dana Darurat), dan 433 (Lain-lain Pendapatan sesuai ketentuan peraturan perundang-undangan). Sumbernya meliputi bantuan/hibah yang tidak mengikat, dana darurat pascabencana dari APBN, serta penerimaan khusus yang secara eksplisit diperintahkan regulasi sektoral (mis. bonus produksi panas bumi, bagi hasil IUPK, dll). Untuk pemetaan kueri: kata kunci “hibah/CSR/TSL” → 431; “dana darurat bencana” → 432; “bonus produksi panas bumi/IUPK/kontribusi sah tak mengikat/pendapatan khusus sektoral” → 433.

## 2) Daftar Sumber (beri ID)

- [S1] PP_12_2019 (Pengelolaan Keuangan Daerah)
- [S2] PERMENDAGRI_15_2024 (Pedoman Penyusunan APBD)

## 3) Kutipan Verbatim per Sumber

**[S1] PP_12_2019 — Pasal 46**

> Lain-lain Pendapatan Daerah yang sah sebagaimanadimaksud dalam Pasal 30 huruf c meliputi:  
> a. hibah;  
> b. dana darurat; dan/atau  
> c. lain-lain pendapatan sesuai dengan ketentuan peraturan  
> perundang-undangan.

**[S2] PERMENDAGRI_15_2024 — hal. 62**

> a. Lain-lain pendapatan daerah yang sah merupakan pendapatan daerah selain PAD dan pendapatan transfer.  
> b. Lain-lain pendapatan daerah yang sah, diurai berdasarkan jenis terdiri atas Pendapatan Hibah, dan lain-lain pendapatan sesuai dengan ketentuan peraturan perundang-undangan.

## 4) Ringkasan Terkait (bukan definisi langsung)

Pada praktik penganggaran terbaru, objek 433 sering memuat butir sektoral yang diaktifkan (mis. bonus produksi panas bumi, bagi hasil pemegang IUPK, dividen divestasi tertentu, kontribusi sah tak mengikat), sementara rincian hibah/CSR/TSL dibukukan pada 431 dan dana darurat pascabencana pada 432. Istilah atau nomenklatur lama yang dinonaktifkan tidak digunakan untuk TA berjalan; gunakan klasifikasi aktif Permendagri 15/2024 agar agregasi lintas daerah/TA konsisten.

## 5) Ketentuan & Pengecualian (jika ada)

- Bukan PAD (41x) dan bukan TKDD (42x); jangan mencampur 414 (Lain-lain PAD yang sah) dengan kelompok 43x.
- Pemetaan kueri: “hibah/CSR/TSL” → 431; “dana darurat APBN pascabencana” → 432; “bonus panas bumi/IUPK/dividen divestasi/kontribusi sah tak mengikat” → 433.
- Hibah yang mengikat atau menimbulkan kewajiban balasan tidak diklasifikasikan sebagai 431; cek ketentuan khusus sebelum pemetaan.
- Gunakan nomenklatur aktif pada Permendagri 15/2024; butir dinonaktifkan jangan dipakai sebagai kode objek dalam output SQL/Vega-Lite.

-----
Akun: 43. Pendapatan Lainnya (Kategori: Pendapatan)

Definisi:
Kelompok “Pendapatan Lainnya” menampung penerimaan di luar PAD (41x) dan TKDD (42x), yang pada level L3 terdiri dari 431 (Hibah), 432 (Dana Darurat), dan 433 (Lain-lain Pendapatan sesuai ketentuan peraturan perundang-undangan). Sumbernya meliputi bantuan/hibah yang tidak mengikat, dana darurat pascabencana dari APBN, serta penerimaan khusus yang secara eksplisit diperintahkan regulasi sektoral (mis. bonus produksi panas bumi, bagi hasil IUPK, dll). Untuk pemetaan kueri: kata kunci “hibah/CSR/TSL” → 431; “dana darurat bencana” → 432; “bonus produksi panas bumi/IUPK/kontribusi sah tak mengikat/pendapatan khusus sektoral” → 433.

Istilah Terkait & Pertanyaan Pengguna:
Apa itu Pendapatan Lainnya?
Perbedaan PAD, TKDD, dan Pendapatan Lainnya
Pendapatan Hibah (431)
Dana Darurat (432)
Lain-lain Pendapatan sesuai ketentuan (433)
Pendapatan CSR
Pendapatan TSL (Tanggung Jawab Sosial dan Lingkungan)
Dana darurat bencana dari APBN
Dana darurat pascabencana
Bonus produksi panas bumi
Bagi hasil pemegang IUPK
Dividen divestasi
Kontribusi sah tak mengikat
Pendapatan khusus sektoral
Perbedaan 414 (Lain-lain PAD) dan 43x (Pendapatan Lainnya)
PP 12 2019 Pasal 46
-----
