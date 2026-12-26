# avaco ai

> smarter work, stronger business

AI Virtual Office untuk **AC-4 — AI Monitoring & Anomaly Detection** (Crowd Eye).
Mock stream sensor → baseline anomali deterministik → dashboard live + executive brief.

## Jalankan

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload
```

Buka http://127.0.0.1:8000

Self-test deteksi: `python main.py` (menjalankan `_selftest` lalu server).

## Fitur

- Telemetry live: daya (kW), suhu (°C), okupansi, zona (mock Crowd Eye, 1 Hz)
- Deteksi anomali: `energy_spike` (z-score), `safety_deviation` (suhu > 30°C), `sla_breach`
- Agent orchestration: Energy / SLA / Safety Agent → rekomendasi aksi + estimasi hemat
- Human-in-the-loop: setujui/tolak aksi via modal
- Executive Suite: Building Health Score, Cost Saved, Executive Brief, Copilot rule-based
- Inject skenario: Energy Spike / SLA Breach / Safety Hazard

## Endpoint

| Method | Path | Fungsi |
|---|---|---|
| GET | `/` | Dashboard |
| GET | `/api/telemetry` | 120 titik terakhir |
| GET | `/api/anomalies` | 30 anomali terbaru |
| GET | `/api/brief` | Ringkasan eksekutif |
| POST | `/api/scenario/{kind}` | Inject skenario |
| POST | `/api/action/{event_id}/{decision}` | HITL approve/reject |
| POST | `/api/copilot` | Tanya jawab rule-based |

## Brand

Palet monokrom: Pure Black `#09090B`, Graphite `#27272A`, Silver `#A1A1AA`, White `#FAFAFA`.
Font: Outfit (300/400/600).

## Batasan (roadmap)

- Stream masih mock; upgrade ke ingest Crowd Eye asli.
- Deteksi z-score deterministik; upgrade ke Isolation Forest.
- Copilot rule-based; upgrade ke LLM brief.
