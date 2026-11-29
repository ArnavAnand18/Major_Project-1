# Simulated Fixture Data

These files are deterministic, non-sensitive project fixtures. They contain no patient, clinical, organisational, wallet, or live vaccine information.

Regenerate them from the repository root with:

```bash
.venv/bin/python -m data.generators.generate_simulated_data
```

The generator uses seed `20261021`. Its manifest records row counts, the simulated reference date, and the known evaluation scenarios.
