# Data residency

This example declares the endpoint region an adapter may use. An `eu` request succeeds on an
EU endpoint and is blocked before a US endpoint can receive it. The audit event stores the
selector, endpoint metadata, and outcome only.

```bash
python -m pip install -r requirements.txt
python data_residency.py
```
