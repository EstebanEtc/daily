<p align="center">
  <img src="frontend/public/logo.png" width="96" alt="DAILY" />
</p>

# DAILY

Agrégateur RSS personnel fonctionnant entièrement en local : **FEED** (tous les articles), **DISCOVER** (articles pertinents) et **DAILY** (briefing matinal autonome en HTML). La sélection éditoriale utilise **Ollama** en local ; aucune donnée ne quitte votre machine.

Documentation technique : [ARCHITECTURE.md](ARCHITECTURE.md)

## Installation & démarrage rapide

Prérequis :
- **Python 3.12**
- **Node 22** (pour compiler l'interface)
- **Ollama** (lancé en local) avec un modèle compatible sortie JSON structurée (`gemma4:e4b` par défaut — voir [Choix du modèle IA local](#choix-du-modèle-ia-local-ollama))

```bash
git clone https://github.com/<votre-compte>/daily.git
cd daily

python3.12 -m venv .venv          # une seule fois
source .venv/bin/activate         # à chaque nouveau Terminal
pip install -r requirements-dev.txt

python scripts/init_db.py         # crée / met à jour data/daily.db
python scripts/check_env.py       # vérifie l'environnement et teste Ollama
python scripts/build_frontend.py  # installe les dépendances frontend et compile frontend/dist
python scripts/run.py             # lance le serveur et ouvre le navigateur
```

Le navigateur s'ouvre sur **http://127.0.0.1:8000**. Au premier lancement, la base est créée et les sources initiales de `config/sources.toml` sont ajoutées ; cliquez sur **Recherche d'articles** pour collecter. Arrêt : `Ctrl+C`. Si le port 8000 est occupé : `python scripts/run.py --port 8010`.

L'application écoute uniquement sur `127.0.0.1`, refuse les requêtes inter-sites et les en-têtes `Host` inattendus. La documentation de l'API est accessible sur http://127.0.0.1:8000/docs.

## Choix du modèle IA local (Ollama)

DAILY fonctionne avec tout modèle Ollama prenant en charge la sortie JSON structurée (`format` = schéma JSON). Le modèle par défaut est **`gemma4:e4b`**, retenu à l'issue des essais sur ~60 articles en français et en anglais (MacBook Air M3, 16 Go de RAM) :

| Modèle | Vitesse indicative | Pertinence | Remarques |
|---|---|---|---|
| **`gemma4:e4b`** *(défaut)* | ~2 s / article | Comparable (AUC ≈ 82 % ; DAILY ≈ 72 %) | JSON toujours valide, bonne résistance aux injections de prompt ; meilleur compromis rapidité/fiabilité sur 16 Go de RAM |
| `qwen2.5:7b` | ~6–8 s / article | Comparable (~83–88 %) | Plus lent sur CPU / GPU intégré |
| `qwen3:8b` | ~6–8 s / article (`think=False`) | Comparable (~83–88 %) | Plus lent sur CPU / GPU intégré |

*Note :* les décisions **DISCOVER** et **DAILY** sont calculées par l'application à partir des **scores numériques** renvoyés par le modèle (et des seuils configurés), jamais directement depuis ses booléens.

Pour changer de modèle :

```bash
cp config/settings.local.toml.example config/settings.local.toml
ollama pull qwen3:8b   # ou tout autre modèle Ollama
```

Puis ajustez `model` dans `config/settings.local.toml` :

```toml
[ollama]
model = "qwen3:8b"
```

Pour comparer objectivement plusieurs modèles sur **vos propres flux**, voir la section [Benchmark de modèles](#benchmark-de-modèles).

## Utilisation & raccourcis clavier

- **FEED** (barre latérale) : tous les articles collectés, dossiers et sources avec compteurs de non lus. Recherche avancée (expressions exactes `"trou noir"`, exclusions `-podcast`), filtres « Non lus », « Favoris », période, catégorie, sélection IA et « Afficher les doublons ».
- **DISCOVER** (`#/discover`) : articles retenus comme pertinents, filtrables par thème (avec compteurs), jour de sélection, source, période et recherche.
- **DAILY** (`#/daily`) : briefing matinal figé en 4 rubriques (*World*, *Physics & Mathematics*, *Scientific Breakthroughs*, *Something Different*). Le bouton **Récap** génère le numéro du jour et un fichier HTML autonome (sans JavaScript) dans `data/archive/`.
- **Gérer les sources** : ajouter un flux en collant son URL ou celle du site (autodécouverte du flux), renommer, changer de dossier, désactiver ou archiver (archiver ne supprime jamais d'article).
- **Réglages** (`#/settings`) : thème clair / sombre, profil éditorial (`config/profile.md`), seuils DISCOVER/DAILY, plafonds par rubrique et dossier d'export iCloud.

Un article est marqué **lu lorsque vous l'ouvrez** (bouton « Ouvrir l'article » ou touche `o`) ou manuellement : le sélectionner dans la liste ne le consomme pas.

| Touche | Action |
|---|---|
| `j` / `k` | article suivant / précédent (`j` en bas de liste charge la suite) |
| `m` | marquer lu / non lu |
| `s` | ajouter / retirer des favoris |
| `o` | ouvrir l'article original dans un nouvel onglet (et le marquer lu) |
| `/` | placer le curseur dans la recherche |

## Collecte RSS & inspection SQLite

```bash
python scripts/check_feeds.py                                     # teste les flux de config/sources.toml sans écrire en base
python scripts/check_feeds.py --url https://exemple.org/feed.xml  # teste un flux de votre choix
python scripts/collect.py                                         # collecte les sources actives
```

`collect.py` est idempotent : un article déjà connu n'est jamais dupliqué et un flux inchangé (ETag / Last-Modified) n'est pas retéléchargé.

Inspecter la base (`sqlite3` est préinstallé sur macOS) :

```bash
sqlite3 data/daily.db "SELECT s.name, COUNT(*) FROM article_sources a JOIN sources s ON s.id = a.source_id GROUP BY s.name;"
sqlite3 data/daily.db "SELECT published_at, title FROM articles ORDER BY published_at DESC LIMIT 10;"
sqlite3 data/daily.db "SELECT name, last_status, consecutive_failures FROM sources;"
sqlite3 data/daily.db "SELECT * FROM fetch_logs ORDER BY id DESC LIMIT 10;"
sqlite3 data/daily.db "SELECT cluster_id, published_at, title FROM articles WHERE cluster_id IS NOT NULL ORDER BY cluster_id, published_at;"
```

## DISCOVER : évaluation IA & calibration

Si `zsh` répond `command not found: #` en collant une commande suivie d'un commentaire, lancez une fois `setopt interactive_comments`.

```bash
python scripts/evaluate.py --dry-run   # prévisualise les articles à évaluer sans appeler Ollama
python scripts/evaluate.py             # évalue les articles récents (incrémental et interruptible)
```

Les quiz, podcasts, newsletters, etc. sont écartés avant le modèle (liste dans `config/settings.toml`, section `[prefilter]`) et restent visibles dans FEED.

Dans le lecteur, le panneau **« Pourquoi cet article ? »** affiche la décision effective, les scores et la justification IA, et permet de forcer *Pertinent*, *Important (DAILY)*, le thème, de revenir à l'IA ou de relancer une réévaluation.

Pour calibrer vos seuils à partir d'articles étiquetés manuellement :

```bash
python scripts/label_articles.py --batch 2
python scripts/calibrate.py --evaluate-labelled
```

Copiez les valeurs proposées dans `config/settings.local.toml` (section `[selection]`) : elles s'appliquent aux évaluations existantes au prochain démarrage, sans rappeler le modèle.

## DAILY : briefing matinal, export iCloud & automatisation

```bash
python scripts/generate_daily.py --dry-run  # prévisualise le numéro sans écrire
python scripts/generate_daily.py            # génère le numéro et l'archive HTML dans data/archive/
```

### Export iCloud (lecture hors ligne sur iPhone)

Configurez `[export] icloud_dir` dans `config/settings.local.toml` (ou depuis **Réglages**). Chaque génération de **Récap** copie automatiquement le numéro du jour et `index.html` vers ce dossier :

```bash
python scripts/export_daily.py --check   # vérifie le chemin iCloud configuré
python scripts/export_daily.py           # synchronise tous les numéros + index.html
```

Sur iPhone : ouvrez **Fichiers** → *iCloud Drive* → *DAILY*, téléchargez `index.html` (ou le numéro du jour) pour lecture hors ligne.

### Automatisation quotidienne macOS (`launchd`)

```bash
python scripts/daily_job.py                                       # exécution manuelle complète (collecte + IA + Récap + iCloud)
python scripts/install_launchd.py --install --hour 6 --minute 30  # exécution chaque matin à 06h30
```

*Note veille macOS :* `launchd` ne réveille pas un Mac en veille (le job s'exécute alors au réveil). Pour réveiller un Mac branché avant le job : `sudo pmset repeat wakeorpoweron MTWRFSU 06:28:00`.

## Benchmark de modèles

Tous les fichiers du benchmark sont écrits dans `data/benchmark/` (ignoré par git) ; rien n'est modifié dans la base principale.

1. **Étiqueter ~60 articles** (`n` = pas pour moi, `r` = pertinent / DISCOVER, `d` = important / DAILY) :
   ```bash
   python scripts/label_articles.py
   ```
2. **Évaluer un ou plusieurs modèles** (sur secteur de préférence) :
   ```bash
   python scripts/benchmark_ollama.py --model gemma4:e4b
   python scripts/benchmark_ollama.py --model qwen3:8b
   python scripts/benchmark_ollama.py --model qwen3:8b --scale 3   # échelle 0–3 au lieu de 0–10
   ```
3. **Réviser vos « d » si besoin** (recalcul sans rappeler les modèles) :
   ```bash
   python scripts/label_articles.py --review d
   python scripts/benchmark_ollama.py --rescore
   ```
4. **Comparer les résultats** (notamment l'**AUC**, indépendante du seuil) :
   ```bash
   python scripts/benchmark_ollama.py --compare
   ```

## Réglages personnels

Copiez [config/settings.local.toml.example](config/settings.local.toml.example) vers `config/settings.local.toml` (ignoré par git) pour surcharger les valeurs de `config/settings.toml` sans risquer de commiter vos préférences locales (modèle Ollama, seuils, plafonds, chemin iCloud).

## Développement & tests

```bash
pytest                           # 362 tests backend (aucun accès réseau ni Ollama requis)
cd frontend && npm test          # 97 tests frontend (sans serveur ni navigateur)
cd frontend && npm run dev       # serveur Vite avec rechargement à chaud : http://localhost:5173
python scripts/build_frontend.py # compile frontend/dist après une modification de frontend/src
```

Contrôle bout-en-bout optionnel (vrai navigateur, captures d'écran) : voir [e2e/README.md](e2e/README.md).

## Licence

Ce projet est distribué sous licence [MIT](LICENSE).
