---
level: {{1|2|3}}
kategori_utama: {{Pendapatan|Belanja|Pembiayaan}}
hierarki:
  l1_kode: "{{L1_kode}}"
  l1_nama: "{{L1_nama}}"
  l2_kode: "{{L2_kode}}"
  l2_nama: "{{L2_nama}}"
  l3_kode: "{{L3_kode}}"
  l3_nama: "{{L3_nama}}"
kode_unik: "{{L1_kode}}.{{L2_kode}}.{{L3_kode}}"  # pakai titik; untuk L1/L2 kosongkan yang tak ada
alias:
  - "{{sebutan lain 1}}"
  - "{{sebutan lain 2}}"
status_definisi: "{{eksplisit|implisit|tidak_ada}}"  # apakah ada definisi resmi eksplisit
cakupan:
  termasuk:
    - "{{apa saja yang termasuk}}"
  tidak_termasuk:
    - "{{apa saja yang dikecualikan}}"
contoh_umum:
  - "{{contoh ringkas 1}}"
  - "{{contoh ringkas 2}}"
catatan_singkatan_ejaan:
  - "{{contoh variasi ejaan/akronim: SiLPA vs SILPA}}"
konflik_dokumen:
  - sumber: "[S?]"
    ringkas: "{{apa yang konflik}}"
ketidakjelasan_tercatat:
  - "{{hal yang masih abu-abu}}"
kualitas_data:
  kelengkapan_sumber: "{{rendah|sedang|tinggi}}"
  konsistensi: "{{rendah|sedang|tinggi}}"
  komentar_qa: "{{opsional}}"
---

## 1) Ringkasan 3 kalimat (maks)
{{tuliskan ringkasan manusia tentang akun ini dari sumber-sumber di bawah}}

## 2) Daftar Sumber (beri ID)
- [S1] {{nama_dokumen}} 
- [S2] {{nama_dokumen}}
- [S3] ...

## 3) Kutipan Verbatim per Sumber
**[S1] {{nama_dokumen}} {{tahun}}, hal. {{halaman}}**  
> {{kutip apa adanya, baris penting}}
> {{kutip kedua jika ada}}

**[S2] {{nama_dokumen}} {{tahun}}, hal. {{halaman}}**  
> {{kutip}}

## 4) Ringkasan Terkait (bukan definisi langsung)
- Dari [S1]: {{1–2 kalimat ringkas}}
- Dari [S2]: {{1–2 kalimat ringkas}}

## 5) Ketentuan & Pengecualian (jika ada)
- {{aturan khusus, syarat, pengecualian, formula, threshold}}

## 6) Tautan Internal (opsional)
terkait_dengan:
  - "{{kode_unik akun lain atau nama akun lain}}"
