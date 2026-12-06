# skills

Plugin Claude Code `laurent` : skills perso partagés entre dépôts. Appel : `/laurent:grill-me`, `/laurent:tdd`…

## Activer dans un dépôt (`.claude/settings.json`, versionné → marche aussi en session Cloud)
```json
{
  "extraKnownMarketplaces": {
    "laurent-skills": { "source": { "source": "github", "repo": "iozz/skills" } }
  },
  "enabledPlugins": { "laurent@laurent-skills": true }
}
```
Test local sans GitHub : `claude --plugin-dir ~/Developer/skills`.

Sources et licences : voir THIRD-PARTY.md.
