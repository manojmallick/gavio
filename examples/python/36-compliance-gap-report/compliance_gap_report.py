import json
from pathlib import Path

from gavio.interceptors.pii import build_compliance_gap_report, verify_compliance_gap_report


def main() -> None:
    root = Path(__file__).resolve().parents[3]
    vector_path = root / "test-vectors/compliance/gap-report.json"
    vector = json.loads(vector_path.read_text())
    report = build_compliance_gap_report(
        generated_at=vector["generatedAt"],
        catalogue=vector["catalogue"],
        profile=vector["sourceProfile"],
    )
    if not verify_compliance_gap_report(report):
        raise SystemExit("compliance gap report verification failed")
    if report != vector:
        raise SystemExit("generated report differs from the shared cross-SDK vector")

    gap_count = sum(len(article["gaps"]) for article in report["articles"])
    print(f"verified articles: {len(report['articles'])}")
    print(f"per-artifact gaps: {gap_count}")
    print(f"integrity: sha256:{report['integrity']['value']}")


if __name__ == "__main__":
    main()
