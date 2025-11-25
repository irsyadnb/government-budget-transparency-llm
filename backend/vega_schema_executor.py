#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/vega_schema_executor.py
#
# Fungsi:
# - Memvalidasi spesifikasi Vega-Lite yang dihasilkan oleh VegaSchemaPlanner
# - Menyediakan fungsi untuk "mengeksekusi" atau menyiapkan spec untuk rendering
# - Melakukan sanitasi dan validasi struktur JSON Vega-Lite
#
# Prinsip:
# - Validasi struktur Vega-Lite sesuai schema v5
# - Pastikan tidak ada field berbahaya atau invalid
# - Siapkan spec dalam format yang siap dikirim ke frontend
#
# Prasyarat:
#   pip install jsonschema (opsional untuk validasi mendalam)

import json
import warnings
from typing import Any, Dict


class VegaSchemaValidationError(Exception):
    """Exception untuk error validasi schema Vega-Lite."""
    pass


class VegaSchemaExecutor:
    """
    Kelas untuk memvalidasi dan menyiapkan spesifikasi Vega-Lite
    untuk rendering di frontend.
    """

    def __init__(self):
        """
        Inisialisasi executor.
        """
        pass

    def _validate_basic_structure(self, vega_spec: Dict[str, Any]) -> None:
        """
        Validasi struktur dasar Vega-Lite spec.
        
        Memeriksa:
        - Keberadaan field wajib
        - Tipe data field
        - Struktur data yang valid
        """
        if not isinstance(vega_spec, dict):
            raise VegaSchemaValidationError("vega_spec harus berupa dictionary/object JSON.")

        # Field wajib minimal
        required_fields = ["data", "mark"]
        for field in required_fields:
            if field not in vega_spec:
                raise VegaSchemaValidationError(f"Field wajib '{field}' tidak ditemukan dalam vega_spec.")

        # Validasi data
        data = vega_spec.get("data")
        if not isinstance(data, dict):
            raise VegaSchemaValidationError("Field 'data' harus berupa object.")
        
        # Data harus memiliki values atau url
        if "values" not in data and "url" not in data:
            raise VegaSchemaValidationError("Field 'data' harus memiliki 'values' atau 'url'.")

        # Jika menggunakan values, harus berupa array
        if "values" in data:
            if not isinstance(data["values"], list):
                raise VegaSchemaValidationError("Field 'data.values' harus berupa array.")

        # Validasi mark
        mark = vega_spec.get("mark")
        if not isinstance(mark, (str, dict)):
            raise VegaSchemaValidationError("Field 'mark' harus berupa string atau object.")

        # Jika ada encoding, pastikan berupa dict
        if "encoding" in vega_spec:
            if not isinstance(vega_spec["encoding"], dict):
                raise VegaSchemaValidationError("Field 'encoding' harus berupa object.")

    def _validate_data_integrity(self, vega_spec: Dict[str, Any]) -> None:
        """
        Validasi integritas data dalam spec.
        
        Memeriksa:
        - Data tidak kosong (jika menggunakan values)
        - Field dalam encoding sesuai dengan field dalam data
          ATAU field turunan yang didefinisikan di transform.as
        """
        data = vega_spec.get("data", {})
        
        # Jika menggunakan values
        if "values" in data:
            values = data["values"]
            
            # Peringatkan jika data kosong (bukan error, karena mungkin sengaja)
            if not values:
                warnings.warn("Data values kosong. Visualisasi mungkin tidak menampilkan apa-apa.")
                return
            
            available_fields = set()

            # 1) Field mentah dari data.values
            if values and isinstance(values[0], dict):
                # Ambil union key dari beberapa row awal (tidak harus semua)
                for row in values[:10]:
                    if isinstance(row, dict):
                        available_fields.update(row.keys())

            # 2) Field turunan dari transform.as
            transforms = vega_spec.get("transform", [])
            if isinstance(transforms, dict):
                transforms = [transforms]

            for t in transforms:
                if not isinstance(t, dict):
                    continue
                if "as" in t:
                    as_field = t["as"]
                    if isinstance(as_field, str):
                        available_fields.add(as_field)
                    elif isinstance(as_field, (list, tuple)):
                        for name in as_field:
                            if isinstance(name, str):
                                available_fields.add(name)

            # Periksa encoding menggunakan field yang tersedia
            encoding = vega_spec.get("encoding", {})
            if isinstance(encoding, dict):
                for channel, channel_def in encoding.items():
                    if isinstance(channel_def, dict):
                        field_name = channel_def.get("field")
                        if field_name and field_name not in available_fields:
                            raise VegaSchemaValidationError(
                                f"Field '{field_name}' dalam encoding.{channel} tidak ditemukan dalam data maupun transform."
                            )


    def _sanitize_spec(self, vega_spec: Dict[str, Any]) -> Dict[str, Any]:
        """
        Membersihkan dan menyiapkan spec untuk rendering.
        
        - Menambahkan schema jika belum ada
        - Memastikan format yang konsisten
        - Menghapus field yang tidak diperlukan atau berbahaya
        """
        sanitized = vega_spec.copy()
        
        # Pastikan ada $schema
        if "$schema" not in sanitized:
            sanitized["$schema"] = "https://vega.github.io/schema/vega-lite/v5.json"
        
        # Pastikan $schema adalah versi yang didukung
        schema_url = sanitized["$schema"]
        if "vega-lite" not in schema_url:
            raise VegaSchemaValidationError(f"Schema URL tidak valid: {schema_url}")
        
        # Pastikan width dan height ada (gunakan default jika tidak ada)
        if "width" not in sanitized:
            sanitized["width"] = "container"
        if "height" not in sanitized:
            sanitized["height"] = 400
        
        # Jika ada config, pastikan aman
        if "config" in sanitized:
            config = sanitized["config"]
            if not isinstance(config, dict):
                del sanitized["config"]
        
        return sanitized

    def validate_and_prepare(
        self,
        vega_schema_result: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Memvalidasi dan menyiapkan hasil dari VegaSchemaPlanner untuk rendering.

        Parameter:
        - vega_schema_result: dict dengan struktur:
          {
            "vega_spec": {...},
            "narrative": str,
            "insights": [str]
          }

        Return:
        - dict dengan struktur yang sama tapi vega_spec sudah divalidasi dan disanitasi:
          {
            "vega_spec": {...},  # Sudah divalidasi dan siap render
            "narrative": str,
            "insights": [str],
            "validation_passed": bool
          }
        """
        if not isinstance(vega_schema_result, dict):
            raise VegaSchemaValidationError("vega_schema_result harus berupa dictionary.")

        if "vega_spec" not in vega_schema_result:
            raise VegaSchemaValidationError("Field 'vega_spec' tidak ditemukan.")

        vega_spec = vega_schema_result["vega_spec"]

        # Validasi struktur dasar
        self._validate_basic_structure(vega_spec)

        # Validasi integritas data
        self._validate_data_integrity(vega_spec)

        # Sanitasi spec
        sanitized_spec = self._sanitize_spec(vega_spec)

        # Siapkan hasil akhir
        result = {
            "vega_spec": sanitized_spec,
            "narrative": vega_schema_result.get("narrative", ""),
            "insights": vega_schema_result.get("insights", []),
            "validation_passed": True,
        }

        return result

    def to_json_string(self, validated_result: Dict[str, Any]) -> str:
        """
        Konversi hasil validasi ke JSON string yang siap dikirim ke frontend.

        Parameter:
        - validated_result: output dari validate_and_prepare()

        Return:
        - str: JSON string yang terformat rapi
        """
        return json.dumps(validated_result, ensure_ascii=False, indent=2)

    def execute(self, vega_schema_result: Dict[str, Any]) -> Dict[str, Any]:
        """
        Alias untuk validate_and_prepare untuk konsistensi API.
        
        "Execute" dalam konteks ini berarti memvalidasi dan menyiapkan
        spec untuk rendering (bukan eksekusi dalam arti SQL).
        """
        return self.validate_and_prepare(vega_schema_result)


# Fungsi helper untuk penggunaan langsung
def validate_vega_schema(vega_schema_result: Dict[str, Any]) -> Dict[str, Any]:
    """
    Fungsi helper untuk memvalidasi hasil VegaSchemaPlanner.
    
    Parameter:
    - vega_schema_result: output dari VegaSchemaPlanner.create_vega_schema()
    
    Return:
    - dict dengan vega_spec yang sudah divalidasi
    """
    executor = VegaSchemaExecutor()
    return executor.validate_and_prepare(vega_schema_result)
