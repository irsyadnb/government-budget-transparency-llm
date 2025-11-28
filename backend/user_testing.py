#!/usr/bin/env python3
# -*- coding: utf-8 -*-
#
# File: ./backend/user_testing.py
#
# Fungsi:
# - Menjalankan 5 User Testing Tasks untuk menguji apakah Intent Normalizer
#   dan pipeline Orchestrator bisa menangkap intent pengguna dengan benar.
# - Membandingkan hasil intent dengan expected intent (operations, accounts, regions, time).
# - Menghasilkan laporan detail apakah setiap test sudah benar atau tidak.
#
# Cara pakai (dari direktori ./backend):
#   python user_testing.py
#
# Atau untuk menjalankan test tertentu:
#   python user_testing.py --task 1
#
# Atau skip visualization untuk lebih cepat:
#   python user_testing.py --skip-viz
#

import argparse
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from intent_normalizer import IntentNormalizer


# -------------------------------------------------------------------
# Data Classes untuk User Testing
# -------------------------------------------------------------------

@dataclass
class ExpectedIntent:
    """Expected intent yang seharusnya terdeteksi oleh sistem."""
    operations: List[str]
    accounts: List[str]  # Akun yang diharapkan (bisa berupa kode atau nama)
    regions: Dict[str, Any]  # {"level": ..., "include_provinsi": [...], etc.}
    time: Dict[str, Any]  # {"from_year": ..., "to_year": ...}


@dataclass
class UserTestTask:
    """Satu task user testing."""
    task_id: int
    title: str
    instruction: str
    example_query: str
    expected_intent: ExpectedIntent


@dataclass
class TestResult:
    """Hasil test untuk satu task."""
    task_id: int
    query_used: str
    passed: bool
    intent_result: Dict[str, Any]
    validation_details: Dict[str, Any]
    errors: List[str] = field(default_factory=list)


# -------------------------------------------------------------------
# 5 User Testing Tasks
# -------------------------------------------------------------------

USER_TEST_TASKS: List[UserTestTask] = [
    UserTestTask(
        task_id=1,
        title="Tren Waktu",
        instruction=(
            "Anda ingin melihat perkembangan Pajak Daerah di Provinsi Jawa Barat "
            "dari tahun 2010 sampai 2024.\n"
            "Tulislah satu kalimat pertanyaan atau permintaan dalam bahasa Anda sendiri."
        ),
        example_query="Bagaimana tren pajak daerah Jawa Barat dari 2010 sampai 2024?",
        expected_intent=ExpectedIntent(
            operations=["trend"],
            accounts=["411", "Pajak Daerah", "pajak daerah"],
            regions={
                "level": "provinsi",
                "include_provinsi": ["Jawa Barat", "Provinsi Jawa Barat"],
            },
            time={"from_year": 2010, "to_year": 2024},
        ),
    ),
    UserTestTask(
        task_id=2,
        title="Compare Groups (multi-region)",
        instruction=(
            "Anda ingin membandingkan Belanja Pegawai antar provinsi di Pulau Jawa "
            "pada tahun 2022.\n"
            "Tuliskan satu pertanyaan dalam kata-kata Anda sendiri."
        ),
        example_query="Bandingkan belanja pegawai provinsi-provinsi di Pulau Jawa tahun 2022.",
        expected_intent=ExpectedIntent(
            operations=["compare_groups"],
            accounts=["511", "Belanja Pegawai", "belanja pegawai"],
            regions={
                "level": "provinsi",
                "include_pulau": ["Jawa", "Pulau Jawa"],
            },
            time={"from_year": 2022, "to_year": 2022},
        ),
    ),
    UserTestTask(
        task_id=3,
        title="Share / Porsi",
        instruction=(
            "Anda ingin mengetahui seberapa besar porsi Belanja Modal terhadap "
            "total belanja di Jawa Tengah, tahun 2021.\n"
            "Tuliskan satu kalimat pertanyaan."
        ),
        example_query="Berapa porsi belanja modal Jawa Tengah tahun 2021?",
        expected_intent=ExpectedIntent(
            operations=["share"],
            accounts=["52", "Belanja Modal", "belanja modal"],
            regions={
                "level": "provinsi",
                "include_provinsi": ["Jawa Tengah", "Provinsi Jawa Tengah"],
            },
            time={"from_year": 2021, "to_year": 2021},
        ),
    ),
    UserTestTask(
        task_id=4,
        title="Compare Measures (multi-akun)",
        instruction=(
            "Anda ingin membandingkan dua sumber pendapatan daerah: PAD dan Pajak Daerah, "
            "secara nasional, dari 2015–2020.\n"
            "Tuliskan pertanyaan yang Anda anggap paling natural."
        ),
        example_query="Bandingkan PAD dan pajak daerah secara nasional dari 2015 sampai 2020.",
        expected_intent=ExpectedIntent(
            # Note: compare_groups is for comparing REGIONS, not measures.
            # When comparing multiple measures over time, "trend" is the correct operation.
            # The word "bandingkan" here refers to comparing measures, not regional groups.
            operations=["trend"],
            accounts=["41", "PAD", "411", "Pajak Daerah", "pajak daerah"],
            regions={
                "level": "nasional",
            },
            time={"from_year": 2015, "to_year": 2020},
        ),
    ),
    UserTestTask(
        task_id=5,
        title="Growth",
        instruction=(
            "Anda ingin melihat pertumbuhan Pajak Daerah di Provinsi Bali "
            "dari 2005 sampai 2024.\n"
            "Tuliskan pertanyaan dengan gaya bahasa Anda."
        ),
        example_query="Bagaimana pertumbuhan pajak daerah Bali dari 2005 sampai 2024?",
        expected_intent=ExpectedIntent(
            operations=["growth"],
            accounts=["411", "Pajak Daerah", "pajak daerah"],
            regions={
                "level": "provinsi",
                "include_provinsi": ["Bali", "Provinsi Bali"],
            },
            time={"from_year": 2005, "to_year": 2024},
        ),
    ),
]


# -------------------------------------------------------------------
# Validation Functions
# -------------------------------------------------------------------

def _normalize_operation(op: str) -> str:
    """Normalize operation name untuk comparison."""
    return op.lower().strip().replace("_", "").replace("-", "")


def validate_operations(
    actual_ops: List[str], 
    expected_ops: List[str]
) -> Dict[str, Any]:
    """
    Validasi apakah operations yang terdeteksi sesuai dengan expected.
    Lebih fleksibel: growth bisa juga terdeteksi sebagai growth_pct.
    """
    actual_normalized = set(_normalize_operation(op) for op in actual_ops)
    expected_normalized = set(_normalize_operation(op) for op in expected_ops)
    
    # Special mappings: growth bisa berupa growth atau growthpct
    mapping = {
        "growth": {"growth", "growthpct"},
        "growthpct": {"growth", "growthpct"},
    }
    
    matched = set()
    for exp in expected_normalized:
        if exp in actual_normalized:
            matched.add(exp)
        elif exp in mapping:
            if any(alt in actual_normalized for alt in mapping[exp]):
                matched.add(exp)
    
    passed = len(matched) == len(expected_normalized)
    
    return {
        "passed": passed,
        "expected": expected_ops,
        "actual": actual_ops,
        "matched": list(matched),
        "missing": [op for op in expected_ops if _normalize_operation(op) not in matched],
    }


def validate_accounts(
    retrieval_text: str,
    measures: List[Dict[str, Any]],
    expected_accounts: List[str]
) -> Dict[str, Any]:
    """
    Validasi apakah akun yang ditemukan sesuai dengan expected.
    Cek di retrieval_embedding_text dan di measures.
    """
    # Combine all text sources untuk matching
    search_text = retrieval_text.lower()
    
    # Add measures names and hints
    for m in measures:
        if isinstance(m, dict):
            name = m.get("name", "")
            if name:
                search_text += f" {name.lower()}"
            hints = m.get("account_hints", [])
            for h in hints:
                if h:
                    search_text += f" {h.lower()}"
    
    matched = []
    missing = []
    
    for acc in expected_accounts:
        acc_lower = acc.lower()
        if acc_lower in search_text:
            matched.append(acc)
        else:
            # Try partial matching for codes like "411" -> "411."
            if acc.isdigit() or (len(acc) <= 4 and acc.replace(".", "").isdigit()):
                # It's a code, look for it more flexibly
                if acc in search_text or f"{acc}." in search_text:
                    matched.append(acc)
                else:
                    missing.append(acc)
            else:
                missing.append(acc)
    
    # Consider passed if at least one expected account is found
    passed = len(matched) > 0
    
    return {
        "passed": passed,
        "expected": expected_accounts,
        "matched": matched,
        "missing": missing,
        "retrieval_text": retrieval_text,
    }


def validate_regions(
    actual_regions: Dict[str, Any],
    expected_regions: Dict[str, Any],
    strict: bool = True
) -> Dict[str, Any]:
    """
    Validasi apakah regions yang terdeteksi sesuai.
    
    Args:
        strict: If True, requires exact level match. If False, allows semantic equivalents.
    
    Note on semantic equivalence (when strict=False):
    - If user asks for "provinces in Pulau Jawa", the system may set level=pulau
      with include_pulau=["Jawa"], which is correct because the SQL planner
      will expand this to all provinces in Jawa.
    - If user asks "secara nasional" (nationally), level may be "unknown" with
      empty region filters, which is also semantically correct (aggregate all).
    """
    issues = []
    matched = []
    
    # Check level if specified
    expected_level = expected_regions.get("level")
    actual_level = actual_regions.get("level", "unknown")
    
    # Normalize levels for strict matching
    level_map = {
        "provinsi": ["provinsi", "province"],
        "nasional": ["nasional", "national", "all"],
        "kabupaten": ["kabupaten", "kabupaten_kota", "kab_kota"],
    }
    
    # Extended mappings for non-strict mode
    level_map_relaxed = {
        "provinsi": ["provinsi", "province", "pulau"],  # pulau acceptable when comparing provinces within
        "nasional": ["nasional", "national", "all", "unknown"],  # unknown with no filters = national
        "kabupaten": ["kabupaten", "kabupaten_kota", "kab_kota"],
    }
    
    active_map = level_map_relaxed if not strict else level_map
    
    level_matched = False
    if expected_level:
        actual_level_lower = actual_level.lower()
        if expected_level.lower() == actual_level_lower:
            level_matched = True
        elif expected_level.lower() in active_map:
            if actual_level_lower in active_map[expected_level.lower()]:
                level_matched = True
        
        if not strict:
            # Special case: if expected is "nasional" and actual is "unknown" with no region filters,
            # that's actually correct (means aggregate all regions)
            if expected_level.lower() == "nasional" and actual_level_lower == "unknown":
                actual_pulau = actual_regions.get("include_pulau", [])
                actual_prov = actual_regions.get("include_provinsi", [])
                actual_nama = actual_regions.get("include_namapemda", [])
                if not actual_pulau and not actual_prov and not actual_nama:
                    level_matched = True
            
            # Special case: if expected level is "provinsi" but actual is "pulau" with include_pulau set,
            # that's acceptable because it means "all provinces in that pulau"
            if expected_level.lower() == "provinsi" and actual_level_lower == "pulau":
                actual_pulau = actual_regions.get("include_pulau", [])
                if actual_pulau:
                    level_matched = True
    
    if expected_level and not level_matched:
        issues.append(f"Level mismatch: expected={expected_level}, actual={actual_level}")
    else:
        matched.append(f"level={actual_level}")
    
    # Check include_provinsi
    expected_prov = expected_regions.get("include_provinsi", [])
    actual_prov = actual_regions.get("include_provinsi", [])
    
    if expected_prov:
        actual_prov_lower = [p.lower() for p in actual_prov]
        prov_found = False
        for ep in expected_prov:
            ep_lower = ep.lower()
            # Flexible matching: "Jawa Barat" should match "Provinsi Jawa Barat"
            for ap in actual_prov_lower:
                if ep_lower in ap or ap in ep_lower:
                    prov_found = True
                    matched.append(f"provinsi={ep}")
                    break
            if prov_found:
                break
        
        if not prov_found:
            issues.append(f"Provinsi mismatch: expected one of {expected_prov}, actual={actual_prov}")
    
    # Check include_pulau
    expected_pulau = expected_regions.get("include_pulau", [])
    actual_pulau = actual_regions.get("include_pulau", [])
    
    if expected_pulau:
        actual_pulau_lower = [p.lower() for p in actual_pulau]
        pulau_found = False
        for ep in expected_pulau:
            ep_lower = ep.lower().replace("pulau ", "")
            for ap in actual_pulau_lower:
                ap_clean = ap.lower().replace("pulau ", "")
                if ep_lower == ap_clean or ep_lower in ap or ap in ep_lower:
                    pulau_found = True
                    matched.append(f"pulau={ep}")
                    break
            if pulau_found:
                break
        
        if not pulau_found:
            issues.append(f"Pulau mismatch: expected one of {expected_pulau}, actual={actual_pulau}")
    
    passed = len(issues) == 0
    
    return {
        "passed": passed,
        "expected": expected_regions,
        "actual": actual_regions,
        "matched": matched,
        "issues": issues,
    }


def validate_time(
    actual_time: Dict[str, Any],
    expected_time: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Validasi apakah time range yang terdeteksi sesuai.
    """
    expected_from = expected_time.get("from_year")
    expected_to = expected_time.get("to_year")
    actual_from = actual_time.get("from_year")
    actual_to = actual_time.get("to_year")
    
    issues = []
    matched = []
    
    # Check from_year
    if expected_from is not None:
        if actual_from == expected_from:
            matched.append(f"from_year={expected_from}")
        else:
            issues.append(f"from_year mismatch: expected={expected_from}, actual={actual_from}")
    
    # Check to_year
    if expected_to is not None:
        if actual_to == expected_to:
            matched.append(f"to_year={expected_to}")
        else:
            issues.append(f"to_year mismatch: expected={expected_to}, actual={actual_to}")
    
    passed = len(issues) == 0
    
    return {
        "passed": passed,
        "expected": expected_time,
        "actual": actual_time,
        "matched": matched,
        "issues": issues,
    }


def validate_intent(
    intent: Dict[str, Any],
    expected: ExpectedIntent,
    strict: bool = True
) -> Dict[str, Any]:
    """
    Validasi lengkap intent terhadap expected.
    
    Args:
        strict: If True, requires exact matches. If False, allows semantic equivalents.
    """
    # Extract actual values from intent
    actual_ops = intent.get("operations", [])
    retrieval_text = intent.get("retrieval_embedding_text", "")
    measures = intent.get("measures", [])
    actual_regions = intent.get("regions", {})
    actual_time = intent.get("time", {})
    
    # Run validations
    ops_result = validate_operations(actual_ops, expected.operations)
    accounts_result = validate_accounts(retrieval_text, measures, expected.accounts)
    regions_result = validate_regions(actual_regions, expected.regions, strict=strict)
    time_result = validate_time(actual_time, expected.time)
    
    # Overall pass
    all_passed = (
        ops_result["passed"] and
        accounts_result["passed"] and
        regions_result["passed"] and
        time_result["passed"]
    )
    
    return {
        "overall_passed": all_passed,
        "operations": ops_result,
        "accounts": accounts_result,
        "regions": regions_result,
        "time": time_result,
    }


# -------------------------------------------------------------------
# Test Runner
# -------------------------------------------------------------------

class UserTestRunner:
    """Runner untuk user testing tasks."""
    
    def __init__(self, model_name: str = "gemini-2.5-flash", strict: bool = True):
        self.normalizer = IntentNormalizer(model_name=model_name)
        self.results: List[TestResult] = []
        self.strict = strict
    
    def run_task(self, task: UserTestTask, custom_query: Optional[str] = None) -> TestResult:
        """
        Jalankan satu test task.
        
        Args:
            task: UserTestTask to run
            custom_query: Optional custom query (if None, uses example_query)
        
        Returns:
            TestResult
        """
        query = custom_query or task.example_query
        
        print(f"\n{'='*70}")
        print(f"TASK {task.task_id}: {task.title}")
        print(f"{'='*70}")
        print(f"\nInstruction:\n{task.instruction}")
        print(f"\nQuery: {query}")
        print()
        
        errors = []
        intent_result = {}
        validation_details = {}
        
        try:
            # Run intent normalization
            intent = self.normalizer.normalize(query)
            intent_result = intent
            
            # Check if feasible
            if not intent.get("feasible", False):
                errors.append(f"Intent marked as not feasible: {intent.get('reason_if_rejected', 'No reason')}")
            else:
                # Validate against expected
                validation_details = validate_intent(intent, task.expected_intent, strict=self.strict)
        
        except Exception as e:
            errors.append(f"Exception during normalization: {str(e)}")
        
        # Determine overall pass
        passed = (
            len(errors) == 0 and 
            validation_details.get("overall_passed", False)
        )
        
        result = TestResult(
            task_id=task.task_id,
            query_used=query,
            passed=passed,
            intent_result=intent_result,
            validation_details=validation_details,
            errors=errors,
        )
        
        self.results.append(result)
        return result
    
    def run_all_tasks(self) -> List[TestResult]:
        """Run all test tasks with example queries."""
        self.results = []
        
        for task in USER_TEST_TASKS:
            self.run_task(task)
        
        return self.results
    
    def generate_report(self) -> Dict[str, Any]:
        """Generate comprehensive test report."""
        total = len(self.results)
        passed = sum(1 for r in self.results if r.passed)
        failed = total - passed
        
        report = {
            "test_run_timestamp": datetime.now().isoformat(),
            "summary": {
                "total_tests": total,
                "passed": passed,
                "failed": failed,
                "pass_rate": f"{(passed/total*100):.1f}%" if total > 0 else "N/A",
            },
            "results": [],
        }
        
        for result in self.results:
            task = next(t for t in USER_TEST_TASKS if t.task_id == result.task_id)
            
            result_entry = {
                "task_id": result.task_id,
                "title": task.title,
                "query": result.query_used,
                "status": "PASSED ✓" if result.passed else "FAILED ✗",
                "errors": result.errors,
                "validation": result.validation_details,
                "intent": result.intent_result,
            }
            report["results"].append(result_entry)
        
        return report
    
    def print_report(self) -> None:
        """Print formatted report to console."""
        report = self.generate_report()
        
        print("\n" + "="*80)
        print("USER TESTING REPORT")
        print(f"Mode: {'STRICT' if self.strict else 'RELAXED'}")
        print("="*80)
        print(f"\nTimestamp: {report['test_run_timestamp']}")
        print(f"\nSummary:")
        print(f"  Total Tests: {report['summary']['total_tests']}")
        print(f"  Passed: {report['summary']['passed']}")
        print(f"  Failed: {report['summary']['failed']}")
        print(f"  Pass Rate: {report['summary']['pass_rate']}")
        
        print("\n" + "-"*80)
        print("DETAILED RESULTS")
        print("-"*80)
        
        for result in report["results"]:
            print(f"\n[Task {result['task_id']}] {result['title']}")
            print(f"  Query: {result['query']}")
            print(f"  Status: {result['status']}")
            
            if result["errors"]:
                print(f"  Errors:")
                for err in result["errors"]:
                    print(f"    - {err}")
            
            validation = result.get("validation", {})
            if validation:
                print(f"\n  Validation Details:")
                
                # Operations
                ops = validation.get("operations", {})
                ops_status = "✓" if ops.get("passed") else "✗"
                print(f"    Operations [{ops_status}]:")
                print(f"      Expected: {ops.get('expected', [])}")
                print(f"      Actual: {ops.get('actual', [])}")
                if not ops.get("passed"):
                    print(f"      Missing: {ops.get('missing', [])}")
                
                # Accounts
                acc = validation.get("accounts", {})
                acc_status = "✓" if acc.get("passed") else "✗"
                print(f"    Accounts [{acc_status}]:")
                print(f"      Expected (one of): {acc.get('expected', [])}")
                print(f"      Matched: {acc.get('matched', [])}")
                print(f"      Retrieval Text: {acc.get('retrieval_text', '')[:80]}...")
                
                # Regions
                reg = validation.get("regions", {})
                reg_status = "✓" if reg.get("passed") else "✗"
                print(f"    Regions [{reg_status}]:")
                print(f"      Expected: {reg.get('expected', {})}")
                print(f"      Actual: {reg.get('actual', {})}")
                if reg.get("issues"):
                    print(f"      Issues: {reg.get('issues', [])}")
                
                # Time
                time = validation.get("time", {})
                time_status = "✓" if time.get("passed") else "✗"
                print(f"    Time [{time_status}]:")
                print(f"      Expected: {time.get('expected', {})}")
                print(f"      Actual: {time.get('actual', {})}")
                if time.get("issues"):
                    print(f"      Issues: {time.get('issues', [])}")
        
        print("\n" + "="*80)
        
        # Overall assessment
        if report['summary']['passed'] == report['summary']['total_tests']:
            print("🎉 ALL TESTS PASSED!")
        else:
            print(f"⚠️  {report['summary']['failed']} test(s) failed. Review the details above.")
        
        print("="*80 + "\n")
    
    def save_report(self, filepath: Optional[Path] = None) -> Path:
        """Save report to JSON file."""
        if filepath is None:
            this_file = Path(__file__).resolve()
            temp_dir = this_file.parent / "temp"
            temp_dir.mkdir(parents=True, exist_ok=True)
            filepath = temp_dir / "user_testing_report.json"
        
        report = self.generate_report()
        filepath.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8"
        )
        
        print(f"\nReport saved to: {filepath}")
        return filepath


# -------------------------------------------------------------------
# CLI Entrypoint
# -------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description=(
            "User Testing untuk Intent Normalizer APBD.\n"
            "Menjalankan 5 test tasks dan menghasilkan laporan."
        )
    )
    parser.add_argument(
        "--task",
        "-t",
        type=int,
        choices=[1, 2, 3, 4, 5],
        help="Jalankan hanya task tertentu (1-5).",
    )
    parser.add_argument(
        "--query",
        "-q",
        help="Custom query untuk digunakan (hanya berlaku jika --task ditentukan).",
    )
    parser.add_argument(
        "--model",
        default="gemini-2.5-flash",
        help="Nama model Gemini yang digunakan.",
    )
    parser.add_argument(
        "--output",
        "-o",
        help="Path untuk menyimpan laporan JSON.",
    )
    parser.add_argument(
        "--relaxed",
        action="store_true",
        help="Use relaxed validation (allows semantic equivalents like level=pulau for provinsi).",
    )
    args = parser.parse_args()
    
    print("\n" + "="*80)
    print("APBD EXPLORER - USER TESTING")
    print("="*80)
    print(f"Model: {args.model}")
    print(f"Mode: {'RELAXED' if args.relaxed else 'STRICT'}")
    
    runner = UserTestRunner(model_name=args.model, strict=not args.relaxed)
    
    if args.task:
        # Run single task
        task = next(t for t in USER_TEST_TASKS if t.task_id == args.task)
        runner.run_task(task, custom_query=args.query)
    else:
        # Run all tasks
        runner.run_all_tasks()
    
    # Print and save report
    runner.print_report()
    
    output_path = Path(args.output) if args.output else None
    runner.save_report(output_path)


if __name__ == "__main__":
    main()
