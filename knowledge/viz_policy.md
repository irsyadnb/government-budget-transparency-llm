# viz_policy.md
# keywords: tren, komposisi, proporsi, porsi, belanja modal, perbandingan, top-n, top 10, heatmap, peta panas, stacked, grouped, bar, line, rata-rata bergerak


IF has_year_range AND single_measure -> line; x=year; y=SUM(value_idr)
IF compare_regions AND single_year   -> bar-horizontal; dim=provinsi; metric=SUM(value_idr); topN=10
IF compare_anggaran_vs_realisasi     -> grouped-bar; pivot=jenis in ('Anggaran','Realisasi')
IF composition_one_region_one_year   -> stacked-bar; dim=account_key where account_depth>=2; option=percent
IF many_categories_many_years        -> heatmap; axes=account_key x year; metric=SUM(value_idr); topK=15
