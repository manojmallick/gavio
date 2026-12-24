import json
from pathlib import Path

from gavio.interceptors.pii import (
    build_dora_provider_register_export,
    verify_dora_provider_register,
    verify_dora_provider_register_export,
)


def main() -> None:
    root = Path(__file__).resolve().parents[3]
    register = json.loads((root / "test-vectors/compliance/provider-register.json").read_text())
    events_path = root / "test-vectors/compliance/provider-call-events.jsonl"
    events = [json.loads(line) for line in events_path.read_text().splitlines() if line.strip()]
    expected = json.loads((root / "test-vectors/compliance/provider-register-export.json").read_text())
    if not verify_dora_provider_register(register):
        raise SystemExit("DORA provider register verification failed")
    export = build_dora_provider_register_export(
        generated_at=expected["generatedAt"], provider_register=register, events=events
    )
    if not verify_dora_provider_register_export(export) or export != expected:
        raise SystemExit("DORA provider register export differs from the shared cross-SDK vector")
    print(f"observed providers: {len(export['providers'])}")
    print(f"provider calls: {len(export['routeEvidence'])}")
    print(f"integrity: sha256:{export['integrity']['value']}")


if __name__ == "__main__":
    main()
