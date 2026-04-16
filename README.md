# ⚡ VOLT AI Video Pipeline

Content machine automatisée pour générer des vidéos sport (Reels/TikTok) pour la marque VOLT.

---

## Prérequis

**Python 3.11+** — requis. Le projet utilise la syntaxe native `X | Y`, `list[str]`, `dict[str, T]`
introduite en Python 3.10/3.11. Aucun contournement `from __future__ import annotations` n'est utilisé.

Vérifie ta version :
```bash
python3 --version   # doit afficher 3.11.x ou supérieur
```

Si Python 3.11 n'est pas installé, utilise **pyenv** (recommandé) :
```bash
brew install pyenv
pyenv install 3.11.9
pyenv local 3.11.9       # crée un .python-version local
python3 --version        # vérifie : Python 3.11.9
```

Ou via **Homebrew** directement :
```bash
brew install python@3.11
```

---

## Installation

```bash
# 1. Créer l'environnement virtuel
python3 -m venv .venv

# 2. Activer le venv
source .venv/bin/activate          # macOS / Linux
# .venv\Scripts\activate           # Windows

# 3. Installer les dépendances
pip install -r requirements.txt

# 4. Configurer l'environnement
cp .env.example .env
# Éditer .env et remplir les clés API
```

**Ne pas utiliser `pip3` global** — tout passe par `.venv/bin/pip`.

---

## Base de données SQLite

La base `storage/volt.db` est créée automatiquement au premier lancement.

> **Pas de migrations pour l'instant.**  
> Tant qu'aucun système de migration n'est en place, la DB de dev peut être
> supprimée et recréée librement. Si le schéma évolue entre deux branches ou
> après une mise à jour, supprimer la DB suffit :
> ```bash
> rm storage/volt.db
> ```
> Elle sera recréée avec le schéma courant au prochain lancement.

---

## Usage

> Toutes les commandes supposent que le venv est activé (`source .venv/bin/activate`).

```bash
# Dry-run (aucun appel API, tout simulé)
python main.py --mode dry-run --campaign "Summer Push"

# Dev (logs verbeux, appels API réels)
python main.py --mode dev --campaign "Football Saison" --policy cheap

# Prod (qualité max)
python main.py --mode prod --campaign "Hero Content" --policy premium

# Reprendre un job depuis une étape précise
python main.py --mode prod --campaign "Football" --job-id <uuid> --from-step video_gen

# Démarrer le serveur API (consommé par OpenClaw)
python main.py --api
```

---

## Tests

```bash
python -m pytest tests/ -v
```

---

## Architecture

```
volt-pipeline/
├── config/           # brand_kit.yaml + providers.yaml
├── pipeline/         # orchestrator + job model + agents
│   └── agents/       # creative_agent, scoring_agent
├── providers/        # interfaces abstraites + wrappers providers
│   ├── llm/          # claude_sonnet, claude_haiku
│   ├── image/        # flux, gpt_image, ideogram, stability
│   ├── video/        # runway, kling
│   └── voice/        # elevenlabs
├── postprod/         # assembler (FFmpeg) + branding
├── storage/          # SQLite (jobs, prompts, outputs, cost_logs, logs)
├── api/              # FastAPI — endpoints consommés par OpenClaw
├── tests/            # test_job, test_registry, test_dry_run_cli
└── output/           # frames/, clips/, final/
```

**Portabilité :** aucun chemin absolu dans le code. Tout est relatif au projet ou configuré via `.env`.

---

## Modes

| Mode      | Appels API | Logs     |
|-----------|-----------|----------|
| `dry-run` | Aucun     | Verbeux  |
| `dev`     | Réels     | Verbeux  |
| `prod`    | Réels     | Standard |

## Policies

| Policy    | LLM            | Image      | Video   | Voice       |
|-----------|----------------|------------|---------|-------------|
| `cheap`   | Claude Haiku   | Flux       | Kling   | ElevenLabs  |
| `premium` | Claude Sonnet  | GPT Image  | Runway  | ElevenLabs  |
| `custom`  | Claude Sonnet  | Flux       | Runway  | ElevenLabs  |

## Pipeline Steps

```
init → creative_plan → image_gen → video_gen → voice_gen → assemble → brand → score → done
```

Chaque step est idempotente. Un job peut être relancé depuis n'importe quelle étape via `--from-step`.

---

## API (consommée par OpenClaw)

**OpenClaw est un outil externe self-hosted** — il n'est pas implémenté dans ce repo.
Ce repo expose uniquement les endpoints qu'il appelle.

```
POST   /jobs                    — Créer et lancer un job
GET    /jobs/{job_id}           — Statut, artifacts, coût, score
GET    /jobs?campaign=&status=  — Lister les jobs
POST   /jobs/{job_id}/resume    — Reprendre depuis une étape
GET    /health                  — Health check
```

---

## Budget & coût

Chaque `Job` expose :
- `budget_usd` — plafond estimé (optionnel, passé à la création)
- `cost_actual_usd` — total accumulé au fil des steps
- `cost_by_provider` — détail par provider (ex: `{"flux": 0.05, "runway": 0.50}`)

Chaque dépense est aussi loguée dans la table SQLite `cost_logs` avec le détail du step et du provider.
