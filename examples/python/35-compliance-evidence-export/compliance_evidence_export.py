import json
from pathlib import Path

from gavio.interceptors.pii import build_compliance_evidence_export, verify_compliance_evidence_export


def main() -> None:
    root = Path(__file__).resolve().parents[3]
    catalogue = json.loads((root / "test-vectors/compliance/control-catalogue.json").read_text())
    trust_bundle = json.loads((root / "test-vectors/trust/residency-period-report.json").read_text())
    period = trust_bundle["evidence"]["residencyPeriod"]
    export = build_compliance_evidence_export(
        framework="GDPR",
        period_start=period["periodStart"],
        period_end=period["periodEnd"],
        generated_at="2026-07-13T00:00:00Z",
        catalogue=catalogue,
        source_trust_bundle=trust_bundle,
    )
    vector = json.loads((root / "test-vectors/compliance/evidence-export.json").read_text())
    if not verify_compliance_evidence_export(export):
        raise SystemExit("compliance evidence export verification failed")
    if export["integrity"]["value"] != vector["integrity"]["value"]:
        raise SystemExit("generated export differs from the shared cross-SDK vector")
    print(f"verified {export['framework']} {export['periodStart']}/{export['periodEnd']}")
    print(f"controls: {len(export['controls'])}")
    print(f"integrity: sha256:{export['integrity']['value']}")


if __name__ == "__main__":
    main()
