import json
from pathlib import Path

from gavio.interceptors.pii import verify_compliance_catalogue


def main() -> None:
    vector_path = Path(__file__).resolve().parents[3] / "test-vectors/compliance/control-catalogue.json"
    catalogue = json.loads(vector_path.read_text())
    if not verify_compliance_catalogue(catalogue):
        raise SystemExit("EU compliance catalogue verification failed")
    print(f"verified {catalogue['catalogueId']} {catalogue['version']}")
    print(f"mappings: {len(catalogue['controls'])}")
    print(f"integrity: sha256:{catalogue['integrity']['value']}")


if __name__ == "__main__":
    main()
