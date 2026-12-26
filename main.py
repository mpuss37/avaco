"""
avaco ai — AI Virtual Office for AC-4 (AI Monitoring & Anomaly Detection).
Mock Crowd Eye stream -> deterministic anomaly baseline -> live dashboard + executive brief.
ponytail: mock stream + z-score baseline. Upgrade: real Crowd Eye ingest, Isolation Forest, LLM brief.
Run:  uvicorn main:app --reload   (open http://127.0.0.1:8000)
"""
import asyncio
import math
import random
import statistics
import uuid
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse

WIB = timezone(timedelta(hours=7))
HERE = Path(__file__).parent
Z_THRESHOLD = 3.0
TEMP_SAFETY = 30.0
MAXPTS = 300

AGENTS = {
    "energy_spike": {
        "name": "Energy Agent",
        "action": "Matikan AHU zona non-okupansi",
        "saving": lambda ev: max(80_000, min(420_000, int(abs(ev.get("z", 0)) * 60_000))),
    },
    "sla_breach": {
        "name": "SLA Agent",
        "action": "Buat tiket + eskalasi ke manager",
        "saving": lambda ev: 0,
    },
    "safety_deviation": {
        "name": "Safety Agent",
        "action": "Instruksi inspeksi zona (human-in-the-loop)",
        "saving": lambda ev: 0,
    },
}

SEVERITY_PENALTY = {"low": 2, "medium": 5, "high": 10, "critical": 18}

telemetry: deque = deque(maxlen=MAXPTS)
baseline: deque = deque(maxlen=60)
anomalies: deque = deque(maxlen=200)
scenario = {"kind": None, "ticks": 0}


def _now():
    return datetime.now(WIB).isoformat(timespec="seconds")


def _anom(kind, sev, point, evidence, confidence):
    agent = AGENTS[kind]
    return {
        "event_id": f"evt-{uuid.uuid4().hex[:6]}",
        "type": kind,
        "agent": agent["name"],
        "location": {"building": "A", "zone": point["zone"]},
        "timestamp": point["timestamp"],
        "severity": sev,
        "confidence": confidence,
        "evidence": evidence,
        "est_saving_idr": agent["saving"](evidence),
        "action": agent["action"],
        "status": "pending",
    }


def detect(point, history):
    """Deterministic baseline. Returns anomaly dict or None."""
    powers = [p["power_kw"] for p in history]
    if len(powers) >= 10:
        mu, sd = statistics.mean(powers), statistics.pstdev(powers)
        if sd > 1e-6:
            z = (point["power_kw"] - mu) / sd
            if abs(z) > Z_THRESHOLD:
                sev = "critical" if abs(z) > Z_THRESHOLD + 1 else "high"
                return _anom(
                    "energy_spike",
                    sev,
                    point,
                    {
                        "metric": "power_kw",
                        "value": round(point["power_kw"], 1),
                        "baseline": round(mu, 1),
                        "z": round(z, 2),
                    },
                    confidence=round(min(0.99, 0.7 + abs(z) / 10), 2),
                )
    if point["temp_c"] > TEMP_SAFETY:
        return _anom(
            "safety_deviation",
            "critical",
            point,
            {"metric": "temp_c", "value": round(point["temp_c"], 1), "limit": TEMP_SAFETY},
            confidence=0.94,
        )
    if scenario["kind"] == "sla_breach":
        return _anom(
            "sla_breach",
            "medium",
            point,
            {"metric": "response_time_s", "value": random.randint(420, 700), "limit": 300},
            confidence=0.82,
        )
    return None


def _prime():
    for i in range(30):
        point = {
            "timestamp": _now(),
            "zone": "L1",
            "power_kw": 90 + 8 * math.sin(i / 20) + random.gauss(0, 1.5),
            "temp_c": 24 + random.gauss(0, 0.4),
            "occupancy": round(max(0, math.sin(i / 30) * 40 + 20)),
        }
        telemetry.append(point)
        baseline.append(point)


async def generator():
    i = 0
    while True:
        base = 90 + 8 * math.sin(i / 20) + random.gauss(0, 1.5)
        temp = 24 + random.gauss(0, 0.4)
        occ = max(0, math.sin(i / 30) * 40 + random.gauss(20, 3))
        zone = random.choice(["L1", "L2", "L3", "Lobby"])

        if scenario["ticks"] > 0:
            if scenario["kind"] == "energy_spike":
                base += random.uniform(45, 70)
            elif scenario["kind"] == "safety_deviation":
                temp += random.uniform(6, 10)
            scenario["ticks"] -= 1

        point = {
            "timestamp": _now(),
            "zone": zone,
            "power_kw": base,
            "temp_c": temp,
            "occupancy": round(occ),
        }
        anomaly = detect(point, baseline)
        telemetry.append(point)
        if anomaly:
            if anomaly["type"] == "sla_breach" and random.random() > 0.25:
                pass
            else:
                anomalies.appendleft(anomaly)
        else:
            baseline.append(point)
        i += 1
        await asyncio.sleep(1.0)


@asynccontextmanager
async def lifespan(_app):
    _prime()
    task = asyncio.create_task(generator())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(title="avaco ai", lifespan=lifespan)


def _health(recent):
    penalty = sum(SEVERITY_PENALTY[a["severity"]] for a in recent)
    return max(0, 100 - min(penalty, 100))


@app.get("/")
async def index():
    return FileResponse(HERE / "index.html")


@app.get("/api/telemetry")
async def api_telemetry():
    return list(telemetry)[-120:]


@app.get("/api/anomalies")
async def api_anomalies():
    return list(anomalies)[:30]


@app.get("/api/brief")
async def api_brief():
    recent = list(anomalies)[:15]
    savings = sum(a["est_saving_idr"] for a in recent if a["status"] != "rejected")
    return {
        "period": datetime.now(WIB).strftime("%Y-%m-%d"),
        "building_health_score": _health(recent),
        "top_issues": [f"{a['type']} @ {a['location']['zone']} ({a['severity']})" for a in recent[:3]],
        "projected_savings_idr": savings,
        "recommended_decisions": [a["action"] for a in recent[:3]],
        "open_anomalies": sum(1 for a in recent if a["status"] == "pending"),
    }


@app.post("/api/scenario/{kind}")
async def api_scenario(kind: str):
    if kind not in ("energy_spike", "sla_breach", "safety_deviation"):
        return JSONResponse({"error": "unknown scenario"}, status_code=400)
    scenario["kind"] = kind
    scenario["ticks"] = 8
    return {"injected": kind, "ticks": 8}


@app.post("/api/action/{event_id}/{decision}")
async def api_action(event_id: str, decision: str):
    if decision not in ("approved", "rejected"):
        return JSONResponse({"error": "unknown decision"}, status_code=400)
    for anomaly in anomalies:
        if anomaly["event_id"] == event_id:
            anomaly["status"] = decision
            return {"event_id": event_id, "status": decision}
    return JSONResponse({"error": "unknown event"}, status_code=404)


@app.post("/api/copilot")
async def api_copilot(body: dict):
    q = (body.get("q") or "").lower()
    recent = list(anomalies)[:15]
    critical = [a for a in recent if a["severity"] == "critical"]
    if any(w in q for w in ("energi", "energy", "listrik", "daya", "kw")):
        n = sum(1 for a in recent if a["type"] == "energy_spike")
        saving = sum(a["est_saving_idr"] for a in recent if a["type"] == "energy_spike")
        return {"answer": f"{n} lonjakan energi terdeteksi, est. hemat Rp {saving:,.0f}".replace(",", ".")}
    if any(w in q for w in ("safety", "suhu", "panas", "bahaya")):
        n = sum(1 for a in recent if a["type"] == "safety_deviation")
        return {"answer": f"{n} deviasi keselamatan, {len(critical)} isu kritis perlu inspeksi."}
    if any(w in q for w in ("sla", "respons", "tiket")):
        n = sum(1 for a in recent if a["type"] == "sla_breach")
        return {"answer": f"{n} pelanggaran SLA terdeteksi."}
    if any(w in q for w in ("kondisi", "status", "pagi", "ringkas", "brief")):
        return {
            "answer": f"Skor kesehatan gedung {_health(recent)}/100, {len(critical)} isu kritis, {len(recent)} anomali terbaru."
        }
    return {"answer": "Tanya soal energi, safety, SLA, atau ringkasan kondisi."}


def _selftest():
    hist = [{"power_kw": 90 + (i % 3)} for i in range(40)]
    spike = {"power_kw": 160, "temp_c": 24, "zone": "L3", "timestamp": _now()}
    assert detect(spike, hist)["type"] == "energy_spike", "spike should be detected"
    normal = {"power_kw": 91, "temp_c": 24, "zone": "L3", "timestamp": _now()}
    assert detect(normal, hist) is None, "normal should pass"
    hot = {"power_kw": 90, "temp_c": 33, "zone": "L3", "timestamp": _now()}
    assert detect(hot, hist)["type"] == "safety_deviation", "heat should be detected"
    scenario["kind"] = "sla_breach"
    sla = {"power_kw": 90, "temp_c": 24, "zone": "L3", "timestamp": _now()}
    assert detect(sla, hist)["type"] == "sla_breach", "sla should be detected"
    scenario["kind"] = None
    print("selftest OK")


if __name__ == "__main__":
    _selftest()
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
