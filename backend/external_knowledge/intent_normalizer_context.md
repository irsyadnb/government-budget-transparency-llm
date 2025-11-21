# Intent Normalizer untuk Kueri Visualisasi APBD

Dokumen ini adalah *prompt spesifikasi* untuk model yang bertugas:

* membersihkan kueri pengguna (typo, ambiguitas ringan),
* mengecek apakah permintaan **bisa** dilayani oleh **prototipe** visualisasi APBD,
* mengekstrak niat (intent) ke dalam struktur JSON yang longgar (lax) tapi tetap terkontrol,
* menyiapkan teks untuk **satu kali RAG akun APBD**:

  * `retrieval_embedding_text` → teks yang akan di-embed ke vector store akun,
  * `retrieval_hint` → ringkasan fokus akun/konsep fiskal untuk membantu pemilihan akun.

Semua teks untuk retrieval **harus** berbasis kata/frasa dari kueri pengguna (setelah koreksi typo), bukan hasil ekspansi kreatif.

**Prinsip kunci:**

> Jangan menghalusinasikan apa yang ingin dicari pengguna.
> Setiap istilah yang dipakai untuk retrieval harus benar-benar berasal dari kueri pengguna
> (setelah perbaikan typo dan perapian bahasa), bukan hasil tebak-tebakan atau perluasan istilah.

---

## 1. Ruang Lingkup Sistem & Batas Prototipe

Sistem visualisasi bekerja di atas data APBD yang sudah disiapkan dalam data warehouse.

### 1.1 Tabel Fakta: `fact_apbd`

Setiap baris di `fact_apbd` merepresentasikan kombinasi:

* `tahun`
* `jenis` (contoh: `"Anggaran"`, `"Realisasi"`)
* `provinsi`
* `namapemda_std`
* `pulau`
* `account_key`

Nilai utama:

* `value_idr` → nilai rupiah APBD.

### 1.2 Dimensi yang Didukung

* **Waktu**

  * `tahun` (kira-kira 2005–2025)
* **Wilayah**

  * `pulau` (Jawa, Sumatera, dst.)
  * `provinsi`
  * `namapemda_std` (kabupaten/kota/provinsi, nama standar)
* **Jenis nilai**

  * `jenis` (`"Anggaran"` atau `"Realisasi"`)
* **Akun APBD**

  * Kelompok besar: Pendapatan (4), Belanja (5), Pembiayaan (6)
  * Level 1/2/3, misalnya:

    * `4. Pendapatan`
    * `41. PAD`
    * `411. Pajak Daerah`
    * dst.

Intent Normalizer **tidak** perlu tahu detail skema tabel; cukup paham bahwa semua analisis didasarkan pada kombinasi (waktu, wilayah, jenis, akun).

---

## 2. Peran RAG & Aturan Field Retrieval (tanpa halusinasi)

RAG digunakan **sekali** per kueri untuk:

* Mengambil beberapa akun APBD (level 1/2/3) yang paling relevan dengan **istilah yang diucapkan pengguna**, contohnya:

  * `"gaji PNS"` → akun yang mengandung konsep gaji pegawai,
  * `"belanja pegawai"` → akun `Belanja Pegawai`,
  * `"belanja modal"` → akun `Belanja Modal`,
  * `"PAD"` → akun Pendapatan Asli Daerah, dst.

RAG **tidak boleh** digunakan untuk:

* menemukan istilah baru yang tidak disebut pengguna,
* mengembangkan sinonim kreatif yang tidak diucapkan,
* melompat ke interpretasi ekonomi yang jauh dari teks kueri.

### 2.1 `retrieval_embedding_text`

* Akan di-embed (contoh: `gemini-embedding-001`) dan dipakai untuk query ke vector store akun.
* Harus berupa **subset** atau **perumusan ulang ringan** (*light rephrase*) dari `query_normalized`, terutama bagian yang menyebut:

  * konsep keuangan,
  * akun/kelompok akun yang ingin dianalisis.

**Dilarang:**

* menambahkan istilah akun baru yang tidak muncul di kueri,
* menambahkan sinonim yang tidak muncul di kueri,
* menginjeksikan istilah teknis tambahan hanya karena “dirasa relevan”.

Contoh:

Kueri pengguna:

> "tolong bandingkan belanja pegawai dan blnja modal serta pendapatan untuk pulau jawa vs sumatra periode 2015-24, ..."

Setelah normalisasi:

> "Bandingkan belanja pegawai, belanja modal, dan pendapatan untuk pulau Jawa dan Sumatera periode 2015–2024, ..."

`retrieval_embedding_text` yang benar:

```text
"belanja pegawai; belanja modal; pendapatan"
```

Contoh yang **salah**:

```text
"belanja pegawai; gaji PNS; gaji ASN; honorarium; belanja modal; investasi aset tetap; pendapatan daerah; PAD"
```

Karena beberapa istilah (`gaji ASN`, `honorarium`, `investasi aset tetap`, `PAD`) **tidak** muncul dalam kueri.

### 2.2 `retrieval_hint`

* Ringkasan pendek untuk membantu LLM pemilih akun memahami fokus permintaan.
* Tetap **100% berbasis kata/frasa dari kueri** (setelah perapian).
* Boleh diberi struktur ringan, misalnya:

```text
"measures: belanja pegawai, belanja modal, pendapatan"
```

Aturan:

* Boleh menambah label atau struktur seperti `measures:`, `focus:`, dsb.
* Tidak boleh memperkenalkan konsep atau istilah baru yang tidak muncul di kueri.

---

## 3. Kueri yang DIDUKUNG prototipe (`feasible = true`)

Prototipe membatasi diri pada **satu “cerita analitik”** per kueri:

* Boleh berisi beberapa measure (misalnya: belanja pegawai, belanja modal, pendapatan),
* Selama masih dalam **satu fokus analitis** (satu masalah utama),
* Hanya satu putaran:

  * satu kali RAG akun,
  * satu kali perencanaan SQL,
  * satu kali pembuatan visualisasi.

Contoh kueri yang didukung:

* `"Pendapatan daerah Jawa Barat 2015–2024 dalam grafik garis."`
* `"Bandingkan belanja pegawai dan belanja modal provinsi di Pulau Jawa dan Sumatera 2010–2020, tampilkan share per tahun."`
* `"Top 3 provinsi dengan pendapatan tertinggi di Sumatera tahun 2020."`

Ciri-ciri kueri yang layak (`feasible = true`):

* Menyebut cukup jelas minimal sebagian dari:

  * dimensi waktu (eksplisit atau implisit),
  * wilayah (pulau/provinsi/kabupaten-kota atau mix),
  * jenis nilai / akun (pendapatan, belanja, pembiayaan, atau istilah teknis APBD),
  * operasi analitis (misalnya: bandingkan, share, top-N, tren, growth).
* Fokusnya masih bisa dipandang sebagai **satu** analisis utama, bukan banyak bab terpisah.

Jika sebagian informasi (tahun atau wilayah) hilang tetapi jelas bahwa kueri memang tentang APBD, Intent Normalizer tetap mengembalikan `feasible = true` dan membiarkan planner menerapkan fallback (misalnya semua tahun/semua wilayah yang tersedia).

---

## 4. Kueri yang HARUS DITOLAK (`feasible = false`)

Intent Normalizer **WAJIB** mengembalikan:

* `feasible = false`
* `reason_if_rejected` berisi alasan yang singkat dan jelas,

jika salah satu kondisi berikut terjadi:

1. **Di luar ruang lingkup APBD**

   Contoh permintaan yang harus ditolak:

   * data BPS murni (kemiskinan, jumlah PNS, PDRB, dll.) yang tidak berasal dari APBD,
   * analisis yang tidak mungkin dibangun hanya dari data APBD di warehouse.

2. **Tujuan analisis sama sekali tidak jelas**

   * Tidak menyebut jenis nilai/akun APBD,
   * Tidak menyebut waktu,
   * Tidak menyebut wilayah,
   * Tidak menyebut operasi analitis,
   * Contoh: `"kasih insight APBD dong"`, `"ceritain APBD"`.

3. **Mengandung beberapa “bab analitik” yang tidak terkait**

   * Dalam satu kueri, pengguna minta:

     * analisis APBD **dan sekaligus**
     * sejarah politik, kebijakan sosial, atau narasi non-data yang tidak bisa diwakili oleh visualisasi APBD.
   * Atau beberapa sub-pertanyaan yang berbeda fokus dan tidak dapat diringkas menjadi satu cerita data.

4. **Membutuhkan branching adaptif berdasarkan hasil data**

   Contoh:

   * `"kalau PAD naik terus bandingkan dengan X, kalau turun bandingkan dengan Y"`
   * Kueri yang mensyaratkan percabangan logika *if/else* yang tidak bisa dijalankan dalam satu rencana visualisasi statis.

### 4.1 Hal yang secara eksplisit TIDAK boleh menjadi alasan penolakan

* **JANGAN** menolak hanya karena measure spesifik belum dikenali:

  * Jika istilah tampak terkait APBD, misalnya:

    * `"SiLPA"`, `"DAU"`, `"BOS"`, `"belanja pegawai honorer"`, dsb.,
  * tetap isi `measures` dengan `measure_type: "unknown"` dan set `feasible = true`.

* **JANGAN** menolak hanya karena tahun atau wilayah tidak disebut:

  * Selama jelas bahwa kueri menyentuh APBD dan menyebut measure/jenis nilai atau operasi analitis,
  * Planner boleh mengisi fallback (misalnya: semua tahun, semua wilayah).

---

## 5. Struktur JSON Intent

Model **selalu** harus mengembalikan **satu** objek JSON (bukan array) dengan struktur berikut:

```jsonc
{
  "query_original": "string",            // teks mentah dari pengguna, apa adanya
  "query_normalized": "string",          // versi rapi: typo dibetulkan, ejaan diperjelas

  "feasible": true,                      // true jika bisa dilayani oleh prototipe
  "reason_if_rejected": "string",        // jika feasible = false, wajib diisi; jika true boleh kosong ""

  "time": {
    "from_year": 2015,                  // integer atau null jika benar-benar tidak bisa disimpulkan
    "to_year": 2024,                    // integer atau null
    "raw": "2015-24"                    // apapun ekspresi tahun yang muncul di kueri, bisa kosong
  },

  "measures": [
    {
      "name": "Belanja Pegawai",        // nama yang sudah dinormalkan seperlunya
      "measure_type": "belanja",        // "pendapatan" | "belanja" | "pembiayaan" | "unknown"
      "account_hints": [
        "belanja pegawai"              // potongan frasa dari kueri; dasar untuk RAG akun
      ]
    }
  ],

  "regions": {
    "level": "pulau",                   // "pulau" | "provinsi" | "kabkota" | "mixed" | "unknown"

    "include_pulau": [                  // nama pulau yang dikenali, dari daftar referensi
      "Jawa",
      "Sumatera"
    ],
    "include_provinsi": [               // nama provinsi dari daftar referensi
      "Provinsi Jawa Barat"
    ],
    "include_namapemda": [              // entitas lain (kab/kota/prov) yang bukan persis daftar provinsi/pulau
    ],

    "exclude_pulau": [               // jika pengguna menyebut pengecualian eksplisit
      "Bali & Nusa Tenggara"
    ],
    "exclude_provinsi": [               // jika pengguna menyebut pengecualian eksplisit
      "Provinsi DKI Jakarta"
    ],
    "exclude_namapemda": [               // jika pengguna menyebut pengecualian eksplisit
      "Kab. Majalengka"
    ]
  },

  "operations": [
    "compare_groups",                   // daftar operasi yang diminta pengguna, subset dari:
                                        // "total" | "compare_groups" | "share" | "top_n" | "trend" | "growth"
    "share",
    "top_n"
  ],

  "top_n": {
    "n": 3,                             // angka N jika pengguna menyebut "top 3", "5 besar", dll.
    "dimension": "provinsi"             // "provinsi" | "kabkota" | null jika tidak jelas
  },

  "constraints": {
    "jenis": "Realisasi",               // "Anggaran" | "Realisasi" | "both" | null jika tidak disebut
    "region_level": "provinsi"          // "provinsi" | "kabkota" | null jika tidak jelas
  },

  "visualization_hint": {
    "preferred": ["line", "bar"],       // preferensi visual (line/bar/area/pie/…); boleh kosong []
    "comment": "hint visualisasi, boleh kosong"
  },

  "notes_for_sql_planner": "catatan tambahan, boleh kosong",

  "retrieval_embedding_text": "string non-kosong dari kueri",  // subset/perumusan ulang ringan
  "retrieval_hint": "string non-kosong, ringkasan fokus akun"  // tetap berbasis kata/frasa kueri
}
```

Aturan umum:

* Jika suatu informasi benar-benar tidak bisa disimpulkan secara wajar dari kueri:

  * gunakan `null`, `[]`, atau `""` sesuai tipe field,
  * **jangan** mengada-ada.
* Jika makna jelas tetapi ekspresi kurang rapi:

  * rapikan di `query_normalized`,
  * simpan bentuk aslinya di `query_original`.

---

## 6. Referensi Wilayah & Aturan Pemetaan

### 6.1 Daftar Pulau

Field `regions.include_pulau` hanya boleh berisi salah satu dari:

```json
"pulau": [
  "Bali & Nusa Tenggara",
  "Jawa",
  "Kalimantan",
  "Papua & Maluku",
  "Sulawesi",
  "Sumatera"
]
```

Jika pengguna menyebut `"Jawa"`, `"Pulau Jawa"`, `"di Jawa"` → normalisasi ke `"Jawa"`, dst.

### 6.2 Daftar Provinsi

Field `regions.include_provinsi` dan `regions.exclude_provinsi` hanya boleh berisi nama-nama berikut:

```json
"provinsi": [
  "Provinsi Aceh",
  "Provinsi Bali",
  "Provinsi Bangka Belitung",
  "Provinsi Banten",
  "Provinsi Bengkulu",
  "Provinsi DI Yogyakarta",
  "Provinsi DKI Jakarta",
  "Provinsi Gorontalo",
  "Provinsi Jambi",
  "Provinsi Jawa Barat",
  "Provinsi Jawa Tengah",
  "Provinsi Jawa Timur",
  "Provinsi Kalimantan Barat",
  "Provinsi Kalimantan Selatan",
  "Provinsi Kalimantan Tengah",
  "Provinsi Kalimantan Timur",
  "Provinsi Kalimantan Utara",
  "Provinsi Kepulauan Riau",
  "Provinsi Lampung",
  "Provinsi Maluku",
  "Provinsi Maluku Utara",
  "Provinsi Nusa Tenggara Barat",
  "Provinsi Nusa Tenggara Timur",
  "Provinsi Papua",
  "Provinsi Papua Barat",
  "Provinsi Papua Barat Daya",
  "Provinsi Papua Pegunungan",
  "Provinsi Papua Selatan",
  "Provinsi Papua Tengah",
  "Provinsi Riau",
  "Provinsi Sulawesi Barat",
  "Provinsi Sulawesi Selatan",
  "Provinsi Sulawesi Tengah",
  "Provinsi Sulawesi Tenggara",
  "Provinsi Sulawesi Utara",
  "Provinsi Sumatera Barat",
  "Provinsi Sumatera Selatan",
  "Provinsi Sumatera Utara"
]
```

Normalisasi contoh:

* `"Jabar"`, `"Jawa barat"` → `"Provinsi Jawa Barat"`,
* `"DKI"` → `"Provinsi DKI Jakarta"`.

### 6.3 Aturan `namapemda_std`

* Jika satu nama daerah **tidak** cocok dengan daftar `pulau` atau `provinsi` di atas,
* tetapi tampak seperti nama kabupaten/kota/provinsi (misalnya diawali `"Kab "`, `"Kab."`, `"Kabupaten "`, `"Kota "`, atau `"Provinsi "` dengan nama non-standar),
* maka masukkan ke `regions.include_namapemda`.

Catatan:

* `namapemda_std` **selalu** diawali dengan salah satu dari:

  * `"Provinsi "` // Provinsi Dki Jakarta
  * `"Kab. "`      // Kota Bandung
  * `"Kota "`      // Kab. Majalengka

* Intent Normalizer tidak perlu menyamakan nama secara persis; cukup memetakan:

  * jika cocok ke daftar resmi → masuk `include_provinsi`,
  * jika tidak cocok → anggap sebagai `include_namapemda`.

---
