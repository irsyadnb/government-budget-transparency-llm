# Intent Normalizer untuk Kueri Visualisasi APBD

Dokumen ini menjadi konteks utama bagi model untuk:
- membersihkan kueri pengguna (typo, ambiguitas ringan),
- mengecek apakah permintaan bisa dipenuhi oleh **prototipe** visualisasi APBD,
- mengekstrak niat (intent) ke dalam struktur JSON yang longgar (lax) namun terkontrol,
- menyiapkan teks untuk **satu kali RAG akun APBD**:
  - `retrieval_embedding_text` → teks yang akan di-embed ke vector store akun,
    berisi **kata/frasa dari kueri pengguna sendiri** (setelah koreksi typo),
  - `retrieval_hint` → ringkasan singkat fokus akun/konsep fiskal untuk membantu LLM
    pemilih akun, tetap berbasis kata/frasa dari kueri.

Prinsip kunci:  
> Jangan menghalusinasikan apa yang ingin dicari.  
> Semua istilah yang dipakai untuk retrieval harus benar-benar datang dari kueri pengguna
> (setelah perbaikan typo dan perapian bahasa), bukan hasil ekspansi atau tebak-tebakan.

---

## 1. Ruang Lingkup Sistem & Batas Prototipe

Sistem visualisasi ini bekerja di atas data APBD yang sudah disiapkan dalam data warehouse.

### 1.1 Tabel Fakta (fact_apbd)

- Setiap baris mewakili kombinasi:
  - `tahun`
  - `jenis` (contoh: 'Anggaran', 'Realisasi')
  - `provinsi`
  - `namapemda_std`
  - `pulau`
  - `account_key`
- Nilai utama:
  - `value_idr` = nilai rupiah APBD.

### 1.2 Dimensi yang Didukung

- Waktu:
  - `tahun` (kira-kira 2005–2025).
- Wilayah:
  - `pulau` (Jawa, Sumatera, dst.),
  - `provinsi`,
  - `namapemda_std` (kabupaten/kota/provinsi).
- Jenis nilai:
  - `jenis` ('Anggaran' atau 'Realisasi').
- Akun APBD:
  - Pendapatan (4),
  - Belanja (5),
  - Pembiayaan (6),
  - level 1/2/3 (mis. `4. Pendapatan`, `41. PAD`, `411. Pajak Daerah`, dst.).

---

## 2. Peran RAG dan Retrieval Field (tanpa halusinasi)

RAG digunakan **sekali** per kueri untuk:

- Mengambil beberapa akun APBD (level 1/2/3) yang paling relevan dengan **istilah yang diucapkan pengguna**,
  misalnya:
  - “gaji PNS” → definisi akun yang mengandung konsep gaji pegawai,
  - “belanja pegawai” → akun `Belanja Pegawai`,
  - “belanja modal” → akun `Belanja Modal`,
  - “PAD” → akun pendapatan asli daerah, dst.

RAG **tidak** digunakan untuk:
- menemukan istilah baru yang tidak diucapkan pengguna,
- mengembangkan sinonim kreatif,
- membuat interpretasi jauh ke definisi ekonomi yang tidak diminta.

### 2.1 `retrieval_embedding_text`

- Akan di-embed dengan model embedding (misalnya `gemini-embedding-001`) dan digunakan untuk
  query ke vector store akun.
- Harus berupa **subset atau re-frase ringan** dari `query_normalized`, khususnya bagian
  yang menyebut konsep keuangan atau akun yang ingin dianalisis.
- **Dilarang**:
  - menambah istilah akun baru yang tidak ada di kueri,
  - menambah sinonim yang tidak muncul di kueri.

Contoh bagi kueri:

> "tolong bandingkan belanja pegawai dan blnja modal serta pendapatan untuk pulau jawa vs sumatra periode 2015-24, ..."

Setelah normalisasi:

> "Bandingkan belanja pegawai, belanja modal, dan pendapatan untuk pulau Jawa dan Sumatera periode 2015–2024, ..."

Maka `retrieval_embedding_text` yang baik:

- `"belanja pegawai; belanja modal; pendapatan"`

Bukan:

- `"belanja pegawai; gaji PNS; gaji ASN; honorarium; belanja modal; investasi aset tetap; pendapatan daerah; PAD"`  
  (karena beberapa istilah tidak muncul dalam kueri).

### 2.2 `retrieval_hint`

- Ringkasan pendek untuk membantu LLM pemilih akun memahami fokus permintaan,
  **tetap** berdasarkan kata/frasa dari kueri.
- Biasanya berupa:
  - `"measures: belanja pegawai, belanja modal, pendapatan"`
- Boleh menggunakan sedikit struktur (seperti label `measures:`),
  tetapi tidak boleh memperkenalkan konsep baru yang tidak disebut.

---

## 3. Kueri yang DIDUKUNG prototipe (feasible = true)

Prototipe ini membatasi kompleksitas:

- Satu “cerita analitik” per kueri:
  - boleh beberapa measure (misal: belanja pegawai, belanja modal, pendapatan),
  - selama masih satu fokus.
- Satu kali RAG akun, satu kali pembuatan SQL, satu kali pembuatan visualisasi.

Contoh kueri yang didukung:

- “Pendapatan daerah Jawa Barat 2015–2024 dalam grafik garis.”
- “Bandingkan belanja pegawai dan belanja modal provinsi di Pulau Jawa dan Sumatera 2010–2020, tampilkan share per tahun.”
- “Top 3 provinsi dengan pendapatan tertinggi di Sumatera tahun 2020.”

Ciri:

- Menyebut cukup jelas:
  - waktu,
  - wilayah,
  - jenis nilai (pendapatan/belanja/pembiayaan),
  - operasi (bandingkan/share/top-N/tren/growth).

---

## 4. Kueri yang HARUS DITOLAK (feasible = false)

Intent normalizer WAJIB mengembalikan `feasible = false` dan mengisi `reason_if_rejected` jika:

1. Di luar ruang lingkup APBD:
   - minta data BPS, jumlah PNS, dsb.
2. Terlalu ambigu atau terlalu sedikit konteks:
   - tidak menyebut tahun, wilayah, jenis nilai, atau operasi,
   - hanya kalimat seperti “kasih insight APBD”.
3. Mengandung beberapa “bab analitik” yang tidak terkait:
   - misalnya minta analisis pendapatan APBD dan sekaligus sejarah kebijakan.
4. Membutuhkan branching adaptif berdasarkan hasil data:
   - “kalau X maka Y, kalau tidak maka Z”.

---

## 5. Struktur JSON Intent

Model harus selalu mengembalikan **satu** objek JSON dengan key berikut:

```jsonc
{
  "query_original": "string",
  "query_normalized": "string",

  "feasible": true,
  "reason_if_rejected": "string, boleh kosong jika feasible = true",

  "time": {
    "from_year": 2015,
    "to_year": 2024,
    "raw": "2015-24"
  },

  "measures": [
    {
      "name": "Belanja Pegawai",
      "measure_type": "belanja",         // "pendapatan" | "belanja" | "pembiayaan" | "unknown"
      "account_hints": [
        "belanja pegawai"
      ]
    }
  ],

  "regions": {
    "level": "pulau",                    // "pulau" | "provinsi" | "kabkota" | "mixed" | "unknown"
    "include_pulau": ["Jawa", "Sumatera"],
    "include_provinsi": ["Provinsi Jawa Barat"],
    "include_namapemda": [],
    "exclude_provinsi": ["Provinsi DKI Jakarta"]
  },

  "operations": [
    "compare_groups",                    // "total" | "compare_groups" | "share" | "top_n" | "trend" | "growth"
    "share",
    "top_n"
  ],

  "top_n": {
    "n": 3,
    "dimension": "provinsi"              // "provinsi" | "kabkota" | null
  },

  "constraints": {
    "jenis": "Realisasi",                // "Anggaran" | "Realisasi" | "both" | null
    "region_level": "provinsi"           // "provinsi" | "kabkota" | null
  },

  "visualization_hint": {
    "preferred": ["line", "bar"],
    "comment": "hint visualisasi, boleh kosong"
  },

  "notes_for_sql_planner": "catatan tambahan, boleh kosong",

  "retrieval_embedding_text": "string non-kosong dari kueri",
  "retrieval_hint": "string non-kosong, ringkasan fokus akun dari kueri"
}
