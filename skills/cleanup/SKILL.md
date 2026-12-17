---
name: cleanup
description: Libère de l'espace disque sur ce Mac sans rien casser. Couvre les caches de dev et d'IA (pnpm, npm, yarn, gradle, navigateurs de test, modèles), les données Claude, les worktrees et branches git obsolètes, les node_modules inactifs et les vieilles versions de Node. Utiliser quand l'utilisateur veut nettoyer son ordi, libérer de l'espace, ou quand le disque est plein.
---

# Nettoyage local

Tout passe par [`cleanup.py`](cleanup.py). Le **périmètre** est exactement ce que le script liste : chaque catégorie y est déjà bornée à ce qui se régénère ou ne perd aucun travail. Le dossier de données de l'app Claude (`~/Library/Application Support/Claude` : caches, versions, sessions, connexions) est géré par l'app, via ses outils `mcp__ccd_host__*` ou Réglages › Stockage. Pour libérer plus, signale à l'utilisateur les gros dossiers personnels (Photos, Messages, WhatsApp, Téléchargements) : c'est à lui de les trier.

```bash
S=${CLAUDE_SKILL_DIR}/cleanup.py
python3 $S scan                          # mesure tout, ne supprime rien (~2 min, fait un git fetch --prune par repo)
python3 $S list <catégorie>              # candidats d'une catégorie review, avec clé et raison
python3 $S clean <catégorie> [--dry-run] (--all | -- CLÉ…)   # `--` : certaines clés commencent par '-'
```

`clean` recalcule les candidats et **refuse** toute clé qui ne qualifie plus : passe toujours des clés issues de `list`, jamais de chemins construits à la main. Réglages par variable d'env : `CLEANUP_DEV_ROOTS` (défaut : `~/Developer` et `~/Documents/dev`, ceux qui existent), `CLEANUP_STALE_DAYS` (30), `CLEANUP_MIN_IDLE_DAYS` (3).

## Étapes

1. **Mesurer.** Lance `scan` en arrière-plan. Si `mcp__ccd_host__get_storage_usage` est disponible, appelle-le en parallèle : il dit quels worktrees de l'app appartiennent à des sessions ouvertes. C'est fini quand tu as l'espace libre et la taille de chaque catégorie non vide.

2. **Tier `safe`, un seul accord.** Présente les catégories safe non vides avec leur taille dans un tableau, en signalant le coût de régénération quand il existe : `gradle` et `go` re-téléchargent au prochain build, `corepack` au prochain appel de pnpm/yarn. Sur un oui, lance `clean <id>` pour chacune. C'est fini quand chaque catégorie a tourné ; reporte ce qu'elle a ignoré (une app ouverte, un daemon Gradle actif).

3. **Tier `review`, accord par catégorie.** Pour chaque catégorie review non vide : lance `list`, présente les candidats groupés (par repo, par checkout) avec la taille et la raison, puis demande lesquels supprimer (AskUserQuestion, choix multiple quand ça s'y prête). Supprime seulement les clés approuvées. Les règles propres à chaque catégorie sont plus bas. C'est fini quand chaque catégorie review non vide a reçu une réponse, oui ou non.

4. **Bilan.** Relance `scan` et donne l'espace libéré par catégorie, l'espace libre final, ce qui a été ignoré et pourquoi.

## Règles par catégorie review

- **worktrees** : candidats propres (aucun fichier modifié ni non suivi), inactifs depuis au moins `MIN_IDLE_DAYS` jours, dont la branche est mergée, ou dont les commits sont déjà poussés et qui sont inactifs depuis `STALE_DAYS` jours. `git worktree remove` (sans `--force`) refuse de lui-même un worktree sale. La branche est supprimée ensuite seulement si elle est mergée.
  - Les worktrees de l'app Claude (`<repo>/.claude/worktrees/`) sont exclus du script : ce sont des worktrees de sessions ou la réserve que l'app réutilise et élague seule. Libère ceux des sessions inactives avec `mcp__ccd_host__clean_up_worktrees` (`older_than_days: 30`) : il garde conversations et branches, et une session reprise recrée son worktree. Sans cet outil, renvoie l'utilisateur à Réglages › Stockage de l'app.
  - `CLEANUP_INCLUDE_APP_WORKTREES=1` les réintègre, seulement si l'utilisateur le demande. Un `ORPHELIN` y est un dossier détaché de git, au contenu non commité invérifiable : montre ses fichiers récents (`find <dossier> -newer <dossier>/.git -type f -not -path '*/node_modules/*' | head`) et ne supprime que sur un oui explicite pour ce dossier.
- **branches** : seulement des branches mergées dans la branche par défaut, ou squash-mergées (PR mergée au même commit, vérifiée via `gh`). Il peut y en avoir des centaines : présente un compte par repo et demande un accord par repo.
- **project-deps** : `node_modules` et artefacts ignorés par git dans les checkouts inactifs. Ils se réinstallent avec `pnpm install` (ou l'équivalent du projet). Groupe-les par checkout.
- **nvm** : les paquets npm globaux installés sous une version supprimée disparaissent avec elle. Mentionne-le.
- **claude-transcripts** : les entrées `SESSION APP` sont les conversations de sessions de l'app : les supprimer empêche de les reprendre. Exclus-les par défaut. Si l'utilisateur veut s'en débarrasser, `clean_up_worktrees` avec `delete_sessions: true` le fait proprement. Les dossiers `memory/` sont toujours conservés. Pour que les vieux transcripts s'élaguent seuls, propose de régler `cleanupPeriodDays` dans `~/.claude/settings.json` (skill `update-config`).
- **browser-binaries**, **ml-models** : re-téléchargeables. Un projet qui épingle une ancienne version de puppeteer la retélécharge à son prochain install.
- **user-caches** : demande de quitter l'app concernée avant de supprimer son cache (Chrome pour `Google`).
- **docker-unused** : supprime aussi les volumes non attachés, donc les données des bases locales. Ne lance qu'avec un oui explicite qui mentionne les volumes.
- **trash** : la suppression est définitive. Demande une confirmation qui le dit.
