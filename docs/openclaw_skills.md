# OpenClaw Skills — VOLT Pipeline Integration

This document describes the OpenClaw skills to configure for interacting with the
VOLT AI Video Pipeline API. OpenClaw is not implemented in this repository — it
consumes the API endpoints documented here.

---

## Base Configuration

```yaml
server_url: "http://localhost:8000"   # or your deployed server address
auth_header: "X-API-Key"
auth_value: "${VOLT_API_KEY}"         # set in OpenClaw secrets
```

All authenticated endpoints require:
```
X-API-Key: <your VOLT_API_KEY>
Content-Type: application/json
```

---

## Skills

### 1. `launch_campaign`

Launch a new video generation campaign.

**Trigger phrase**: "Lance une campagne VOLT pour [sujet]"

**HTTP request**:
```
POST /campaign/launch
```

**Body**:
```json
{
  "campaign_name": "Football Saison 2025",
  "mode": "prod",
  "policy": "premium",
  "options": {}
}
```

**Fields**:
| Field           | Type   | Required | Description                          |
|-----------------|--------|----------|--------------------------------------|
| `campaign_name` | string | yes      | Campaign name / brief                |
| `mode`          | string | no       | `dev`, `prod`, or `dry-run`          |
| `policy`        | string | no       | `cheap`, `premium`, or `custom`      |
| `options`       | object | no       | Reserved for future extensions       |

**Example response** (202 Accepted):
```json
{
  "job_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "campaign": "Football Saison 2025",
  "mode": "prod",
  "policy": "premium",
  "status": "accepted",
  "message": "Job created. Poll /campaign/a1b2c3d4.../status for progress."
}
```

**OpenClaw skill config**:
```yaml
name: launch_campaign
description: "Lance une campagne vidéo VOLT"
http:
  method: POST
  path: /campaign/launch
  body:
    campaign_name: "{{ input.campaign }}"
    mode: "{{ input.mode | default('prod') }}"
    policy: "{{ input.policy | default('cheap') }}"
reply_template: |
  Campagne lancée ! Job ID: {{ response.job_id }}
  Vérifie le statut avec: status {{ response.job_id[:8] }}
```

---

### 2. `campaign_status`

Check the status and progress of a pipeline job.

**Trigger phrase**: "Statut du job [job_id]" or "Status [job_id]"

**HTTP request**:
```
GET /campaign/{job_id}/status
```

**Example response** (200 OK):
```json
{
  "job_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "campaign": "Football Saison 2025",
  "mode": "prod",
  "policy": "premium",
  "status": "done",
  "current_step": "done",
  "steps": {
    "creative_plan": "done",
    "image_gen": "done",
    "video_gen": "done",
    "voice_gen": "done",
    "assemble": "done",
    "brand": "done",
    "score": "done"
  },
  "score": {
    "score_total": 0.87,
    "overall": 87
  },
  "output_path": "output/final/a1b2c3d4..._final.mp4",
  "manifest_path": "output/final/manifest_a1b2c3d4....json",
  "cost_actual_usd": 0.0234,
  "error": null,
  "created_at": "2026-04-16T19:00:00+00:00",
  "updated_at": "2026-04-16T19:03:42+00:00"
}
```

**Step values**: `"done"` | `"running"` | `"pending"`

**OpenClaw skill config**:
```yaml
name: campaign_status
description: "Vérifie le statut d'un job VOLT"
http:
  method: GET
  path: /campaign/{{ input.job_id }}/status
reply_template: |
  Job {{ response.job_id[:8] }} — {{ response.campaign }}
  Statut : {{ response.status }}
  Étape  : {{ response.current_step }}
  Score  : {{ response.score.overall }}/100
  Output : {{ response.output_path }}
  Coût   : ${{ response.cost_actual_usd }}
```

---

### 3. `retry_job`

Retry or resume a failed job, optionally from a specific pipeline step.

**Trigger phrase**: "Relance le job [job_id]" or "Retry [job_id] depuis [step]"

**HTTP request**:
```
POST /campaign/{job_id}/retry
```

**Body**:
```json
{
  "from_step": "video_gen"
}
```

**Valid step names**:
`creative_plan` | `image_gen` | `video_gen` | `voice_gen` | `assemble` | `brand` | `score`

If `from_step` is omitted, the pipeline resumes from where it stopped.

**Example response** (202 Accepted):
```json
{
  "job_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "from_step": "video_gen",
  "status": "accepted",
  "message": "Retry queued. Poll /campaign/a1b2c3d4.../status for progress."
}
```

**Error responses**:
- `404` — Job not found
- `409` — Job is already running

**OpenClaw skill config**:
```yaml
name: retry_job
description: "Relance un job VOLT échoué"
http:
  method: POST
  path: /campaign/{{ input.job_id }}/retry
  body:
    from_step: "{{ input.from_step | default('') }}"
reply_template: |
  Retry lancé pour le job {{ response.job_id[:8] }}
  Reprend depuis : {{ response.from_step or 'dernière étape' }}
```

---

### 4. `change_policy`

Change the active provider policy for all subsequent jobs.

**Trigger phrase**: "Change la policy VOLT en [policy]" or "Set policy [policy]"

**HTTP request**:
```
POST /config/set-policy
```

**Body**:
```json
{
  "policy": "premium"
}
```

**Valid policies**:
| Policy    | LLM           | Image     | Video  | Voice      | Use case                    |
|-----------|---------------|-----------|--------|------------|-----------------------------|
| `cheap`   | claude-haiku  | flux      | kling  | elevenlabs | Dev, testing, high volume   |
| `premium` | claude-sonnet | gpt-image | runway | elevenlabs | Production, hero content    |
| `custom`  | claude-sonnet | flux      | runway | elevenlabs | Custom mix (edit manually)  |

**Example response** (200 OK):
```json
{
  "policy": "premium",
  "message": "Policy set to 'premium'"
}
```

**Error response** (422):
```json
{
  "detail": "Unknown policy 'turbo'. Valid: ['cheap', 'premium', 'custom']"
}
```

**OpenClaw skill config**:
```yaml
name: change_policy
description: "Change la policy provider active de VOLT"
http:
  method: POST
  path: /config/set-policy
  body:
    policy: "{{ input.policy }}"
reply_template: |
  Policy mise à jour : {{ response.policy }}
  Prochains jobs utiliseront cette configuration.
```

---

## Health Check

No authentication required — safe for load balancers and monitoring.

**HTTP request**:
```
GET /health
```

**Example response**:
```json
{
  "status": "ok",
  "mode": "prod",
  "active_policy": "premium",
  "providers": [
    {"type": "llm",   "provider": "claude_sonnet", "mode": "real"},
    {"type": "image", "provider": "gpt_image",     "mode": "real"},
    {"type": "video", "provider": "runway",         "mode": "real"},
    {"type": "voice", "provider": "elevenlabs",     "mode": "real"}
  ],
  "jobs_total": 42,
  "jobs_running": 1,
  "uptime_s": 3601.2
}
```

---

## Full Example Flow (OpenClaw conversation)

```
User   → Lance une campagne VOLT pour le Foot Saison 2025 en mode prod
Bot    → Campagne lancée ! Job ID: a1b2c3d4
         Je te préviens quand c'est prêt.

[~3 minutes later, polling or webhook]

User   → Statut a1b2c3d4
Bot    → Job a1b2c3d4 — Football Saison 2025
         Statut : done
         Score  : 87/100
         Output : output/final/a1b2c3d4..._final.mp4
         Coût   : $0.0234

User   → Relance a1b2c3d4 depuis video_gen
Bot    → Retry lancé pour le job a1b2c3d4
         Reprend depuis : video_gen
```

---

## Error Reference

| HTTP Status | Meaning                                  |
|-------------|------------------------------------------|
| 202         | Job accepted, running in background      |
| 200         | Success                                  |
| 401         | Missing or invalid X-API-Key             |
| 404         | Job not found                            |
| 409         | Job already running (cannot retry)       |
| 422         | Invalid request body (e.g. bad policy)   |
| 500         | Internal server error                    |
