import os
import sys
import time
import argparse
from dotenv import load_dotenv
load_dotenv()

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "Data")

sys.path.insert(0, os.path.join(ROOT, "Planner"))
sys.path.insert(0, os.path.join(ROOT, "Optimizer"))
sys.path.insert(0, os.path.join(ROOT, "Applier"))

from planner_agent import run_planner
from optimizer_agent import run_optimizer
from applier_agent import run_applier




def print_banner():
    print()
    print("╔══════════════════════════════════════════════════════════╗")
    print("║          RESUME AGENT PIPELINE  v1.0                    ║")
    print("║  Planner  →  Optimizer  →  Applier                      ║")
    print("╚══════════════════════════════════════════════════════════╝")
    print()


def print_step(step: int, total: int, label: str):
    print(f"\n{'─'*60}")
    print(f"  STEP {step}/{total}: {label}")
    print(f"{'─'*60}")


def validate_inputs(data_dir: str):
    """Check that all required input files exist before running."""
    required = {
        "job_link.txt":    os.path.join(data_dir, "job_link.txt"),
        "profile.json":    os.path.join(data_dir, "profile.json"),
        "base_resume.pdf": os.path.join(data_dir, "base_resume.pdf"),
    }
    missing = []
    for name, path in required.items():
        if not os.path.exists(path):
            missing.append(f"  ✗  {name}  →  expected at: {path}")
    if missing:
        print("\n❌ Missing required input files:")
        for m in missing:
            print(m)
        print("\nPlease add the missing files to the Data/ folder and try again.")
        sys.exit(1)
    print("  ✅ All input files found")


def ensure_output_dir(data_dir: str):
    optimize_dir = os.path.join(data_dir, "Optimize")
    os.makedirs(optimize_dir, exist_ok=True)
    return optimize_dir


# ── MAIN ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Resume Agent Pipeline")
    parser.add_argument("--api-key", type=str, default=None,
                        help="Anthropic API key (or set ANTHROPIC_API_KEY env var)")
    parser.add_argument("--skip-planner", action="store_true",
                        help="Skip planner (use cached job_analysis.json if exists)")
    args = parser.parse_args()

    print_banner()

    # ── API KEY ──────────────────────────────────────────────────────────────
    api_key = args.api_key or os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        print("❌ No Anthropic API key found.")
        print("   Set it via:  export ANTHROPIC_API_KEY=sk-ant-...")
        print("   Or pass it:  python Main.py --api-key sk-ant-...")
        sys.exit(1)
    print(f"  ✅ API key loaded ({api_key[:12]}...)")


    print_step(0, 3, "Validating Inputs")
    validate_inputs(DATA_DIR)
    ensure_output_dir(DATA_DIR)

    total_start = time.time()


    print_step(1, 3, "Planner Agent — Fetching & Analyzing Job")
    t0 = time.time()

    # Check for cached analysis
    cache_path = os.path.join(DATA_DIR, "job_analysis_cache.json")
    if args.skip_planner and os.path.exists(cache_path):
        import json
        from planner_agent import JobAnalysis
        with open(cache_path) as f:
            cached = json.load(f)
        job_analysis = JobAnalysis(**cached)
        print(f"  ⚡ Using cached job analysis for: {job_analysis.title} @ {job_analysis.company}")
    else:
        job_analysis = run_planner(DATA_DIR, api_key)
        # Cache the result
        import json
        from dataclasses import asdict
        with open(cache_path, "w") as f:
            json.dump(asdict(job_analysis), f, indent=2)
        print(f"  💾 Job analysis cached to: {cache_path}")

    elapsed = time.time() - t0
    print(f"\n  ⏱  Planner completed in {elapsed:.1f}s")


    print_step(2, 3, "Optimizer Agent — Building Tailored Resume")
    t0 = time.time()

    resume_path = run_optimizer(job_analysis, DATA_DIR, api_key)

    elapsed = time.time() - t0
    print(f"\n  ⏱  Optimizer completed in {elapsed:.1f}s")


    print_step(3, 3, "Applier Agent — Building Application Package")
    t0 = time.time()

    cover_letter_path = run_applier(job_analysis, DATA_DIR, resume_path, api_key)

    elapsed = time.time() - t0
    print(f"\n  ⏱  Applier completed in {elapsed:.1f}s")

    # ── FINAL SUMMARY ────────────────────────────────────────────────────────
    total_elapsed = time.time() - total_start
    print()
    print("╔══════════════════════════════════════════════════════════╗")
    print("║  ✅  PIPELINE COMPLETE                                   ║")
    print("╚══════════════════════════════════════════════════════════╝")
    print()
    print(f"  🎯 Role     : {job_analysis.title}")
    print(f"  🏢 Company  : {job_analysis.company}")
    print(f"  📍 Location : {job_analysis.location}")
    print(f"  💰 Salary   : {job_analysis.salary}")
    print()
    print(f"  📄 Resume     : {os.path.basename(resume_path)}")
    print(f"  📋 App Report : {os.path.basename(cover_letter_path)}")
    print(f"  📁 Output dir : {os.path.join(DATA_DIR, 'Optimize')}")
    print()
    print(f"  ⏱  Total time: {total_elapsed:.1f}s")
    print()
    print("  Next Steps:")
    print("  1. Open ApplicationReport.md — check outcome and screenshots")
    print("  2. Outcome = submitted: application is done!")
    print("  3. Outcome = stalled: open Screenshots/ and complete manually")
    print(f"  4. Direct URL: {job_analysis.apply_url}")
    print()


if __name__ == "__main__":
    main()
